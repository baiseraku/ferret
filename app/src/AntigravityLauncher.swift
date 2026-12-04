import Cocoa

extension AppDelegate {
    func antigravityProxyPort() -> Int {
        current?.localClashPort ?? AntigravityProxy.fallbackPort
    }

    func antigravityPid() -> String {
        shell("/usr/bin/pgrep -x \(AntigravityProxy.processName) | head -1").1
            .trimmingCharacters(in: .whitespacesAndNewlines)
    }

    /// 返回主进程 PID，以及它是否带了 --proxy-server。
    func antigravityState() -> (pid: String, proxied: Bool) {
        let pid = antigravityPid()
        guard !pid.isEmpty else { return (pid, false) }
        let command = shell("/bin/ps -ww -o command= -p \(pid)").1
        return (pid, AntigravityProxy.isProxied(command: command))
    }

    func applyAntigravityState(_ state: (pid: String, proxied: Bool)) {
        if state.pid.isEmpty {
            antigravityStatusLabel.stringValue = "未运行"
            antigravityStatusLabel.textColor = .secondaryLabelColor
            antigravityStatusLabel.toolTip = "点击按钮以代理模式启动"
        } else if state.proxied {
            antigravityStatusLabel.stringValue = "代理模式运行"
            antigravityStatusLabel.textColor = Theme.menuGreen
            antigravityStatusLabel.toolTip = "已注入 HTTP_PROXY 与 --proxy-server"
        } else {
            antigravityStatusLabel.stringValue = "直连运行"
            antigravityStatusLabel.textColor = Theme.menuOrange
            antigravityStatusLabel.toolTip = "当前实例没有代理参数；点击按钮会重启为代理模式"
        }
    }

    func refreshAntigravityStatus() {
        DispatchQueue.global().async {
            let state = self.antigravityState()
            DispatchQueue.main.async { self.applyAntigravityState(state) }
        }
    }

    /// 后台线程也能安全调用的确认框。
    func confirmAlert(_ title: String, _ text: String, ok: String) -> Bool {
        var accepted = false
        let present = {
            NSApp.activate(ignoringOtherApps: true)
            let alert = NSAlert()
            alert.messageText = title
            alert.informativeText = text
            alert.addButton(withTitle: ok)
            alert.addButton(withTitle: "取消")
            accepted = alert.runModal() == .alertFirstButtonReturn
        }
        if Thread.isMainThread { present() } else { DispatchQueue.main.sync(execute: present) }
        return accepted
    }

    func proxyReachable(port: Int) -> Bool {
        let proxy = AntigravityProxy.httpURL(port: port)
        let (code, output) = shell("/usr/bin/curl -x '\(proxy)' -sS -o /dev/null -w '%{http_code}' "
            + "--max-time 8 https://www.google.com/generate_204", timeout: 12)
        return code == 0 && output.trimmingCharacters(in: .whitespacesAndNewlines) == "204"
    }

    @objc func onLaunchAntigravity() {
        guard !busy else { actionLabel.stringValue = "上一个操作还在进行，请稍候…"; return }
        guard FileManager.default.fileExists(atPath: AntigravityProxy.appPath) else {
            showAlert("未安装 Antigravity", "请先安装 /Applications/Antigravity.app，再点此按钮。")
            return
        }
        activeLauncher = "antigravity"
        busy = true
        actionLabel.stringValue = "检查 Clash 与 Antigravity…"
        appendRawHistory("点击：启动 Antigravity（代理模式）")
        let port = antigravityProxyPort()

        DispatchQueue.global().async {
            if !self.portOpen(port) {
                DispatchQueue.main.async {
                    self.activeLauncher = nil
                    self.busy = false
                    self.actionLabel.stringValue = "Clash \(port) 未运行"
                    self.showAlert("Clash \(port) 未运行",
                                   "请先打开 Clash Verge，确认 127.0.0.1:\(port) 可用，再点此按钮。")
                }
                return
            }
            let reachable = self.proxyReachable(port: port)

            DispatchQueue.main.async {
                if !reachable && !self.confirmAlert(
                    "代理已监听，但 Google 不通",
                    "127.0.0.1:\(port) 可以连接，但经它访问 Google 失败，可能是节点未选或订阅过期。仍要启动吗？",
                    ok: "仍要启动") {
                    self.activeLauncher = nil
                    self.busy = false
                    self.actionLabel.stringValue = "已取消：代理无法访问 Google"
                    return
                }
                // 确认框期间用户可能已经关掉或重开 Antigravity，在后台重新读一次状态。
                DispatchQueue.global().async {
                    let state = self.antigravityState()
                    DispatchQueue.main.async {
                        self.continueAntigravityLaunch(state: state, port: port)
                    }
                }
            }
        }
    }

