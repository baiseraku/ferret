import Cocoa

extension AppDelegate {
    // MARK: 网络代理调度

    func proxyWindowActive() -> Bool {
        window.isVisible && !window.isMiniaturized && !NSApp.isHidden && !isSleeping
    }

    func updateProxyTimer() {
        guard proxyWindowActive() else {
            proxyTimer?.invalidate()
            proxyTimer = nil
            return
        }
        guard proxyTimer == nil else { return }
        let timer = Timer(timeInterval: 30, repeats: true) { [weak self] _ in
            guard let self, self.proxyWindowActive() else { return }
            self.refreshProxy()
        }
        RunLoop.main.add(timer, forMode: .common)
        proxyTimer = timer
    }

    func refreshProxy() {
        guard !isSleeping else { return }
        if proxyInFlight {
            proxyPending = true
            return
        }
        proxyInFlight = true
        proxyVersion += 1
        let version = proxyVersion
        let mode = ProxyMode(rawValue: config.proxyMode ?? "auto") ?? .auto
        proxyResult = ProxyRefreshPlan.checkingResult(mode: mode)
        updateProxyUI()
        ProxyHealth.probe(mode: mode, manualURL: config.proxyURL) { [weak self] result in
            DispatchQueue.main.async {
                guard let self else { return }
                self.proxyInFlight = false
                guard self.proxyVersion == version else {
                    if self.proxyPending {
                        self.proxyPending = false
                        self.refreshProxy()
                    }
                    return
                }
                self.proxyResult = result
                self.proxyPending = false
                self.updateProxyUI()
            }
        }
    }

    @objc func onRefreshProxy() {
        proxyVersion += 1
        proxyPending = true
        refreshProxy()
    }

    @objc func onProxySettings() {
        guard window.attachedSheet == nil else { return }
        let mode = ProxyMode(rawValue: config.proxyMode ?? "auto") ?? .auto
        let alert = NSAlert()
        alert.messageText = "网络代理检查"
        alert.informativeText = "自动模式按 TUN、系统代理、手动代理的顺序选择来源。设置只影响本机检查，不改系统代理。"
        let popup = NSPopUpButton(frame: .zero, pullsDown: false)
        popup.addItems(withTitles: ProxyMode.allCases.map { label(for: $0) })
        popup.selectItem(at: ProxyMode.allCases.firstIndex(of: mode) ?? 0)
        let field = NSTextField(string: config.proxyURL ?? "")
        field.placeholderString = "http://127.0.0.1:7897"
        field.widthAnchor.constraint(equalToConstant: 300).isActive = true
        let hint = NSTextField(wrappingLabelWithString: "手动代理仅支持 http、https、socks5h，需带端口；不会保存账号、密码、路径或查询参数。")
        hint.font = .systemFont(ofSize: 12)
        hint.textColor = .secondaryLabelColor
        hint.maximumNumberOfLines = 2
        let stack = NSStackView(views: [caption("模式"), popup, caption("手动代理 URL"), field, hint])
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.spacing = 6
        stack.widthAnchor.constraint(equalToConstant: 320).isActive = true
        alert.accessoryView = stack
        alert.addButton(withTitle: "保存")
        alert.addButton(withTitle: "取消")
        guard alert.runModal() == .alertFirstButtonReturn else { return }
        let selected = ProxyMode.allCases[max(0, min(popup.indexOfSelectedItem, ProxyMode.allCases.count - 1))]
        var candidate = config
        candidate.proxyMode = selected.rawValue
        let raw = field.stringValue.trimmingCharacters(in: .whitespacesAndNewlines)
        if raw.isEmpty {
            if selected == .manual {
                let invalid = NSAlert()
                invalid.messageText = "手动代理地址无效"
                invalid.informativeText = "手动模式需要有效的代理地址和端口。"
                invalid.addButton(withTitle: "好")
                invalid.runModal()
                return
            }
            candidate.proxyURL = nil
        } else {
            switch ProxyHealth.validateManualProxyURL(raw) {
            case .success(let url):
                candidate.proxyURL = url
            case .failure(let error):
                let invalid = NSAlert()
                invalid.messageText = "手动代理地址无效"
                invalid.informativeText = error.localizedDescription
                invalid.addButton(withTitle: "好")
                invalid.runModal()
                return
            }
        }
        if let error = persistConfig(candidate) {
            showAction(error)
            return
        }
        let wasInFlight = proxyInFlight
        proxyVersion += 1
        proxyPending = true
        proxyResult = ProxyRefreshPlan.afterSettingsChange(inFlight: wasInFlight, mode: selected)
            ?? ProxyRefreshPlan.checkingResult(mode: selected)
        updateProxyUI()
        refreshProxy()
        showAction("已保存网络代理设置")
    }

    func label(for mode: ProxyMode) -> String {
        switch mode {
        case .auto: return "自动（TUN → 系统 → 手动）"
        case .tun: return "TUN"
        case .system: return "系统代理"
        case .manual: return "手动代理"
        }
    }
}
