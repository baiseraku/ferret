import Cocoa

final class StatusBarController: NSObject, NSMenuDelegate {
    private let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
    private let popover: StatusBarPopover
    private let menu = NSMenu()
    private var menuOpen = false
    private let dockOption = NSMenuItem(title: "随窗口隐藏 Dock 图标", action: #selector(toggleDock), keyEquivalent: "")
    var onShowWindow: (() -> Void)?
    var onToggleDock: (() -> Void)?
    var onRefreshProxy: (() -> Void)?
    var onOpenRefresh: (() -> Void)?
    var onRefreshAll: (() -> Void)?
    var hideDockWhenWindowHidden = true {
        didSet { dockOption.state = hideDockWhenWindowHidden ? .on : .off }
    }
    private var lastServerName: String?
    private var lastSSHText = "未配置服务器"
    private var lastSSHOK: Bool?
    private var lastProxy: ProxyHealthResult?

    init(quotaClient: QuotaClient) {
        popover = StatusBarPopover(quota: quotaClient)
        super.init()
        item.button?.image = FerretIcon.statusBarImage()
        item.button?.image?.isTemplate = true
        item.button?.setAccessibilityLabel("Ferret")
        item.button?.target = self
        item.button?.action = #selector(statusItemClicked(_:))
        item.button?.sendAction(on: [.leftMouseUp, .rightMouseUp])
        item.menu = nil

        menu.autoenablesItems = false
        menu.delegate = self
        let refresh = NSMenuItem(title: "刷新代理", action: #selector(refreshProxy), keyEquivalent: "")
        refresh.target = self
        menu.addItem(refresh)
        let open = NSMenuItem(title: "打开主窗口", action: #selector(showWindow), keyEquivalent: "0")
        open.target = self
        menu.addItem(open)
        dockOption.target = self
        dockOption.state = .on
        menu.addItem(dockOption)
        menu.addItem(.separator())
        let quit = NSMenuItem(title: "退出 Ferret", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        quit.target = NSApp
        menu.addItem(quit)

        popover.onOpenRefresh = { [weak self] in self?.onOpenRefresh?() }
        popover.onManualRefresh = { [weak self] in self?.onRefreshAll?() }
        popover.onShowWindow = { [weak self] in self?.onShowWindow?() }
        popover.onQuit = { NSApp.terminate(nil) }
        update(serverName: nil, sshText: "未配置服务器", sshOK: nil, proxy: nil)
    }

    func update(serverName: String?, sshText: String, sshOK: Bool?, proxy: ProxyHealthResult?) {
        lastServerName = serverName
        lastSSHText = sshText
        lastSSHOK = sshOK
        lastProxy = proxy
        popover.update(serverName: serverName, sshText: sshText, sshOK: sshOK, proxy: proxy)
        let proxyText: String
        if let proxy {
            proxyText = (proxy.kind == .none && proxy.summaryText == proxy.modeLabel)
                ? proxy.summaryText : "\(proxy.modeLabel)：\(proxy.summaryText)"
        } else {
            proxyText = "代理尚未检查"
        }
        item.button?.toolTip = "Ferret · \(serverName ?? "未配置服务器")\n\(sshText)\n\(proxyText)"
    }

    func closePopover() { popover.close() }

    @objc private func statusItemClicked(_ sender: Any?) {
        guard let button = item.button else { return }
        let event = NSApp.currentEvent
        let right = event?.type == .rightMouseUp || (event?.modifierFlags.contains(.control) ?? false)
        if right {
            popover.close()
            // 挂到 item.menu 再触发点击，让系统按菜单栏原生锚点定位与屏幕边界约束弹出，
            // 避免 menu.popUp(at:in:) 在不同坐标系或屏边偏移；关闭后立即清空，恢复左键弹窗。
            item.menu = menu
            button.performClick(nil)
            if !menuOpen { item.menu = nil }
        } else {
            popover.toggle(relativeTo: button)
        }
    }

    func menuWillOpen(_ menu: NSMenu) { menuOpen = true }

    func menuDidClose(_ menu: NSMenu) {
        menuOpen = false
        item.menu = nil
    }

    @objc private func refreshProxy() {
        DispatchQueue.main.async { [weak self] in self?.onRefreshProxy?() }
    }

    @objc private func showWindow() {
        DispatchQueue.main.async { [weak self] in self?.onShowWindow?() }
    }

    @objc private func toggleDock() {
        DispatchQueue.main.async { [weak self] in self?.onToggleDock?() }
    }
}
