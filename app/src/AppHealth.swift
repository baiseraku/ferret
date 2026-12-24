import Cocoa

extension AppDelegate {
    func refreshSSHStatus() {
        sshRequest = UUID()
        let request = sshRequest
        guard let server = current else {
            sshReachable = nil
            sshDetail = ""
            updateSSHUI()
            updateStatusBar()
            return
        }
        let host = server.probeHost
        sshReachable = nil
        sshDetail = ""
        updateSSHUI()
        updateStatusBar()
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            let reachable: Bool
            let detail: String
            do {
                let output = try WorkspaceProcess.run(SSHCheck.executable, SSHCheck.arguments(for: host),
                                                      timeout: SSHCheck.timeout)
                reachable = output.status == 0
                detail = reachable ? "" : output.failureMessage
            } catch {
                reachable = false
                detail = error.localizedDescription
            }
            DispatchQueue.main.async {
                guard let self, self.sshRequest == request, self.current?.probeHost == host else { return }
                self.sshReachable = reachable
                self.sshDetail = detail.trimmingCharacters(in: .whitespacesAndNewlines)
                self.updateSSHUI()
                self.updateStatusBar()
            }
        }
    }

    func refreshSSHPreview() {
        sshPreviewRequest = UUID()
        let request = sshPreviewRequest
        sshPreview = nil
        sshPreviewError = ""
        guard let server = current else {
            updateHeader()
            return
        }
        let host = server.probeHost
        if let error = validateSSHHost(host) {
            sshPreviewError = error
            updateHeader()
            return
        }
        updateHeader()
        DispatchQueue.global(qos: .utility).async { [weak self] in
            var preview: SSHConfigPreview?
            var message = ""
            do {
                let output = try WorkspaceProcess.run(SSHCheck.executable, ["-G", host], timeout: 6)
                if output.status == 0 {
                    preview = parseSSHConfigPreview(String(decoding: output.stdout, as: UTF8.self))
                    if preview == nil { message = "ssh -G 输出缺少 HostName" }
                } else {
                    message = output.failureMessage
                }
            } catch {
                message = error.localizedDescription
            }
            DispatchQueue.main.async {
                guard let self, self.sshPreviewRequest == request, self.current?.probeHost == host else { return }
                self.sshPreview = preview
                self.sshPreviewError = message.trimmingCharacters(in: .whitespacesAndNewlines)
                self.updateHeader()
            }
        }
    }

    func updateSSHUI() {
        let text: String
        if current == nil {
            text = "未配置服务器"
        } else if let reachable = sshReachable {
            text = reachable ? "SSH 正常" : "SSH 不可达"
        } else {
            text = "检查 SSH…"
        }
        statusLabel.stringValue = text
        // 高对比状态徽章：正常绿 / 异常红 / 待查中性，三种底色都配足对比度的文字。
        func paint(_ fill: NSColor, _ dot: NSColor, _ label: NSColor) {
            statusPill.body.fillColor = fill
            statusDot.fillColor = dot
            statusDot.applyColors()
            statusLabel.textColor = label
        }
        switch sshReachable {
        case .some(true): paint(Theme.accentSoft, Theme.accent, Theme.menuGreen)
        case .some(false): paint(Theme.badSoft, Theme.bad, Theme.menuRed)
        case .none: paint(Theme.raisedBG, NSColor.tertiaryLabelColor, Theme.mutedText)
        }
        statusPill.toolTip = sshDetail.isEmpty ? nil : sshDetail
        updateServerDots()
    }

    func updateProxyUI() {
        let mode = ProxyMode(rawValue: config.proxyMode ?? "auto") ?? .auto
        let fallbackLabel: String
        switch mode {
        case .auto: fallbackLabel = "自动"
        case .tun: fallbackLabel = "TUN"
        case .system: fallbackLabel = "系统代理"
        case .manual: fallbackLabel = "手动代理"
        }
        let result = proxyResult
        // 延迟和状态写在同一行：状态点、延迟、模式一眼可读。
        var summary = result?.compactSummary ?? "尚未检查"
        if let result, let latency = result.latencyMs, !summary.contains("ms") {
            summary += " · \(latency) ms"
        }
        proxySummary.stringValue = proxyInFlight ? "检查中…" : summary
        let duplicate = result.map { $0.kind == .none && $0.summaryText == $0.modeLabel } ?? false
        proxyModeLabel.stringValue = result?.modeLabel ?? fallbackLabel
        proxyModeLabel.isHidden = duplicate
        let tooltip: String
        if proxyInFlight {
            tooltip = "正在检查本机网络代理…"
        } else if let result {
            tooltip = "\(result.modeLabel) · \(result.summaryText)\n\(result.detailText)"
        } else {
            tooltip = "点刷新图标检查本机网络代理，点齿轮图标选择代理模式。"
        }
        proxySummary.toolTip = tooltip
        proxyModeLabel.toolTip = tooltip
        proxyDot.toolTip = tooltip
        let dot: NSColor
        if proxyInFlight {
            dot = NSColor.tertiaryLabelColor
        } else {
            switch result?.kind {
            case .some(.reachable): dot = Theme.accent
            case .some(.unreachable), .some(.notRunning): dot = Theme.bad
            case .some(.checking), .some(.none), nil: dot = NSColor.tertiaryLabelColor
            }
        }
        proxyDot.fillColor = dot
        proxyDot.applyColors()
        updateStatusBar()
    }
}

extension ProxyHealthResult {
    var compactSummary: String {
        guard kind == .reachable, !modeLabel.isEmpty, summaryText.hasPrefix(modeLabel) else {
            return summaryText
        }
        let state = summaryText.dropFirst(modeLabel.count).trimmingCharacters(in: .whitespaces)
        return state.isEmpty ? summaryText : state
    }
}
