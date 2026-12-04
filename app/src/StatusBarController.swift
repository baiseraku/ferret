import Cocoa

final class StatusBarController: NSObject, NSMenuDelegate {
    private let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
    private let menu = NSMenu()
    private let summary = StatusSummaryView()
    private let portForwarding = NSMenuItem(title: "端口映射", action: #selector(togglePortForwarding), keyEquivalent: "")
    private let dockOption = NSMenuItem(title: "随窗口隐藏 Dock 图标", action: #selector(toggleDock), keyEquivalent: "")
    var onLaunchChatGPT: (() -> Void)?
    var onLaunchAntigravity: (() -> Void)?
    var onTogglePortForwarding: (() -> Void)?
    var onShowWindow: (() -> Void)?
    var onToggleDock: (() -> Void)?
    var onMenuOpen: (() -> Void)?
    var hideDockWhenWindowHidden = true {
        didSet { dockOption.state = hideDockWhenWindowHidden ? .on : .off }
    }

    override init() {
        super.init()
        item.button?.image = NSImage(systemSymbolName: "arrow.left.arrow.right", accessibilityDescription: "Ferret")
        item.button?.image?.isTemplate = true
        item.button?.setAccessibilityLabel("Ferret")
        menu.autoenablesItems = false
        menu.delegate = self
        let information = NSMenuItem()
        information.view = summary
        menu.addItem(information)
        menu.addItem(.separator())
        let chatGPT = NSMenuItem(title: "启动 ChatGPT", action: #selector(launchChatGPT), keyEquivalent: "")
        chatGPT.target = self
        menu.addItem(chatGPT)
        let antigravity = NSMenuItem(title: "启动 Antigravity", action: #selector(launchAntigravity), keyEquivalent: "")
        antigravity.target = self
        menu.addItem(antigravity)
        portForwarding.target = self
        menu.addItem(portForwarding)
        let open = NSMenuItem(title: "打开 Ferret", action: #selector(showWindow), keyEquivalent: "0")
        open.target = self
        menu.addItem(open)
        dockOption.target = self
        dockOption.state = .on
        menu.addItem(dockOption)
        menu.addItem(.separator())
        let quit = NSMenuItem(title: "退出 Ferret", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        quit.target = NSApp
        quit.toolTip = "退出界面和菜单栏；launchd 常驻隧道继续运行"
        menu.addItem(quit)
        item.menu = menu
        update(serverName: nil, portForwardingEnabled: false, busy: false, health: nil, traffic: nil)
    }

    static func bytes(_ value: Double) -> String {
        let units = ["B", "KB", "MB", "GB", "TB"]
        var amount = max(0, value)
        var unit = 0
        while amount >= 1024 && unit < units.count - 1 { amount /= 1024; unit += 1 }
        return String(format: unit == 0 ? "%.0f %@" : "%.1f %@", amount, units[unit])
    }

    func update(serverName: String?, portForwardingEnabled: Bool, busy: Bool, health: TunnelHealth?, traffic reading: TunnelTraffic?) {
        portForwarding.state = portForwardingEnabled ? .on : .off
        portForwarding.isEnabled = serverName != nil && !busy
        let traffic = portForwardingEnabled ? reading : nil
        summary.heading.stringValue = serverName.map { "Ferret · " + $0 } ?? "Ferret"
        let (ok, status) = TunnelStatus.menuStatus(hasServer: serverName != nil, portForwardingEnabled: portForwardingEnabled,
                                                  health: health, trafficState: traffic?.state)
        summary.connection.stringValue = "●  " + status
        summary.connection.textColor = ok.map { $0 ? Theme.menuGreen : Theme.menuOrange } ?? .textColor
        item.button?.toolTip = "Ferret · \(serverName ?? "未配置服务器")\n\(status)"
        summary.chart.samples = traffic?.samples ?? []
        let rate: (Double?) -> String = { $0.map { Self.bytes($0) + "/s" } ?? "—" }
        summary.upload.stringValue = "↑ 上传    " + rate(traffic?.uploadRate)
        summary.download.stringValue = "↓ 下载    " + rate(traffic?.downloadRate)
        let uploadTotal = portForwardingEnabled ? Self.bytes(Double(traffic?.uploaded ?? 0)) : "—"
        let downloadTotal = portForwardingEnabled ? Self.bytes(Double(traffic?.downloaded ?? 0)) : "—"
        summary.total.stringValue = "本次监控累计  ↑ \(uploadTotal)  ↓ \(downloadTotal)"
    }

    func showMenu() {
        DispatchQueue.main.async { [weak self] in self?.item.button?.performClick(nil) }
    }

    func menuWillOpen(_ menu: NSMenu) { onMenuOpen?() }
    @objc private func launchChatGPT() { DispatchQueue.main.async { [weak self] in self?.onLaunchChatGPT?() } }
    @objc private func launchAntigravity() { DispatchQueue.main.async { [weak self] in self?.onLaunchAntigravity?() } }
    @objc private func togglePortForwarding() { onTogglePortForwarding?() }
    @objc private func showWindow() { DispatchQueue.main.async { [weak self] in self?.onShowWindow?() } }
    @objc private func toggleDock() { DispatchQueue.main.async { [weak self] in self?.onToggleDock?() } }
}
