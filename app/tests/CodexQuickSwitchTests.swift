import Cocoa

private func checkAccountResetLines() {
    let now = Date(timeIntervalSince1970: 1_800_000_000)
    func sample(_ seconds: Int, _ raw: Double, _ delta: Double?) -> CodexQuotaWindow {
        CodexQuotaWindow(windowId: "quota", durationSeconds: seconds, label: "额度",
                         remainingPercent: raw.rounded(), rawRemainingPercent: raw, resetsAt: nil,
                         resetsAtEpoch: delta.map { now.timeIntervalSince1970 + $0 }, isLow: raw < 10)
    }
    let line = CodexAlertPanel.nextLowReset([
        sample(604800, 0, 7200), sample(18000, 9.999, 60), sample(18000, 10, 30)
    ], now: now)
    let format = DateFormatter()
    format.locale = Locale(identifier: "zh_CN")
    format.dateFormat = "M/d HH:mm"
    precondition(line == "5h · 下次重置 " + format.string(from: now.addingTimeInterval(60)))
    precondition(CodexAlertPanel.nextLowReset([sample(18000, 10, 60)], now: now) == nil)
    precondition(CodexAlertPanel.nextLowReset([sample(18000, 3, nil)], now: now) == nil)
    precondition(CodexAlertPanel.nextLowReset([sample(604800, 0, -5)], now: now) == nil)
}

func runCodexQuickSwitchTests() throws {
    checkAccountResetLines()
    var snapshot = CodexSessionsReply(ok: true, hcAvailable: true, allIdle: true,
                                      blockingCount: 0, managedRestorableCount: 0, sessions: [])
    for state in ["separate", "disabled", "missing", "unknown"] {
        snapshot.t3 = T3CodexStatus(required: true, state: state)
        precondition(snapshot.accountBlocker != nil && snapshot.switchBlocker == nil)
        snapshot.t3 = T3CodexStatus(required: false, state: state)
        precondition(snapshot.accountBlocker == nil)
    }
    snapshot.t3 = T3CodexStatus(required: true, state: "shared")
    precondition(snapshot.accountBlocker == nil)
    let mock = CodexMockCLI()
    let coordinator = CodexSwitchCoordinator(client: mock.client())
    let bar = StatusBarController(quotaClient: QuotaClient(), coordinator: coordinator)
    var panelUpdates = 0
    var switched = 0
    var openings = 0
    var failures = 0
    coordinator.onChange = { panelUpdates += 1 }
    coordinator.onSwitched = { switched += 1 }
    bar.onOpenCodexSwitch = { refresh in
        precondition(refresh)
        openings += 1
    }
    coordinator.refreshState()
    try codexWait { !coordinator.busy }
    precondition(panelUpdates == 2)
    let menu = NSMenu()
    let calls = mock.calls
    bar.menuWillOpen(menu)
    let entries = bar.switchMenu.items
    precondition(mock.calls == calls && entries.count == 1)
    precondition(entries[0].title == "账号与重启…" && entries[0].isEnabled)
    bar.switchMenu.performActionForItem(at: 0)
    try codexWait { openings == 1 }
    precondition(mock.calls == calls)
    bar.menuDidClose(menu)

    let content = try LiquidGlassFixture.popover(appearance: NSAppearance(named: .aqua)!, short: false)
    let height = content.testDocumentHeight
    let strip = CodexQuickSwitchStrip(coordinator: coordinator) { _ in }
    content.switchStrip = strip
    content.setLoading()
    content.testLayout()
    precondition(content.testDocumentHeight > height)
    precondition(content.cards.filter { strip.isDescendant(of: $0) }.map(\.id) == ["codex"])
    precondition(uiDescendants(strip).contains { ($0 as? NSTextField)?.stringValue == "当前：当前" })

    precondition(strip.radius == 8 && strip.fillColor == Theme.raisedBG)
    precondition(strip.subviews.first?.frame.origin == NSPoint(x: 10, y: 6))
    precondition(!uiDescendants(strip).contains { ($0 as? NSTextField)?.stringValue == "另一个" })
    precondition(uiDescendants(strip).contains { ($0 as? NSButton)?.title == "账号与重启" })
    precondition(uiDescendants(strip).contains { $0.frame.size == NSSize(width: 7, height: 7) })

    mock.hcAvailable = false
    coordinator.quickSwitch(to: "next") { failures += 1 }
    try codexWait { failures == 1 }
    precondition(coordinator.sessions?.switchBlocker != nil && switched == 0)
    strip.reload()
    let warning = uiDescendants(strip).compactMap { $0 as? NSTextField }.first { $0.stringValue == coordinator.message }
    precondition(warning?.textColor == Theme.menuOrange && warning?.maximumNumberOfLines == 1)
    mock.hcAvailable = true
    mock.pending = true
    coordinator.quickSwitch(to: "next") { failures += 1 }
    try codexWait { failures == 2 }
    precondition(coordinator.pendingRecovery && !mock.calls.contains { $0.starts(with: ["sessions", "stop"]) })

    mock.pending = false
    coordinator.refreshState()
    try codexWait { !coordinator.busy }
    let before = mock.calls.count
    coordinator.quickSwitch(to: "next") { failures += 1 }
    try codexWait { !coordinator.busy }
    let commands = mock.calls.dropFirst(before)
    precondition(commands.filter { $0.starts(with: ["sessions", "list"]) }.count == 2)
    precondition(commands.contains { $0.starts(with: ["sessions", "stop"]) && $0.contains("--expected") })
    precondition(commands.last?.starts(with: ["sessions", "resume"]) == true)
    precondition(switched == 1 && failures == 2 && coordinator.currentID == "next")
    bar.menuWillOpen(menu)
    precondition(bar.switchMenu.items.count == 1)
    bar.menuDidClose(menu)

    mock.live = true
    mock.targetStatus = "auth_expired"
    coordinator.refreshState()
    try codexWait { !coordinator.busy }
    bar.menuWillOpen(menu)
    precondition(coordinator.currentID == nil && bar.switchMenu.items[0].isEnabled)
    precondition(bar.switchMenu.items.count == 1)
    bar.menuDidClose(menu)
    try checkCodexGlassPanel(coordinator, statusButton: bar.statusButton!)
    try checkCodexRename()
    FileHandle.standardError.write(Data("PASS: Codex quick switch\n".utf8))
}

