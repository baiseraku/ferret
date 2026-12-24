import Cocoa

final class StatusBarPopover: NSObject, NSPopoverDelegate {
    private let popover = NSPopover()
    private let content: QuotaPopoverViewController
    private let quota: QuotaClient
    func bindCodex(_ coordinator: CodexSwitchCoordinator, open: @escaping (Bool) -> Void) {
        let strip = CodexQuickSwitchStrip(coordinator: coordinator, open: open)
        content.switchStrip = strip
        coordinator.onStatusChange = { [weak self, weak strip] in
            strip?.reload()
            self?.content.refreshSize()
        }
    }

    var onOpenRefresh: (() -> Void)?
    var onManualRefresh: (() -> Void)?
    var onShowWindow: (() -> Void)?
    var onQuit: (() -> Void)?

    init(quota: QuotaClient, now: @escaping () -> Date = Date.init) {
        self.quota = quota
        content = QuotaPopoverViewController(now: now)
        super.init()
        _ = content.view
        popover.contentViewController = content
        popover.delegate = self
        popover.behavior = .transient
        popover.animates = true
        popover.contentSize = content.preferredContentSize
        content.onSizeChange = { [weak self] size in self?.popover.contentSize = size }
        content.onRefresh = { [weak self] in self?.onManualRefresh?() }
        content.onShowWindow = { [weak self] in self?.close(); self?.onShowWindow?() }
        content.onQuit = { [weak self] in self?.close(); self?.onQuit?() }
        quota.onCache = { [weak self] snapshot in if let snapshot { self?.content.applyCache(snapshot) } }
        quota.onSnapshot = { [weak self] snapshot in self?.content.apply(snapshot) }
        quota.onLoading = { [weak self] in self?.content.setLoading() }
        quota.onFailure = { [weak self] message in self?.content.showError(message) }
        quota.onFinished = { [weak self] in self?.content.finishRefreshing() }
    }

    var isShown: Bool { popover.isShown }
    var testHasDelegate: Bool { popover.delegate === self }
    var testIsCountdownRunning: Bool { content.isCountdownRunning }

    func testApply(_ snapshot: QuotaSnapshot) { content.apply(snapshot) }
    func testApplyCache(_ snapshot: QuotaSnapshot) { content.applyCache(snapshot) }
    func testSetLoading() { content.setLoading() }
    func testFinishRefreshing() { content.finishRefreshing() }
    func testStatus(_ id: String) -> String? { content.testStatus(id) }
    func testSimulateOpen() {
        content.isVisible = true
        content.startCountdown()
    }
    func testSimulateSystemClose() {
        popoverDidClose(Notification(name: NSPopover.didCloseNotification))
    }

    func update(serverName: String?, sshText: String, sshOK: Bool?, proxy: ProxyHealthResult?) {
        content.updateConnection(serverName: serverName, sshText: sshText, sshOK: sshOK, proxy: proxy)
    }

    func toggle(relativeTo button: NSStatusBarButton) {
        if popover.isShown { close() } else { show(relativeTo: button) }
    }

    func show(relativeTo button: NSStatusBarButton) {
        guard !popover.isShown else { return }
        content.screenHeight = button.window?.screen?.visibleFrame.height
            ?? NSScreen.main?.visibleFrame.height ?? 700
        content.refreshSize()
        quota.loadCache()
        popover.show(relativeTo: button.bounds, of: button, preferredEdge: .minY)
        content.scrollToTop()
        content.setPanelVisible(true)
        content.startCountdown()
        onOpenRefresh?()
    }

    func close() {
        content.setPanelVisible(false)
        if popover.isShown { popover.performClose(nil) }
        content.stopCountdown()
    }

    func popoverDidClose(_ notification: Notification) {
        content.setPanelVisible(false)
        content.stopCountdown()
    }
}
