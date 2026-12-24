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
        let sheet = ProxySettingsSheet(mode: mode, address: config.proxyURL ?? "",
                                       titles: ProxyMode.allCases.map { label(for: $0) })
        sheet.onSave = { [weak self] mode, address in
            guard let self else { return "主窗口不可用" }
            var candidate = self.config
            candidate.proxyMode = mode.rawValue
            candidate.proxyURL = address
            if let error = self.persistConfig(candidate) { return error }
            self.applyProxyMode(mode)
            return nil
        }
        window.beginSheet(sheet)
    }

    private func applyProxyMode(_ selected: ProxyMode) {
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
