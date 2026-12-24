import Cocoa

private final class FakeDesktop: DesktopRestarting {
    var needsLaunch = false
    var refuse = false
    var events: [String] = []

    func prepare(_ done: @escaping (String?) -> Void) {
        events.append("prepare")
        needsLaunch = !refuse
        done(refuse ? "取消退出" : nil)
    }

    func reopen(done: @escaping (String) -> Void) {
        needsLaunch = false
        events.append("reopen")
        done("测试重启")
    }
}

func runDesktopTests() throws {
    for scenario in ["ok", "failed", "refused", "stale", "stop"] {
        let mock = CodexMockCLI()
        let desktop = FakeDesktop()
        desktop.refuse = scenario == "refused"
        mock.failSwitch = scenario == "failed"
        mock.failStop = scenario == "stop"
        let owner = CodexSwitchCoordinator(client: mock.client())
        owner.desktop = desktop
        owner.quickSwitch(to: "next", lowSource: scenario == "stale" ? "old" : nil) {}
        try codexWait { !owner.busy }
        let swaps = mock.calls.filter { $0.prefix(2) == ["accounts", "switch"] }
        precondition(!mock.calls.contains { $0.first == "desktop" || $0.contains("--resume") })
        switch scenario {
        case "ok":
            precondition(swaps.count == 1 && swaps[0].suffix(2) == ["--source-key", "key"])
            precondition(desktop.events == ["prepare", "reopen"] && owner.message.contains("测试重启"))
            precondition(mock.calls.filter { $0.prefix(2) == ["sessions", "resume"] }.count == 1)
        case "failed", "stop":
            precondition(desktop.events == ["prepare", "reopen"] && !owner.switchCompleted)
        case "refused":
            precondition(desktop.events == ["prepare"] && swaps.isEmpty)
        default:
            precondition(desktop.events.isEmpty && swaps.isEmpty)
        }
    }
    func candidate(_ value: Double) -> CodexQuotaAccount {
        let window = CodexQuotaWindow(windowId: "week", durationSeconds: 604800, label: "7 天",
            remainingPercent: value.rounded(), rawRemainingPercent: value, resetsAt: nil,
            resetsAtEpoch: nil, isLow: value < 10)
        return CodexQuotaAccount(id: "b", label: "B", accountKey: "b", isActive: false,
            status: "fresh", errorCode: nil, plan: nil, windows: [window])
    }
    precondition(candidate(9.999).availableQuota == nil && candidate(10).availableQuota == 10)
    let base = CodexMockCLI()
    let delegate = base.client()
    var sampled: CodexQuotaCheckReply?
    delegate.checkQuota { sampled = try? $0.get() }
    try codexWait { sampled != nil }
    guard let sample = sampled else { preconditionFailure() }
    let fresh = CodexQuotaCheckReply(ok: true, thresholdPercent: 10, sampledAt: sample.sampledAt,
        activeAccountKey: "key", magpieState: sample.magpieState,
        accounts: [sample.accounts[0], candidate(12)], lowAlerts: sample.lowAlerts)
    precondition(fresh.allowsLowSwitch(from: "key", to: "b"))
    precondition(!fresh.allowsLowSwitch(from: "old", to: "b"))
    let viewOwner = CodexSwitchCoordinator(client: delegate)
    viewOwner.cacheAccounts(fresh)
    let panel = CodexAlertPanel(coordinator: viewOwner)
    precondition(uiDescendants(panel.compactActions()).contains { ($0 as? NSButton)?.action == #selector(CodexAlertPanel.expand) })
    try checkRestartOnly()
    print("PASS: shared switch restarts Desktop without sending thread commands")
}

private func checkRestartOnly() throws {
    for scenario in ["all", "one", "busy", "changed", "pending", "partialStop", "partialResume", "refuse"] {
        let mock = CodexMockCLI()
        let desktop = FakeDesktop()
        let owner = CodexSwitchCoordinator(client: mock.client())
        owner.desktop = desktop
        owner.onSwitched = { preconditionFailure("不应发送切号事件") }
        owner.onSwitchCycleFinished = { _ in preconditionFailure("不应通知父终端切号") }
        if scenario == "busy" { mock.state = "working" }
        owner.refreshState()
        try codexWait { !owner.busy }
        let before = mock.calls.count
        mock.pending = scenario == "pending"
        mock.failStop = scenario == "partialStop"
        mock.partial = scenario == "partialResume"
        desktop.refuse = scenario == "refuse"
        if scenario == "changed" { mock.state = "working" }
        owner.restartCodex(only: ["one", "changed"].contains(scenario) ? owner.sessions?.sessions.first : nil)
        owner.restartCodex()
        try codexWait { !owner.busy }
        let commands = mock.calls.dropFirst(before)
        precondition(owner.currentID == "current" && !owner.switchCompleted)
        precondition(!commands.contains { $0.first == "accounts" && $0.last != "pending" })
        let stops = commands.filter { $0.starts(with: ["sessions", "stop"]) }
        let resumes = commands.filter { $0.starts(with: ["sessions", "resume"]) }
        if ["pending", "one", "changed"].contains(scenario) {
            precondition(desktop.events.isEmpty)
        } else if scenario == "refuse" {
            precondition(desktop.events == ["prepare"])
        } else {
            precondition(desktop.events == ["prepare", "reopen"])
        }
        if ["busy", "changed", "pending", "refuse"].contains(scenario) {
            precondition(stops.isEmpty && resumes.isEmpty)
        } else {
            precondition(stops.count == 1 && stops[0].contains("--expected") && resumes.count == 1)
            precondition(resumes[0].last == (["one", "partialStop"].contains(scenario) ? "a" : "a,b"))
            precondition(owner.hasPaused == (scenario == "partialResume"))
        }
    }
}
