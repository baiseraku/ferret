import Cocoa

func runManagementTests() throws {
    try runSwitchRegressionTests()
    let fm = FileManager.default
    let home = fm.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    defer { try? fm.removeItem(at: home) }
    let store = FerretSkills(home: home)
    for item in FerretSkill.allCases {
        precondition(store.state(item) == .missing)
        if item.mirrorOnly || item.preview {
            let blocked = (try? store.apply(item, expected: .missing)) == nil
            precondition(blocked && store.state(item) == .missing)
            continue
        }
        try store.apply(item, expected: .missing)
        precondition(store.state(item) == .current)
        let target = store.directory(for: item).appendingPathComponent(item.id)
        try Data("custom".utf8).write(to: target.appendingPathComponent("SKILL.md"))
        precondition(store.state(item) == .different)
        let backup = try store.apply(item, expected: .different)!
        let saved = try Data(contentsOf: backup.appendingPathComponent("SKILL.md"))
        precondition(saved == Data("custom".utf8))
        try store.apply(item, expected: .current, remove: true)
        try fm.createSymbolicLink(at: target, withDestinationURL: backup)
        precondition(store.state(item) == .protected)
    }

    let panel = LiquidGlassFixture.agentPanel(appearance: NSAppearance(named: .aqua)!)
    checkAgentSwitchLayout(panel)
    checkAgentVisibility(panel.content)
    let tabs = uiDescendants(panel.content).compactMap { $0 as? NSSegmentedControl }.first!
    tabs.selectedSegment = 1
    tabs.sendAction(tabs.action, to: tabs.target)
    panel.content.layoutSubtreeIfNeeded()
    let views = uiDescendants(panel.content)
    for skill in FerretSkill.allCases {
        precondition(views.contains { $0.identifier?.rawValue == skill.id })
    }
    precondition(views.contains { ($0 as? NSButton)?.title == "安装缺失项" })
    let remote = views.first { $0.identifier?.rawValue == "ferret-remote" }!
    let children = uiDescendants(remote)
    precondition(children.contains { ($0 as? NSTextField)?.stringValue == "仅镜像" })
    precondition(!children.contains { $0 is NSButton })
    let preview = views.first { $0.identifier?.rawValue == "ferret-preview" }!
    precondition(!uiDescendants(preview).contains { $0 is NSButton })
    precondition(FerretSkill.globalSkills.count == 3)

    tabs.selectedSegment = 2
    tabs.sendAction(tabs.action, to: tabs.target)
    panel.content.layoutSubtreeIfNeeded()
    let balance = uiDescendants(panel.content).compactMap { $0 as? BalancePreferences }.first!
    precondition(balance.frame.width > 300 && balance.frame.height > 40)
    precondition(balance.control.frame.width > 0 && !balance.control.isHiddenOrHasHiddenAncestor)
    runHerdrIDTests()

    var config = AppConfig()
    config.servers = [SavedServer(name: "Fixture", sshHost: "fixture", probeHost: "fixture")]
    let app = AppDelegate(result: ConfigLoadResult(config: config, error: nil))
    let mock = CodexMockCLI()
    app.codexCoordinator = CodexSwitchCoordinator(client: mock.client())
    func call(_ args: [String: String]) throws -> [String: Any] {
        let data = try JSONEncoder().encode(args)
        return try JSONSerialization.jsonObject(with: app.management.receive(data)) as! [String: Any]
    }
    let list = try call(["command": "ferret_workspaces"])
    precondition((list["servers"] as? [[String: String]])?.first == ["name": "Fixture", "host": "fixture"])
    for path in ["relative", "/../bad"] {
        let reply = try call(["command": "ferret_create_workspace", "host": "fixture",
                              "remotePath": path, "sandbox": "read-only"])
        precondition(reply["ok"] as? Bool == false)
    }
    let job = try call(["command": "ferret_switch_account", "accountId": String(repeating: "a", count: 32)])
    precondition(job["state"] as? String == "running")
    try codexWait { !app.codexCoordinator.busy }
    let end = try call(["command": "ferret_job", "jobId": job["jobId"] as! String])
    precondition(end["state"] as? String == "failed")
    precondition(!mock.calls.contains { $0.prefix(2) == ["accounts", "switch"] })
    print("PASS: Management bridge and skill library")
}

