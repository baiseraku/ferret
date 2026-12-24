import Cocoa

private final class CodexNoticeWindow: NSPanel {
    let body = AdaptiveView()
    weak var stack: NSStackView?
    override var canBecomeKey: Bool { false }
    override var canBecomeMain: Bool { false }
}

private final class CodexDrawerDocument: NSView {
    override var isFlipped: Bool { true }
}

final class CodexAlertPanel: NSObject, NSPopoverDelegate {
    let coordinator: CodexSwitchCoordinator
    var onDismiss: (([CodexLowAlert]) -> Void)?
    private(set) var isExpanded = false
    var isVisible: Bool { popover?.isShown == true || (!closing && panel?.isVisible == true) }
    private(set) var popover: NSPopover?
    let preferredEdge: NSRectEdge = .minY
    private var editingName = false
    private var preservingScroll = false
    private var panel: CodexNoticeWindow?
    private var login: CodexLoginController?
    private let makeLogin: (CodexQuotaAccount?) -> CodexLoginController
    private weak var anchor: NSView?
    private(set) var alerts: [CodexLowAlert] = []
    private var scrollOffset: CGFloat = 0
    private weak var list: NSScrollView?
    private var width: CGFloat = 400
    private var closing = false
    private var animationToken = 0
    private var timer: Timer?
    private var target: NSRect?
    private var below: Bool?
    private var offset: NSPoint {
        below == true ? NSPoint(x: 0, y: 8) : NSPoint(x: -10, y: 0)
    }

    init(coordinator: CodexSwitchCoordinator = CodexSwitchCoordinator(),
         makeLogin: @escaping (CodexQuotaAccount?) -> CodexLoginController = { CodexLoginController(account: $0) }) {
        self.coordinator = coordinator
        self.makeLogin = makeLogin
        super.init()
        coordinator.onChange = { [weak self] in
            guard let self, self.isExpanded else { return }
            self.render()
        }
    }

    @discardableResult
    func toggle(relativeTo button: NSView?) -> Bool {
        if isVisible && anchor === button {
            close()
            return false
        }
        return show(relativeTo: button, expanded: true, alerts: [])
    }

    @discardableResult
    func show(relativeTo button: NSView?, expanded: Bool, alerts: [CodexLowAlert], refresh: Bool = true) -> Bool {
        guard !editingName else { return false }
        if let login {
            if expanded { login.show() }
            return false
        }
        if coordinator.busy && isExpanded && !expanded { return false }
        guard let button, let host = button.window, host.screen != nil || NSScreen.main != nil else {
            return false
        }
        if button is NSStatusBarButton {
            if panel != nil { close(animated: false) }
        } else if popover != nil {
            close(animated: false)
        }
        if anchor !== button || !isVisible {
            below = nil
            scrollOffset = 0
            preservingScroll = false
            list = nil
        }
        anchor = button
        self.alerts = alerts
        isExpanded = expanded
        if closing { target = nil }
        closing = false
        if expanded && refresh && !coordinator.busy {
            coordinator.refreshState(reuse: true) // 同步 onChange 负责首次绘制。
        } else {
            render()
        }
        return isVisible
    }

    func close(animated: Bool = true) {
        login?.onCancelled = nil
        login?.cancel()
        login = nil
        resetPresentation()
        dismissPopover(animated: animated)
        guard let window = panel else { return }
        if animated && closing { return }
        closing = true
        let end = (target ?? window.frame).offsetBy(dx: offset.x, dy: offset.y)
        move(window, to: end, alpha: 0, duration: animated && window.isVisible ? 0.15 : 0) {
            window.parent?.removeChildWindow(window)
            window.orderOut(nil)
            self.panel = nil
            self.target = nil
            self.closing = false
        }
    }

    private func resetPresentation() {
        list = nil
        anchor = nil
        isExpanded = false
        alerts.removeAll()
        preservingScroll = false
        scrollOffset = 0
    }

    private func dismissPopover(animated: Bool) {
        guard let popover else { return }
        // 主动关闭或临时隐藏后，旧弹窗的异步回调不能清除新锚点。
        self.popover = nil
        if !animated { popover.animates = false }
        popover.performClose(nil)
    }

    func popoverShouldClose(_ closed: NSPopover) -> Bool {
        popover !== closed || isExpanded
    }

