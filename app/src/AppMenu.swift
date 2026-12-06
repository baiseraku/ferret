import Cocoa

extension AppDelegate {
    func buildMenu() {
        let main = NSMenu()
        let appItem = NSMenuItem()
        main.addItem(appItem)
        let appMenu = NSMenu()
        appMenu.addItem(withTitle: "显示窗口", action: #selector(onShowWindow), keyEquivalent: "0")
        appMenu.addItem(withTitle: "打开文件预览", action: #selector(onShowPreview), keyEquivalent: "")
        let dockItem = NSMenuItem(title: "随窗口隐藏 Dock 图标", action: #selector(onToggleDockVisibility), keyEquivalent: "")
        dockItem.state = hideDockWhenWindowHidden ? .on : .off
        appMenu.addItem(dockItem)
        dockMenuItem = dockItem
        appMenu.addItem(NSMenuItem.separator())
        appMenu.addItem(withTitle: "隐藏 Ferret", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
        appMenu.addItem(NSMenuItem.separator())
        appMenu.addItem(withTitle: "退出 Ferret", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        appItem.submenu = appMenu

        // 编辑菜单：输入框与文本视图的 ⌘C / ⌘V / ⌘A 需要它。
        let editItem = NSMenuItem()
        main.addItem(editItem)
        let editMenu = NSMenu(title: "编辑")
        editMenu.addItem(withTitle: "撤销", action: Selector(("undo:")), keyEquivalent: "z")
        editMenu.addItem(withTitle: "重做", action: Selector(("redo:")), keyEquivalent: "Z")
        editMenu.addItem(NSMenuItem.separator())
        editMenu.addItem(withTitle: "剪切", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        editMenu.addItem(withTitle: "复制", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        editMenu.addItem(withTitle: "粘贴", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        editMenu.addItem(withTitle: "全选", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        editItem.submenu = editMenu

        let windowItem = NSMenuItem()
        let windowMenu = NSMenu(title: "窗口")
        windowMenu.addItem(withTitle: "最小化", action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m")
        windowMenu.addItem(withTitle: "关闭窗口", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        windowItem.submenu = windowMenu
        main.addItem(windowItem)
        NSApp.windowsMenu = windowMenu
        NSApp.mainMenu = main
    }

    @objc func onShowWindow() {
        presentingWindow = true
        defer { presentingWindow = false; updateDockVisibility() }
        NSApp.setActivationPolicy(.regular)
        NSApp.unhide(nil)
        if window.isMiniaturized { window.deminiaturize(nil) }
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        updateProxyTimer()
        refreshProxy()
        refreshSSHStatus()
        refreshSSHPreview()
    }

    @objc func onShowPreview() {
        previewPanel.present(focus: true)
    }

    @objc func onToggleDockVisibility() {
        hideDockWhenWindowHidden.toggle()
        syncDockOptionUI()
        updateDockVisibility()
    }

    func syncDockOptionUI() {
        dockMenuItem?.state = hideDockWhenWindowHidden ? .on : .off
        statusBar?.hideDockWhenWindowHidden = hideDockWhenWindowHidden
    }

    func updateDockVisibility() {
        guard !presentingWindow else { return }
        let visible = window.isVisible && !window.isMiniaturized && !NSApp.isHidden
        let policy: NSApplication.ActivationPolicy = hideDockWhenWindowHidden && !visible ? .accessory : .regular
        if NSApp.activationPolicy() != policy { NSApp.setActivationPolicy(policy) }
    }

    func buildStatusBar() {
        let bar = StatusBarController(quotaClient: quotaClient)
        bar.hideDockWhenWindowHidden = hideDockWhenWindowHidden
        bar.onShowWindow = { [weak self] in self?.onShowWindow() }
        bar.onShowPreview = { [weak self] in self?.onShowPreview() }
        bar.onToggleDock = { [weak self] in self?.onToggleDockVisibility() }
        bar.onRefreshProxy = { [weak self] in self?.onRefreshProxy() }
        bar.onOpenRefresh = { [weak self] in
            guard let self else { return }
            self.refreshSSHStatus()
            self.refreshProxy()
            self.quotaClient.refresh(force: false)
        }
        bar.onRefreshAll = { [weak self] in
            guard let self else { return }
            self.refreshSSHStatus()
            self.refreshProxy()
            self.quotaClient.refresh(force: true)
        }
        statusBar = bar
        updateStatusBar()
    }

    func updateStatusBar() {
        let ssh: String
        if current == nil {
            ssh = "未配置服务器"
        } else if let reachable = sshReachable {
            ssh = reachable ? "SSH 正常" : "SSH 不可达"
        } else {
            ssh = "检查 SSH…"
        }
        statusBar?.update(serverName: current?.name, sshText: ssh,
                          sshOK: current == nil ? nil : sshReachable, proxy: proxyResult)
    }

    func applicationDidBecomeActive(_ notification: Notification) {
        updateProxyTimer()
        refreshProxy()
    }

    func applicationDidHide(_ notification: Notification) {
        updateDockVisibility()
        updateProxyTimer()
        statusBar?.closePopover()
    }

    func applicationDidUnhide(_ notification: Notification) {
        updateDockVisibility()
        updateProxyTimer()
        refreshProxy()
    }

    func windowDidBecomeKey(_ notification: Notification) {
        updateDockVisibility()
        updateProxyTimer()
    }

    func windowDidMiniaturize(_ notification: Notification) {
        updateDockVisibility()
        updateProxyTimer()
    }

    func windowDidDeminiaturize(_ notification: Notification) {
        updateDockVisibility()
        updateProxyTimer()
        refreshProxy()
    }

    func windowShouldClose(_ sender: NSWindow) -> Bool {
        sender.orderOut(nil)
        updateDockVisibility()
        updateProxyTimer()
        return false
    }

    func applicationWillTerminate(_ notification: Notification) {
        previewIPC.stop()
        annotationStore.cleanup()
        statusBar?.setSleeping(true)
        proxyTimer?.invalidate()
        proxyTimer = nil
        quotaClient.cancel()
        NSWorkspace.shared.notificationCenter.removeObserver(self)
    }

    @objc func onSystemSleep() {
        isSleeping = true
        statusBar?.setSleeping(true)
        proxyVersion += 1
        proxyPending = false
        proxyTimer?.invalidate()
        proxyTimer = nil
        statusBar?.closePopover()
        updateStatusBar()
    }

    @objc func onSystemWake() {
        isSleeping = false
        statusBar?.setSleeping(false)
        proxyVersion += 1
        updateProxyTimer()
        refreshProxy()
        refreshSSHStatus()
        updateStatusBar()
    }
}
