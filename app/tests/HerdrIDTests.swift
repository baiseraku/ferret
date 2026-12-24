import Cocoa

func runHerdrIDTests() {
    let active = [
        HerdrActiveConversation(id: 104013, address: "t4j7s", title: "主分析会话",
                                cwd: "/Users/demo/PROK2", state: "live", status: "working",
                                keep: true, createdMs: 1000, lastSeenAt: 1798000000),
        HerdrActiveConversation(id: 104014, address: "t4j7t", title: "汇报梳理",
                                cwd: "/Users/demo/DSH", state: "live", status: "idle",
                                keep: false, createdMs: 2000, lastSeenAt: 1798000001),
    ]
    let status = HerdrIDStatus(
        available: true, coreOnline: true,
        currentNextId: 104049, currentAddress: "t4j8z",
        suggestedNextId: 1, suggestedAddress: "t1",
        nextOccupiedId: 104013, nextOccupiedAddress: "t4j7s", safeRunway: 104012,
        upcomingCollisionId: nil, upcomingCollisionAddress: nil, upcomingCollisionDistance: nil,
        activeCount: 2, workingCount: 1, unkeptCount: 1, occupiedCount: 20,
        active: active,
        lastReset: HerdrResetSummary(at: 1798000000, previousNextId: 500, previousAddress: "tjq",
                                     newNextId: 1, newAddress: "t1", skippedCount: 10,
                                     safeRunway: 1000, restarted: true, raced: false, message: nil),
        canReset: true, statePath: "/tmp/terminals.json", reset: nil
    )

    let panel = LiquidGlassFixture.agentPanel(appearance: NSAppearance(named: .aqua)!)
    let view = panel.content
    let tabs = uiDescendants(view).compactMap { $0 as? NSSegmentedControl }.first!
    precondition(tabs.segmentCount == 4 && tabs.label(forSegment: 3) == "Herdr")
    tabs.selectedSegment = 3
    tabs.sendAction(tabs.action, to: tabs.target)
    precondition(uiDescendants(view).contains { $0 is HerdrIDPreferences })

    let herdrView = HerdrIDPreferences()
    let host = NSView(frame: NSRect(x: 0, y: 0, width: 500, height: 420))
    herdrView.translatesAutoresizingMaskIntoConstraints = false
    host.addSubview(herdrView)
    NSLayoutConstraint.activate([
        herdrView.leadingAnchor.constraint(equalTo: host.leadingAnchor),
        herdrView.trailingAnchor.constraint(equalTo: host.trailingAnchor),
        herdrView.topAnchor.constraint(equalTo: host.topAnchor),
    ])
    herdrView.loadStatus = { done in done(.success(status)) }
    var resetCalledWith: Bool?
    herdrView.performReset = { confirmStop, done in
        resetCalledWith = confirmStop
        let updated = HerdrIDStatus(
            available: true, coreOnline: true,
            currentNextId: 1, currentAddress: "t1",
            suggestedNextId: 1, suggestedAddress: "t1",
            nextOccupiedId: 104013, nextOccupiedAddress: "t4j7s", safeRunway: 104012,
            upcomingCollisionId: nil, upcomingCollisionAddress: nil, upcomingCollisionDistance: nil,
            activeCount: 2, workingCount: 1, unkeptCount: 1, occupiedCount: 20,
            active: active, lastReset: status.lastReset, canReset: false,
            statePath: "/tmp/terminals.json",
            reset: HerdrResetSummary(at: 1798000010, previousNextId: 104049, previousAddress: "t4j8z",
                                     newNextId: 1, newAddress: "t1", skippedCount: 20,
                                     safeRunway: 104012, restarted: true, raced: false,
                                     message: "已将下一个编号重置为 t1（自动跳过 20 个已占用编号）")
        )
        done(.success(updated))
    }

    for width in [498, 718] {
        host.frame = NSRect(x: 0, y: 0, width: width, height: 420)
        herdrView.render(status: status, note: "")
        host.layoutSubtreeIfNeeded()
        let views = uiDescendants(herdrView)
        let summary = views.first { $0.identifier?.rawValue == "herdr-id-summary" }!
        let activeCard = views.first { $0.identifier?.rawValue == "herdr-id-active" }!
        let button = views.first { $0.identifier?.rawValue == "herdr-id-reset-button" } as! NSButton
        precondition(summary.frame.width > 300 && activeCard.frame.width > 300)
        precondition(button.isEnabled && button.frame.width > 0)
        let btnFrame = button.convert(button.bounds, to: summary)
        precondition(summary.bounds.contains(btnFrame))
        let labels = views.compactMap { $0 as? NSTextField }.map(\.stringValue)
        precondition(labels.contains { $0.contains("t4j8z") })
        precondition(labels.contains { $0 == "t4j7s" })
        precondition(labels.contains { $0.contains("主分析会话") })
    }

    herdrView.executeReset(confirmStop: true)
    precondition(resetCalledWith == true)
    let afterButton = uiDescendants(herdrView)
        .first { $0.identifier?.rawValue == "herdr-id-reset-button" } as! NSButton
    precondition(!afterButton.isEnabled)
    print("PASS: Herdr ID preferences UI")
}