private func checkCodexGlassPanel(_ coordinator: CodexSwitchCoordinator, statusButton: NSStatusBarButton) throws {
    let panel = CodexAlertPanel(coordinator: coordinator)
    let host = NSWindow(contentRect: NSRect(x: 40, y: 40, width: 60, height: 40),
                        styleMask: .borderless, backing: .buffered, defer: false)
    let alert = CodexLowAlert(accountId: "a", accountKey: "key", label: "测试", durationSeconds: 18000,
                              windowLabel: "5 小时", remainingPercent: 8, rawRemainingPercent: 8,
                              resetsAt: nil, resetsAtEpoch: nil)
    precondition(panel.show(relativeTo: host.contentView, expanded: false, alerts: [alert]))
    defer { panel.close(animated: false) }
    let child = host.childWindows!.first!
    let canvas = child.contentView as! AdaptiveView
    precondition(!child.canBecomeKey && !child.isOpaque && canvas.fillColor == .clear)
    precondition(uiDescendants(canvas).filter { $0 is GlassPlate }.count == 1)
    precondition(uiDescendants(canvas).contains { ($0 as? NSButton)?.toolTip == "关闭" })
    precondition(panel.show(relativeTo: host.contentView, expanded: true, alerts: [], refresh: false))
    RunLoop.current.run(until: Date().addingTimeInterval(0.3))
    canvas.layoutSubtreeIfNeeded()
    let views = uiDescendants(canvas)
    precondition(views.contains { ($0 as? NSButton)?.title == "重启 Codex" })
    precondition(views.filter { ($0 as? NSButton)?.title == "重启" }.count == 2)
    let cards = views.compactMap { $0 as? GlassPlate }
    precondition(cards.count == 3, "Magpie、账号和终端各一张卡")
    precondition(cards.allSatisfy { $0.radius == 14 && $0.layer?.borderWidth == 1 && $0.fillColor == Theme.cardBG })
    precondition(cards.allSatisfy { abs($0.frame.width - canvas.bounds.width + 24) < 1 })
    for tip in ["关闭", "刷新"] {
        let button = views.compactMap { $0 as? NSButton }.first { $0.toolTip == tip }
        precondition(button?.frame.size == NSSize(width: 26, height: 26))
    }

    precondition(panel.show(relativeTo: statusButton, expanded: false, alerts: [alert]))
    precondition(!child.isVisible && child.parent == nil && panel.isVisible)
    let popover = panel.popover!
    precondition(popover.isShown && popover.delegate === panel && panel.preferredEdge == .minY)
    precondition(popover.behavior == .transient && !panel.popoverShouldClose(popover))
    precondition(popover.animates == !NSWorkspace.shared.accessibilityDisplayShouldReduceMotion)
    let root = popover.contentViewController!.view
    precondition(root.isMember(of: NSView.self) && root.subviews.first is NSStackView)
    let compactHeight = popover.contentSize.height
    precondition(uiDescendants(root).filter { $0 is GlassPlate }.count == 1)
    precondition(uiDescendants(root).filter { $0 is GlassSurface }.count == 1, "只有关闭按钮使用玻璃")
    precondition(panel.show(relativeTo: statusButton, expanded: true, alerts: [], refresh: false))
    precondition(panel.popover === popover && popover.behavior == .transient && panel.popoverShouldClose(popover))
    precondition(popover.contentSize.height > compactHeight)
    precondition(uiDescendants(root).filter { $0 is GlassPlate }.count == 3)
    precondition(uiDescendants(root).filter { $0 is GlassSurface }.count == 2, "只有刷新与关闭按钮使用玻璃")
    panel.reload()
    precondition(popover.behavior == .transient && panel.popoverShouldClose(popover))
    try codexWait { !coordinator.busy }
    precondition(popover.behavior == .transient && panel.isVisible)
    popover.animates = false
    popover.performClose(nil)
    try codexWait { !panel.isVisible && panel.popover == nil && !panel.isExpanded }

    precondition(panel.show(relativeTo: statusButton, expanded: true, alerts: [], refresh: true))
    precondition(panel.popover?.behavior == .transient && panel.popoverShouldClose(panel.popover!))
    try codexWait { !coordinator.busy }
    precondition(panel.popover?.behavior == .transient && panel.isVisible)
    precondition(!panel.toggle(relativeTo: statusButton) && !panel.isVisible)
    precondition(panel.show(relativeTo: statusButton, expanded: false, alerts: [alert]))
    let old = panel.popover!
    precondition(panel.show(relativeTo: host.contentView, expanded: true, alerts: [], refresh: false))
    precondition(!old.isShown && panel.popover == nil && host.childWindows?.first?.isVisible == true)
}