private func checkAgentSwitchLayout(_ panel: AgentManagementController) {
    let view = panel.content
    func switches() -> [NSSwitch] {
        view.layoutSubtreeIfNeeded()
        let card = uiDescendants(view).first { $0.identifier?.rawValue == "agent-antigravity" }!
        let items = uiDescendants(card).compactMap { $0 as? NSSwitch }
        precondition(items.count == 2)
        for item in items {
            let frame = item.convert(item.bounds, to: card)
            precondition(card.bounds.contains(frame))
        }
        return items
    }
    func positions() -> [NSRect] {
        switches().map { $0.convert($0.bounds, to: view) }
    }
    for width in [534, 754] {
        panel.window!.setContentSize(NSSize(width: width, height: 390))
        panel.window!.contentView!.layoutSubtreeIfNeeded()
        view.render(status: LiquidGlassFixture.makeAgentStatus(), integrations: [:], busy: false)
        let start = positions()
        let helper = switches().first { $0.identifier?.rawValue == "agent-feature-manage" }!
        view.onApply = { [weak view] id, feature, enabled, scope in
            precondition(id == "antigravity" && feature == "manage" && enabled && scope == .global)
            view?.render(status: LiquidGlassFixture.makeAgentStatus(), integrations: [:], busy: true,
                         message: "正在应用 Antigravity 集成…")
        }
        helper.state = .on
        helper.sendAction(helper.action, to: helper.target)
        precondition(!helper.isEnabled && helper.state == .on && switches().contains { $0 === helper })
        precondition(positions() == start)
        view.render(status: LiquidGlassFixture.makeAgentStatus(agyManagement: true), integrations: [:], busy: false,
                    message: "已更新 Antigravity 集成")
        precondition(positions() == start)
    }
}

private func checkAgentVisibility(_ view: AgentManagementView) {
    func reply(agents: [[String: Any]]) throws -> AgentStatusReply {
        let data = try JSONSerialization.data(withJSONObject: [
            "schemaVersion": 1, "ok": true, "defaultScope": "project",
            "legacyMagpieDetected": false, "agents": agents, "results": [],
        ])
        return try JSONDecoder().decode(AgentStatusReply.self, from: data)
    }
    func agent(_ id: String, _ name: String, installed: Bool, previewEnabled: Bool = false) -> [String: Any] {
        ["id": id, "name": name, "installed": installed, "enabled": false,
         "supportedScopes": ["global"], "defaultScope": NSNull(),
         "mcpScope": NSNull(), "hookScope": NSNull(),
         "syncedMirrors": 0, "totalMirrors": 0,
         "detail": ["code": "OK", "message": "", "runtimeState": "unknown"],
         "legacyMagpieDetected": false,
         "features": ["preview": [
            "name": "ferret-preview", "title": "文件预览 MCP", "enabled": previewEnabled,
            "supportedScopes": ["global"], "defaultScope": "global",
            "detail": ["code": "OK", "message": ""],
         ]]]
    }

    let base = LiquidGlassFixture.makeAgentStatus()
    view.render(status: base, integrations: [:], busy: false)
    precondition(!uiDescendants(view).contains { $0.identifier?.rawValue == "agent-zcode" })

    let residual = try! reply(agents: [
        agent("dsh", "DSH", installed: false, previewEnabled: false),
        agent("zcode", "ZCode", installed: false, previewEnabled: true),
    ])
    view.render(status: residual, integrations: [:], busy: false)
    let views = uiDescendants(view)
    precondition(!views.contains { $0.identifier?.rawValue == "agent-dsh" })
    precondition(views.contains { $0.identifier?.rawValue == "agent-zcode" })

    let empty = try! reply(agents: [agent("dsh", "DSH", installed: false)])
    view.render(status: empty, integrations: [:], busy: false)
    let emptyViews = uiDescendants(view)
    precondition(emptyViews.compactMap { $0 as? GlassPlate }.isEmpty)
    precondition(emptyViews.contains { ($0 as? NSTextField)?.stringValue == "未检测到已安装的 Agent" })

    view.render(status: base, integrations: [:], busy: false)
}
