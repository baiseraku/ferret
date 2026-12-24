import Foundation

private final class DeferredCLI {
    struct State {
        var sessions: [CodexSwitchSession] = []
        var active = "A"
        var offline = false
        var pending = false
        var mismatch = false
        var failResume = false
        var calls: [[String]] = []
    }

    private let lock = NSLock()
    private var state = State()

    func update(_ change: (inout State) -> Void) {
        lock.lock()
        defer { lock.unlock() }
        change(&state)
    }

    func calls(_ action: String) -> [[String]] {
        lock.lock()
        defer { lock.unlock() }
        return state.calls.filter { $0[1] == action }
    }

    func coordinator() -> CodexSwitchCoordinator {
        CodexSwitchCoordinator(client: CodexSwitchClient(runner: run), pollInterval: 0.05)
    }

    private func run(_ args: [String]) throws -> Data {
        lock.lock()
        defer { lock.unlock() }
        state.calls.append(args)
        let encoder = JSONEncoder()
        switch args[1] {
        case "check":
            let accounts = ["A", "B", "C"].map { id in
                CodexQuotaAccount(id: id, label: "账号" + id, accountKey: id, isActive: id == state.active,
                                  status: "fresh", errorCode: nil, plan: nil, windows: [])
            }
            let magpie = CodexMagpieState(openaiBaseUrl: nil, pointsToMagpie3425: false,
                                          mcpCountOn3425: 0, conflictWarning: nil)
            return try encoder.encode(CodexQuotaCheckReply(ok: true, thresholdPercent: 10, sampledAt: "",
                activeAccountKey: state.active, magpieState: magpie, accounts: accounts, lowAlerts: []))
        case "pending":
            return Data((state.pending ? #"{"ok":true,"hasPending":true}"# : #"{"ok":true,"hasPending":false}"#).utf8)
        case "list":
            let count = state.sessions.filter { !$0.isIdle }.count
            return try encoder.encode(CodexSessionsReply(ok: true, hcAvailable: !state.offline, allIdle: count == 0,
                blockingCount: count, managedRestorableCount: state.sessions.filter(\.canAutoRestore).count,
                sessions: state.sessions))
        case "switch":
            state.active = args.last!
            return try JSONSerialization.data(withJSONObject: ["ok": true, "activeId": state.active,
                                                               "toId": state.active, "daemonStatus": "restarted"])
        case "stop", "resume":
            let stopping = args[1] == "stop"
            let mismatch = stopping && state.mismatch
            if mismatch { state.mismatch = false }
            let fail = mismatch || (!stopping && state.failResume)
            let results = args[3].components(separatedBy: ",").map { id in
                CodexInstanceResult(instanceId: id, ok: !fail, status: stopping && !fail ? "stopped" : "running",
                    sessionId: state.sessions.first { $0.instanceId == id }?.sessionId, childPid: nil,
                    error: mismatch ? "expectation_mismatch" : nil)
            }
            return try encoder.encode(CodexInstancesReply(ok: !fail, results: results))
        default: throw CodexSwitchError.invalid
        }
    }
}

private func terminal(_ id: String, _ state: String, sid: String? = nil,
                      launcher: Int = 51, child: Int = 72) -> CodexSwitchSession {
    let available = ["idle", "done", "paused"].contains(state)
    return CodexSwitchSession(herdrAddress: "t" + id, parentAddress: "parent", name: id, cwd: nil,
        state: state, role: "helper", instanceId: id, sessionId: sid, launcherPid: launcher,
        childPid: child, canAutoRestore: available, blockingReason: available ? nil : state)
}

private func switchTo(_ id: String, _ coordinator: CodexSwitchCoordinator) throws {
    coordinator.quickSwitch(to: id) { fatalError("unexpected quick switch failure") }
    try codexWait { !coordinator.busy }
    precondition(coordinator.currentID == id)
}

private func testMixedDeferred() throws {
    let fixture = DeferredCLI()
    let first = terminal("1", "idle", sid: "one")
    let second = terminal("2", "working")
    fixture.update { $0.sessions = [first, terminal("2", "idle")] }
    let coordinator = fixture.coordinator()
    coordinator.refreshState()
    try codexWait { !coordinator.busy }
    fixture.update { $0.sessions = [first, second] }
    coordinator.executeSwitch(to: "B", confirmedAllIdle: true)
    try codexWait { !coordinator.busy }
    precondition(coordinator.currentID == "B" && coordinator.rows["t1"] == .restored)
    precondition(coordinator.rows["t2"] == .deferred && coordinator.deferred.running)
    precondition(coordinator.switchHint.contains("监控 1"))
    precondition(fixture.calls("stop").map { $0[3] } == ["1"] && fixture.calls("resume").first?[3] == "1")
    fixture.update {
        $0.sessions = [first, terminal("2", "done", sid: "new-uuid", child: 94)]
        $0.mismatch = true
    }
    try codexWait { coordinator.rows["t2"] == .restored && !coordinator.busy }
    precondition(coordinator.deferredCount == 0 && !coordinator.deferred.running)
    precondition(fixture.calls("stop").map { $0[3] } == ["1", "2", "2"])
    let stop = fixture.calls("stop").last!
    let json = stop[stop.firstIndex(of: "--expected")! + 1]
    let expected = try JSONSerialization.jsonObject(with: Data(json.utf8)) as! [String: [String: Any]]
    precondition(expected["2"]?["sessionId"] as? String == "new-uuid")
    precondition(expected["2"]?["childPid"] as? Int == 94)
    precondition(fixture.calls("resume").map { $0[3] } == ["1", "2"])
}

func runCodexDeferredSwitchTests() throws {
    try testMixedDeferred()
    for scenario in ["closed", "replacement", "sleep", "retarget", "retry", "offline", "duplicate", "pending"] {
        let fixture = DeferredCLI()
        let working = terminal("1", "blocked")
        fixture.update {
            $0.sessions = scenario == "duplicate" ? [working, working] : [working]
            $0.offline = scenario == "offline"
            $0.pending = scenario == "pending"
        }
        let coordinator = fixture.coordinator()
        if ["offline", "duplicate", "pending"].contains(scenario) {
            var blocked = false
            coordinator.quickSwitch(to: "B") { blocked = true }
            try codexWait { !coordinator.busy }
            precondition(blocked && fixture.calls("switch").isEmpty && fixture.calls("stop").isEmpty)
            continue
        }
        coordinator.refreshState()
        try codexWait { !coordinator.busy }
        precondition(coordinator.switchHint.contains("空闲后自动切换"))
        try switchTo("B", coordinator)
        precondition(coordinator.deferredCount == 1 && fixture.calls("stop").isEmpty)
        if scenario == "closed" || scenario == "replacement" {
            fixture.update { $0.sessions = scenario == "closed" ? [] : [terminal("1", "idle", launcher: 52)] }
            try codexWait { !coordinator.deferred.running }
            precondition(coordinator.rows["t1"] == (scenario == "closed" ? nil : .failed))
            precondition(fixture.calls("stop").isEmpty)
            continue
        }
        if scenario == "retarget" {
            coordinator.executeSwitch(to: "C", confirmedAllIdle: true)
            try codexWait { !coordinator.busy }
            precondition(coordinator.deferred.targetID == "C" && coordinator.deferred.targetLabel == "账号C")
        }
        if scenario == "sleep" {
            coordinator.deferred.setSleeping(true)
            let before = fixture.calls("list").count
            RunLoop.current.run(until: Date().addingTimeInterval(0.16))
            precondition(!coordinator.deferred.running && fixture.calls("list").count == before)
            coordinator.deferred.setSleeping(false)
        }
        fixture.update {
            $0.sessions = [terminal("1", "idle", sid: "registered")]
            $0.failResume = scenario == "retry"
        }
        try codexWait { !coordinator.busy && !coordinator.deferred.running }
        if scenario == "retry" {
            precondition(coordinator.hasPaused && coordinator.rows["t1"] == .failed)
            fixture.update {
                $0.failResume = false
                $0.sessions = [terminal("1", "paused", sid: "registered", child: 0)]
            }
            coordinator.retryResumePaused()
            try codexWait { !coordinator.busy }
        }
        precondition(!coordinator.hasPaused && coordinator.rows["t1"] == .restored)
        precondition(fixture.calls("stop").count == 1)
        precondition(fixture.calls("resume").count == (scenario == "retry" ? 2 : 1))
    }
    print("PASS: Codex deferred switching")
}