private final class RenameFixture {
    private let lock = NSLock()
    private var name = "原名称"
    private var commands: [[String]] = []
    var pending = false

    var renames: [[String]] {
        lock.lock()
        defer { lock.unlock() }
        return commands
    }

    func run(_ args: [String]) throws -> Data {
        lock.lock()
        defer { lock.unlock() }
        switch args.prefix(2).joined(separator: " ") {
        case "accounts rename":
            commands.append(args)
            if args.last == "不合法" {
                return Data(#"{"ok":false,"errorCode":"invalid_label","error":"PRIVATE"}"#.utf8)
            }
            if args.last == "失效" {
                return Data(#"{"ok":false,"errorCode":"account_not_found"}"#.utf8)
            }
            name = args.last!
            return Data(#"{"ok":true,"account":{"id":"a","label":"新名称","accountKey":"k"}}"#.utf8)
        case "accounts pending":
            return Data((pending ? #"{"ok":true,"hasPending":true}"# : #"{"ok":true,"hasPending":false}"#).utf8)
        case "sessions list":
            return try JSONEncoder().encode(CodexSessionsReply(herdrEnabled: false, ok: true, hcAvailable: true, allIdle: true,
                blockingCount: 0, managedRestorableCount: 0, sessions: []))
        case "quota check":
            let low = CodexQuotaWindow(windowId: "week", durationSeconds: 604800, label: "7 天",
                                       remainingPercent: 8, rawRemainingPercent: 8, resetsAt: nil,
                                       resetsAtEpoch: Date().timeIntervalSince1970 + 600, isLow: true)
            let accounts = ["a", "b", "__live__", ""].map { id in
                CodexQuotaAccount(id: id, label: id == "a" ? name : "备用" + id, accountKey: id,
                                  isActive: id == "a", status: "fresh", errorCode: nil, plan: nil, windows: id == "b" ? [low] : [])
            }
            let magpie = CodexMagpieState(openaiBaseUrl: nil, pointsToMagpie3425: false,
                                          mcpCountOn3425: 0, conflictWarning: nil)
            return try JSONEncoder().encode(CodexQuotaCheckReply(ok: true, thresholdPercent: 10, sampledAt: "",
                activeAccountKey: "a", magpieState: magpie, accounts: accounts, lowAlerts: []))
        default:
            throw CodexSwitchError.invalid
        }
    }
}

private func checkCodexRename() throws {
    let fixture = RenameFixture()
    let coordinator = CodexSwitchCoordinator(client: CodexSwitchClient(runner: fixture.run))
    let bar = StatusBarController(quotaClient: QuotaClient(), coordinator: coordinator)
    let panel = CodexAlertPanel(coordinator: coordinator)
    let strip = CodexQuickSwitchStrip(coordinator: coordinator) { _ in }
    let updateBar = coordinator.onStatusChange
    coordinator.onStatusChange = { updateBar?(); strip.reload() }
    coordinator.refreshState()
    try codexWait { !coordinator.busy }
    let host = NSWindow(contentRect: NSRect(x: 40, y: 40, width: 60, height: 40),
                        styleMask: .borderless, backing: .buffered, defer: false)
    precondition(panel.show(relativeTo: host.contentView, expanded: true, alerts: [], refresh: false))
    defer { panel.close(animated: false) }
    let root = host.childWindows!.first!.contentView!
    let labels = uiDescendants(root).compactMap { ($0 as? NSTextField)?.stringValue }
    precondition(labels.contains("仅重启已打开的 Codex 桌面端。"))
    precondition(!labels.contains { $0.contains("受管终端") })

    func buttons() -> [NSButton] {
        return uiDescendants(root).compactMap { $0 as? NSButton }.filter {
            $0.action == #selector(CodexAlertPanel.renameAccount(_:))
        }
    }
    let resetLabels = uiDescendants(root).compactMap { $0 as? NSTextField }.filter {
        $0.stringValue.hasPrefix("7d · 下次重置")
    }
    precondition(resetLabels.count == 1)
    let removals = uiDescendants(root).compactMap { $0 as? NSButton }.filter {
        $0.action == #selector(CodexAlertPanel.removeAccount(_:))
    }
    precondition(removals.compactMap { $0.identifier?.rawValue } == ["a", "b"])
    precondition(!removals[0].isEnabled && removals[1].isEnabled)
    let renameButtons = buttons()
    precondition(renameButtons.compactMap { $0.identifier?.rawValue } == ["a", "b"])
    precondition(renameButtons.first?.toolTip == "重命名 原名称")
    precondition(renameButtons.first?.accessibilityLabel() == "重命名 原名称")
    precondition(renameButtons.allSatisfy { ($0 as? TintButton)?.fill == Theme.hover })
    if renameButtons.count == 2 {
        let firstX = renameButtons[0].convert(renameButtons[0].bounds, to: root).maxX
        let secondX = renameButtons[1].convert(renameButtons[1].bounds, to: root).maxX
        precondition(abs(firstX - secondX) < 1, "重命名按钮在行尾纵向对齐")
    }
    coordinator.renameAccount(id: "", label: "名称")
    coordinator.renameAccount(id: "__live__", label: "名称")
    coordinator.renameAccount(id: "a", label: "  原名称\n")
    coordinator.renameAccount(id: "a", label: " \n")
    precondition(!coordinator.busy && coordinator.message == "请输入账号名称。" && fixture.renames.isEmpty)
    coordinator.renameAccount(id: "a", label: " 新名称\n")
    precondition(coordinator.busy && coordinator.message == "正在重命名账号…")
    precondition(buttons().count == 2 && buttons().allSatisfy { !$0.isEnabled })
    coordinator.renameAccount(id: "a", label: "重复提交")
    try codexWait { !coordinator.busy }
    precondition(fixture.renames == [["accounts", "rename", "--id", "a", "--label", "新名称"]])
    precondition(buttons().first?.toolTip == "重命名 新名称")
    precondition(uiDescendants(root).contains { ($0 as? NSTextField)?.stringValue == "新名称" })
    precondition(uiDescendants(strip).contains { ($0 as? NSTextField)?.stringValue == "当前：新名称" })
    let menu = NSMenu()
    bar.menuWillOpen(menu)
    precondition(bar.switchMenu.items.first?.title == "账号与重启…")
    bar.menuDidClose(menu)

    coordinator.renameAccount(id: "a", label: "不合法")
    try codexWait { !coordinator.busy }
    precondition(coordinator.message.contains("名称无效") && !coordinator.message.contains("PRIVATE"))
    coordinator.renameAccount(id: "a", label: "失效")
    try codexWait { !coordinator.busy }
    precondition(coordinator.message.contains("重命名失败"))
    fixture.pending = true
    coordinator.refreshState()
    try codexWait { !coordinator.busy }
    precondition(coordinator.pendingRecovery && buttons().count == 2 && buttons().allSatisfy { !$0.isEnabled })
    coordinator.renameAccount(id: "a", label: "禁止修改")
    precondition(!coordinator.busy && fixture.renames.count == 3)
    print("PASS: Codex account rename")
}
