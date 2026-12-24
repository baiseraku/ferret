import Cocoa

final class StatusBarController: NSObject, NSMenuDelegate {
    private let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
    private let popover: StatusBarPopover
    private let menu = NSMenu()
    private var menuOpen = false
    private let dockOption = NSMenuItem(title: "随窗口隐藏 Dock 图标", action: #selector(toggleDock), keyEquivalent: "")
    var onShowWindow: (() -> Void)?
    var onShowPreview: (() -> Void)?
    private let coordinator: CodexSwitchCoordinator?
    let switchMenu = NSMenu()
    var onOpenCodexSwitch: ((Bool) -> Void)?
    var onWillOpenPopover: (() -> Void)?
    var onToggleDock: (() -> Void)?
    var onRefreshProxy: (() -> Void)?
    var onOpenRefresh: (() -> Void)?
    var onRefreshAll: (() -> Void)?
    var hideDockWhenWindowHidden = true {
        didSet { dockOption.state = hideDockWhenWindowHidden ? .on : .off }
    }
    private let reduceMotion: () -> Bool
    private let frameInterval: TimeInterval
    private let idleImage = FerretIcon.statusBarImage()
    private var previewTimer: Timer?
    private var displayOptionsObserver: NSObjectProtocol?
    private var previewCount = 0
    private var previewFrameIndex = 0
    private var oneShotAnimating = false
    private var sleeping = false
    private var connectionToolTip = ""
    var statusButton: NSStatusBarButton? { item.button }
    var isMenuOpen: Bool { menuOpen }
    var isPopoverShown: Bool { popover.isShown }
    var isPreviewAnimating: Bool { previewTimer?.isValid == true }
    var isOneShotAnimating: Bool { oneShotAnimating && isPreviewAnimating }

    init(quotaClient: QuotaClient, coordinator: CodexSwitchCoordinator? = nil,
         frameInterval: TimeInterval = 0.16,
         reduceMotion: @escaping () -> Bool = { NSWorkspace.shared.accessibilityDisplayShouldReduceMotion }) {
        self.coordinator = coordinator
        self.frameInterval = frameInterval
        self.reduceMotion = reduceMotion
        popover = StatusBarPopover(quota: quotaClient)
        super.init()
        statusButton?.image = idleImage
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
        let openPreview = NSMenuItem(title: "打开文件预览", action: #selector(showPreview), keyEquivalent: "")
        openPreview.target = self
        menu.addItem(openPreview)
        let codexSwitch = NSMenuItem(title: "Codex 账号切换", action: nil, keyEquivalent: "")
        switchMenu.autoenablesItems = false
        codexSwitch.submenu = switchMenu
        if let coordinator {
            popover.bindCodex(coordinator) { [weak self] refresh in self?.onOpenCodexSwitch?(refresh) }
        }
        menu.addItem(codexSwitch)
        dockOption.target = self
        dockOption.state = .on
        menu.addItem(dockOption)
        menu.addItem(.separator())
        let quit = NSMenuItem(title: "退出 Ferret", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        quit.target = NSApp
        menu.addItem(quit)

        popover.onOpenRefresh = { [weak self] in
            self?.onOpenRefresh?()
            guard let coordinator = self?.coordinator, !coordinator.busy else { return }
            DispatchQueue.main.async { coordinator.refreshState() }
        }
        popover.onManualRefresh = { [weak self] in
            self?.coordinator?.refreshState()
            self?.onRefreshAll?()
        }
        popover.onShowWindow = { [weak self] in self?.onShowWindow?() }
        popover.onQuit = { NSApp.terminate(nil) }
        update(serverName: nil, sshText: "未配置服务器", sshOK: nil, proxy: nil)
        displayOptionsObserver = NSWorkspace.shared.notificationCenter.addObserver(
            forName: NSWorkspace.accessibilityDisplayOptionsDidChangeNotification, object: nil, queue: .main
        ) { [weak self] _ in
            self?.updatePreviewImage()
        }
    }

    deinit {
        previewTimer?.invalidate()
        if let displayOptionsObserver {
            NSWorkspace.shared.notificationCenter.removeObserver(displayOptionsObserver)
        }
        NSStatusBar.system.removeStatusItem(item)
    }

    func setPreviewActive(_ active: Bool, count: Int) {
        previewCount = active ? max(0, count) : 0
        oneShotAnimating = false
        updateToolTip()
        updatePreviewImage()
    }

    func playClickAnimation() {
        guard previewCount == 0, !sleeping, !reduceMotion() else { return }
        stopPreviewAnimation()
        oneShotAnimating = true
        startAnimationTimer()
    }

    func setSleeping(_ sleeping: Bool) {
        self.sleeping = sleeping
        updatePreviewImage()
    }

    private func updatePreviewImage() {
        if sleeping || reduceMotion() {
            stopPreviewAnimation()
            statusButton?.image = previewCount > 0 ? FerretIcon.statusBarPreviewStaticImage() : idleImage
        } else if previewCount > 0 {
            oneShotAnimating = false
            if !isPreviewAnimating {
                startAnimationTimer()
            }
        } else if !oneShotAnimating {
            stopPreviewAnimation()
            statusButton?.image = idleImage
        }
    }

    private func startAnimationTimer() {
        let frames = FerretIcon.statusBarAnimatedFrames()
        previewFrameIndex = 0
        statusButton?.image = frames[0]
        let timer = Timer(timeInterval: frameInterval, repeats: true) { [weak self] _ in
            guard let self else { return }
            let nextIndex = self.previewFrameIndex + 1
            if self.oneShotAnimating && self.previewCount == 0 && nextIndex >= frames.count {
                self.stopPreviewAnimation()
                self.statusButton?.image = self.idleImage
                return
            }
            self.previewFrameIndex = nextIndex % frames.count
            self.statusButton?.image = frames[self.previewFrameIndex]
        }
        timer.tolerance = min(0.02, frameInterval * 0.2)
        previewTimer = timer
        RunLoop.main.add(timer, forMode: .common)
    }

    private func stopPreviewAnimation() {
        previewTimer?.invalidate()
        previewTimer = nil
        oneShotAnimating = false
    }

    func update(serverName: String?, sshText: String, sshOK: Bool?, proxy: ProxyHealthResult?) {
        popover.update(serverName: serverName, sshText: sshText, sshOK: sshOK, proxy: proxy)
        let proxyText: String
        if let proxy {
            proxyText = (proxy.kind == .none && proxy.summaryText == proxy.modeLabel)
                ? proxy.summaryText : "\(proxy.modeLabel)：\(proxy.summaryText)"
        } else {
            proxyText = "代理尚未检查"
        }
        connectionToolTip = "Ferret · \(serverName ?? "未配置服务器")\n\(sshText)\n\(proxyText)"
        updateToolTip()
    }

    private func updateToolTip() {
        let previewLine = previewCount > 0 ? "\n文件预览：\(previewCount) 个文件" : ""
        statusButton?.toolTip = connectionToolTip + previewLine
    }

    func closePopover() { popover.close() }

    @objc private func statusItemClicked(_ sender: Any?) {
        guard let button = item.button else { return }
        playClickAnimation()
        let event = NSApp.currentEvent
        let right = event?.type == .rightMouseUp || (event?.modifierFlags.contains(.control) ?? false)
        if right {
            popover.close()
            onWillOpenPopover?()
            // 挂到 item.menu 再触发点击，让系统按菜单栏原生锚点定位与屏幕边界约束弹出，
            // 避免 menu.popUp(at:in:) 在不同坐标系或屏边偏移；关闭后立即清空，恢复左键弹窗。
            item.menu = menu
            button.performClick(nil)
            if !menuOpen { item.menu = nil }
        } else {
            onWillOpenPopover?()
            popover.toggle(relativeTo: button)
        }
    }

    func menuWillOpen(_ menu: NSMenu) {
        menuOpen = true
        switchMenu.removeAllItems()
        switchMenu.addItem(withTitle: "账号与重启…", action: #selector(openCodexSwitch),
                           keyEquivalent: "").target = self
        if let notifier = coordinator?.parentNotifier {
            let toggle = switchMenu.addItem(withTitle: "低额通知主 Agent 暂停 Helper",
                                            action: #selector(toggleParentAlerts(_:)), keyEquivalent: "")
            toggle.target = self
            toggle.state = notifier.isEnabled ? .on : .off
        }
    }

    @objc private func toggleParentAlerts(_ sender: NSMenuItem) {
        guard let notifier = coordinator?.parentNotifier else { return }
        notifier.isEnabled.toggle()
        sender.state = notifier.isEnabled ? .on : .off
    }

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

    @objc private func showPreview() {
        DispatchQueue.main.async { [weak self] in self?.onShowPreview?() }
    }

    @objc private func openCodexSwitch() {
        DispatchQueue.main.async { [weak self] in self?.onOpenCodexSwitch?(true) }
    }

    @objc private func toggleDock() {
        DispatchQueue.main.async { [weak self] in self?.onToggleDock?() }
    }
}