    func popoverDidClose(_ notification: Notification) {
        guard let closed = notification.object as? NSPopover, popover === closed else { return }
        popover = nil
        resetPresentation()
    }

    private func hideForDialog() {
        scrollOffset = list?.contentView.bounds.minY ?? scrollOffset
        dismissPopover(animated: false)
        panel?.orderOut(nil)
    }

    private func showPopover(_ stack: NSStackView, size: NSSize, inset: CGFloat, button: NSStatusBarButton) {
        let popover = self.popover ?? NSPopover()
        if self.popover == nil {
            let controller = NSViewController()
            controller.view = NSView(frame: NSRect(origin: .zero, size: size))
            popover.contentViewController = controller
            popover.delegate = self
            // 必须在 show 之前设为 .transient，AppKit 才会注册点击外部自动收回监听；
            // 低额紧凑提醒的防误关由 popoverShouldClose 控制。
            popover.behavior = .transient
            self.popover = popover
        }
        guard let root = popover.contentViewController?.view else { return }
        root.subviews.forEach { $0.removeFromSuperview() }
        pinView(stack, in: root, horizontal: inset, vertical: inset)
        popover.animates = !NSWorkspace.shared.accessibilityDisplayShouldReduceMotion
        popover.contentSize = size
        if !popover.isShown {
            popover.show(relativeTo: button.bounds, of: button, preferredEdge: preferredEdge)
            if !popover.isShown {
                self.popover = nil
                resetPresentation()
                return
            }
        }
        root.layoutSubtreeIfNeeded()
    }

    // 从当前实际帧接续，连点反向和异步改高均可中途转向。
    private func move(_ window: NSWindow, to end: NSRect, alpha: CGFloat,
                      duration: TimeInterval, completion: (() -> Void)? = nil) {
        animationToken += 1
        let token = animationToken
        timer?.invalidate()
        timer = nil
        guard duration > 0, !NSWorkspace.shared.accessibilityDisplayShouldReduceMotion else {
            window.setFrame(end, display: true)
            window.alphaValue = alpha
            completion?()
            return
        }
        let start = window.frame
        let opacity = window.alphaValue
        let began = CACurrentMediaTime()
        let timer = Timer(timeInterval: 1 / 60, repeats: true) { [weak self] timer in
            guard let self, self.animationToken == token else { timer.invalidate(); return }
            let t = min(1, (CACurrentMediaTime() - began) / duration)
            let remaining = CGFloat(pow(1 - t, 3))
            func blend(_ a: CGFloat, _ b: CGFloat) -> CGFloat { b + (a - b) * remaining }
            let frame = NSRect(x: blend(start.minX, end.minX), y: blend(start.minY, end.minY),
                               width: blend(start.width, end.width), height: blend(start.height, end.height))
            window.setFrame(frame, display: true)
            window.alphaValue = blend(opacity, alpha)
            if t == 1 {
                timer.invalidate()
                self.timer = nil
                completion?()
            }
        }
        self.timer = timer
        RunLoop.main.add(timer, forMode: .common)
    }