    private func continueAntigravityLaunch(state: (pid: String, proxied: Bool), port: Int) {
        if state.proxied {
            let activated = NSRunningApplication
                .runningApplications(withBundleIdentifier: AntigravityProxy.bundleID)
                .first?.activate(options: []) == true
            if activated {
                activeLauncher = nil
                busy = false
                applyAntigravityState(state)
                actionLabel.stringValue = "Antigravity 已切到前台"
                appendFeedback("Antigravity 已在代理模式运行，已切到前台", title: "启动 Antigravity")
                return
            }
            DispatchQueue.global().async {
                let (rc, out) = shell("/usr/bin/open -a '\(AntigravityProxy.appPath)'", timeout: 15)
                DispatchQueue.main.async {
                    self.activeLauncher = nil
                    self.busy = false
                    self.applyAntigravityState(state)
                    if rc == 0 {
                        self.actionLabel.stringValue = "Antigravity 已切到前台"
                        self.appendFeedback("Antigravity 已在代理模式运行，已切到前台", title: "启动 Antigravity")
                    } else {
                        let detail = out.trimmingCharacters(in: .whitespacesAndNewlines)
                        self.actionLabel.stringValue = "切到前台失败"
                        self.showAlert("Antigravity 切到前台失败",
                                       detail.isEmpty ? "open 返回状态码 \(rc)" : detail)
                    }
                }
            }
            return
        }
        if !state.pid.isEmpty {
            guard confirmAlert(
                "重启 Antigravity？",
                "当前实例不是代理模式。需要退出并重新启动才能注入代理，正在运行的会话会被中断。",
                ok: "重启") else {
                activeLauncher = nil
                busy = false
                actionLabel.stringValue = "已取消：Antigravity 未重启"
                return
            }
            actionLabel.stringValue = "正在退出 Antigravity…"
            DispatchQueue.global().async {
                _ = shell("/usr/bin/osascript -e 'tell application id \"\(AntigravityProxy.bundleID)\" to quit'",
                          timeout: 20)
                var waited = 0.0
                while waited < 15.0 && !self.antigravityPid().isEmpty {
                    sleep(1)
                    waited += 1
                }
                if !self.antigravityPid().isEmpty {
                    DispatchQueue.main.async {
                        self.activeLauncher = nil
                        self.busy = false
                        self.actionLabel.stringValue = "Antigravity 未退出"
                        self.showAlert("Antigravity 未退出",
                                       "请手动退出 Antigravity 后再点启动。为避免丢失数据，Ferret 不会强制结束它。")
                    }
                    return
                }
                self.launchAntigravity(port: port)
            }
            return
        }
        DispatchQueue.global().async { self.launchAntigravity(port: port) }
    }

    /// 直接 spawn 主程序。实测经 `open` 启动的 Antigravity 主进程收不到
    /// `--args`；改成直接启动后，环境变量与 Chromium 参数都可靠。
    func startAntigravityProcess(port: Int) -> String {
        let task = Process()
        task.executableURL = URL(fileURLWithPath: AntigravityProxy.executablePath)
        task.arguments = AntigravityProxy.arguments(port: port)
        task.currentDirectoryURL = URL(fileURLWithPath: AntigravityProxy.workingDirectory)
        task.environment = AntigravityProxy.childEnvironment(
            base: ProcessInfo.processInfo.environment, port: port)

        let logURL = URL(fileURLWithPath: ROOT + "/log/antigravity-launch.log")
        try? FileManager.default.createDirectory(at: logURL.deletingLastPathComponent(),
                                                 withIntermediateDirectories: true)
        if !FileManager.default.fileExists(atPath: logURL.path) {
            FileManager.default.createFile(atPath: logURL.path, contents: nil)
        }
        if let handle = try? FileHandle(forWritingTo: logURL) {
            handle.seekToEndOfFile()
            task.standardOutput = handle
            task.standardError = handle
        } else {
            task.standardOutput = FileHandle.nullDevice
            task.standardError = FileHandle.nullDevice
        }
        do {
            try task.run()
        } catch {
            return error.localizedDescription
        }
        antigravityTask = task
        let pid = task.processIdentifier
        DispatchQueue.main.asyncAfter(deadline: .now() + 1.0) {
            NSRunningApplication(processIdentifier: pid)?.activate(options: [])
        }
        return ""
    }

    func antigravityLaunchLogTail(_ count: Int = 8) -> String {
        guard let text = try? String(contentsOfFile: ROOT + "/log/antigravity-launch.log",
                                      encoding: .utf8) else { return "" }
        return text.components(separatedBy: "\n").suffix(count).joined(separator: "\n")
    }

    /// 启动后轮询确认新实例带上了代理参数。
    func launchAntigravity(port: Int) {
        DispatchQueue.main.async { self.actionLabel.stringValue = "启动 Antigravity…" }
        let error = startAntigravityProcess(port: port)
        if !error.isEmpty {
            DispatchQueue.main.async {
                self.activeLauncher = nil
                self.busy = false
                self.actionLabel.stringValue = "Antigravity 启动失败"
                self.showAlert("Antigravity 启动失败", error)
                self.refreshAntigravityStatus()
            }
            return
        }
        var running = ""
        var waited = 0.0
        while waited < 12.0 {
            running = antigravityPid()
            if !running.isEmpty { break }
            usleep(300_000)
            waited += 0.3
        }
        let state = antigravityState()
        DispatchQueue.main.async {
            self.activeLauncher = nil
            self.busy = false
            if !running.isEmpty && state.proxied {
                self.actionLabel.stringValue = "Antigravity 已启动"
                self.appendFeedback("已按代理模式启动 Antigravity（Clash \(port)）", title: "启动 Antigravity")
                self.applyAntigravityState(state)
            } else if !running.isEmpty {
                self.actionLabel.stringValue = "Antigravity 已启动，但未识别到代理参数"
                self.appendFeedback("已启动 Antigravity，但进程参数中没有 --proxy-server。\n"
                    + self.antigravityLaunchLogTail(), title: "启动 Antigravity")
                self.refreshAntigravityStatus()
            } else {
                self.actionLabel.stringValue = "Antigravity 启动失败"
                let log = self.antigravityLaunchLogTail()
                self.showAlert("Antigravity 启动失败",
                               log.isEmpty ? "进程没有出现，也没有生成启动日志。" : log)
                self.refreshAntigravityStatus()
            }
        }
    }
}