    private func makeWindow() -> CodexNoticeWindow {
        let window = CodexNoticeWindow(contentRect: .zero,
            styleMask: [.nonactivatingPanel, .borderless], backing: .buffered, defer: false)
        panel = window
        window.animationBehavior = .none
        window.isReleasedWhenClosed = false
        window.hidesOnDeactivate = false
        window.hasShadow = true
        window.level = .popUpMenu
        window.collectionBehavior = [.moveToActiveSpace, .fullScreenAuxiliary]
        window.isOpaque = false
        window.backgroundColor = .clear
        let canvas = AdaptiveView()
        canvas.radius = GlassRadius.sidebar
        window.contentView = canvas
        if #available(macOS 26.0, *) {
            let surface = GlassSurface(radius: GlassRadius.sidebar, clear: true)
            pinView(surface, in: canvas, horizontal: 0, vertical: 0)
            pinView(window.body, in: surface.body, horizontal: 0, vertical: 0)
        } else {
            let material = NSVisualEffectView()
            material.material = .popover
            material.blendingMode = .behindWindow
            material.state = .active
            pinView(material, in: canvas, horizontal: 0, vertical: 0)
            window.body.fillColor = Theme.windowWash
            pinView(window.body, in: material, horizontal: 0, vertical: 0)
        }
        window.body.radius = GlassRadius.sidebar
        window.body.strokeColor = Theme.glassRim
        return window
    }

    private func render() {
        guard login == nil, !editingName, let button = anchor, let host = button.window,
              let screen = host.screen ?? NSScreen.main else { return }
        let frame = screen.visibleFrame.insetBy(dx: 8, dy: 8)
        let rect = host.convertToScreen(button.convert(button.bounds, to: nil))
        width = min(isExpanded ? 462 : 368, frame.width)
        // 刷新时清单短暂为空，不能让占位内容把原滚动位置重置为零。
        if !preservingScroll { scrollOffset = list?.contentView.bounds.minY ?? scrollOffset }
        preservingScroll = coordinator.busy && coordinator.sessions == nil && coordinator.quota == nil
        let header = panelHeader()
        let footer = isExpanded ? actions() : compactActions()
        let body = vertical(isExpanded ? details() : summary(alerts), spacing: 8)
        let inset: CGFloat = 12
        let contentWidth = width - 2 * inset
        body.widthAnchor.constraint(equalToConstant: contentWidth).isActive = true
        let bodyHeight = ceil(body.fittingSize.height)
        let document = CodexDrawerDocument(frame: NSRect(x: 0, y: 0, width: contentWidth, height: bodyHeight))
        body.frame = document.bounds
        document.addSubview(body)
        let scroll = NSScrollView()
        scroll.drawsBackground = false
        scroll.hasVerticalScroller = true
        scroll.autohidesScrollers = true
        scroll.scrollerStyle = .overlay
        scroll.documentView = document
        list = scroll
        let fixed = 2 * inset + 12 + header.fittingSize.height + (footer.map { 12 + $0.fittingSize.height } ?? 0)
        let top = min(frame.maxY, rect.minY - 5)
        let room = top - frame.minY
        let height = min(frame.height, 630, ceil(fixed + bodyHeight))
        if below == nil {
            below = button is NSStatusBarButton || (rect.midY >= frame.midY && room >= height)
        }
        let size = NSSize(width: width, height: below == true ? min(height, max(1, room)) : height)
        let visible = max(0, size.height - fixed)
        let viewport = scroll.heightAnchor.constraint(equalToConstant: visible)
        viewport.priority = .defaultLow
        viewport.isActive = true
        let stack = vertical([header, scroll, footer].compactMap { $0 }, spacing: 12)
        let position = NSPoint(x: 0, y: max(0, min(scrollOffset, bodyHeight - visible)))
        if let statusButton = button as? NSStatusBarButton {
            showPopover(stack, size: size, inset: inset, button: statusButton)
            document.scroll(position)
            return
        }
        let window = panel ?? makeWindow()
        window.stack?.removeFromSuperview()
        pinView(stack, in: window.body, horizontal: inset, vertical: inset)
        window.stack = stack
        let x = below == true ? rect.midX - width / 2 : rect.maxX + 8
        let y = below == true ? top - size.height : rect.minY
        let end = NSRect(x: max(frame.minX, min(x, frame.maxX - width)),
                         y: max(frame.minY, min(y, frame.maxY - size.height)),
                         width: width, height: size.height)
        window.level = host.level
        window.collectionBehavior = [.fullScreenAuxiliary]
        let opening = !window.isVisible
        if opening {
            let reduce = NSWorkspace.shared.accessibilityDisplayShouldReduceMotion
            window.setFrame(reduce ? end : end.offsetBy(dx: offset.x, dy: offset.y), display: false)
            window.alphaValue = reduce ? 1 : 0
            window.orderFrontRegardless()
        }
        if window.parent !== host {
            window.parent?.removeChildWindow(window)
            host.addChildWindow(window, ordered: .above)
        }
        window.contentView?.layoutSubtreeIfNeeded()
        document.scroll(position)
        guard opening || end != target else { return }
        target = end
        move(window, to: end, alpha: 1, duration: opening ? 0.18 : 0.16)
    }

    func vertical(_ views: [NSView], spacing: CGFloat = 6) -> NSStackView {
        let stack = NSStackView(views: views)
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.spacing = spacing
        for view in views { view.widthAnchor.constraint(equalTo: stack.widthAnchor).isActive = true }
        return stack
    }

    static func percentText(_ raw: Double) -> String {
        if raw >= 9.995 && raw < 10 { return "< 10%" }
        return String(format: "%.2f%%", raw)
    }

    private func actions() -> NSView? {
        let text = coordinator.switchHint
        guard !text.isEmpty else { return nil }
        let message = NSTextField(wrappingLabelWithString: text)
        message.font = .systemFont(ofSize: 12)
        message.textColor = coordinator.message.isEmpty ? Theme.mutedText : .labelColor
        message.preferredMaxLayoutWidth = width - 24
        return vertical([message], spacing: 6)
    }

    @objc func hide() { close() }

    @objc func later() {
        onDismiss?(alerts)
        close()
    }

    @objc func expand() { show(relativeTo: anchor, expanded: true, alerts: alerts) }

    @objc func retryDaemon() { coordinator.retryPendingRecovery() }

    @objc func retrySessions() { coordinator.retryResumePaused() }

    @objc func reload() { coordinator.refreshState() }

    @objc func switchToAccount(_ sender: NSButton) {
        guard let target = sender.identifier?.rawValue else { return }
        coordinator.quickSwitch(to: target) { [weak self] in self?.render() }
    }

    @objc func loginAccount() { presentLogin(nil) }

    @objc func reloginAccount(_ sender: NSButton) {
        guard let id = sender.identifier?.rawValue,
              let account = coordinator.registeredAccounts.first(where: { $0.id == id }),
              account.requiresEnrollment else { return }
        presentLogin(account)
    }

    private func presentLogin(_ account: CodexQuotaAccount?) {
        guard login == nil, !editingName, !coordinator.busy, !coordinator.pendingRecovery else { return }
        let controller = makeLogin(account)
        login = controller
        let restore: () -> Void = { [weak self, weak controller] in
            guard let self, let controller, self.login === controller else { return }
            self.login = nil
            self.coordinator.refreshState()
        }
        controller.onCompleted = restore
        controller.onCancelled = restore
        hideForDialog()
        controller.show()
    }

    @objc func registerAccount() {
        editAccountName(existing: nil)
    }

    @objc func removeAccount(_ sender: NSButton) {
        guard !editingName, !coordinator.busy, !coordinator.pendingRecovery,
              let id = sender.identifier?.rawValue, id != coordinator.currentID,
              let account = coordinator.registeredAccounts.first(where: { $0.id == id }),
              !account.isActive else { return }
        let dialog = NSAlert()
        dialog.messageText = "删除本地账号「\(account.label)」？"
        dialog.informativeText = "将移除 Ferret 保存的账号和登录凭据，不会注销 OpenAI 账号。"
        dialog.addButton(withTitle: "取消")
        dialog.addButton(withTitle: "删除").hasDestructiveAction = true
        editingName = true
        hideForDialog()
        let result = dialog.runModal()
        editingName = false
        guard anchor != nil else { return }
        render()
        if result == .alertSecondButtonReturn { coordinator.removeAccount(id: id) }
    }

    @objc func renameAccount(_ sender: NSButton) {
        guard let id = sender.identifier?.rawValue,
              let account = coordinator.registeredAccounts.first(where: { $0.id == id }) else { return }
        editAccountName(existing: account)
    }

    private func editAccountName(existing: CodexQuotaAccount?) {
        guard !editingName, !coordinator.busy, !coordinator.pendingRecovery else { return }
        let dialog = NSAlert()
        dialog.messageText = existing == nil ? "登记当前 Codex 账号" : "重命名 Codex 账号"
        dialog.informativeText = "输入便于区分的名称。"
        let field = NSTextField(frame: NSRect(x: 0, y: 0, width: 240, height: 24))
        field.stringValue = existing?.label ?? ""
        dialog.accessoryView = field
        dialog.window.initialFirstResponder = field
        dialog.addButton(withTitle: existing == nil ? "登记" : "保存")
        dialog.addButton(withTitle: "取消")
        editingName = true
        hideForDialog()
        let result = dialog.runModal()
        editingName = false
        guard anchor != nil else { return }
        let label = field.stringValue.trimmingCharacters(in: .whitespacesAndNewlines)
        guard result == .alertFirstButtonReturn, !coordinator.busy else { return render() }
        if let existing {
            guard existing.label != label else { return render() }
            coordinator.renameAccount(id: existing.id, label: label)
            if !isVisible { render() }
        } else {
            coordinator.enrollCurrent(label: label)
        }
    }
}
