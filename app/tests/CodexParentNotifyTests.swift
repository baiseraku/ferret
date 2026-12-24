import Cocoa

private final class ParentDeliveryFixture {
    private let lock = NSLock()
    private var history: [[String]] = []
    private var lowCount = 0

    var calls: [[String]] {
        lock.lock()
        defer { lock.unlock() }
        return history
    }

    func run(_ args: [String]) throws -> Data {
        lock.lock()
        defer { lock.unlock() }
        precondition(args.starts(with: ["sessions", "notify-parents", "--kind"]))
        history.append(args)
        let kind = args[3]
        var results: [CodexParentNotifyResult] = []
        if kind == "low_quota" {
            lowCount += 1
            let excluded = args.firstIndex(of: "--exclude").map { args[$0 + 1].components(separatedBy: ",") } ?? []
            for parent in ["p1", "p2", "p3"] where !excluded.contains(parent) {
                var status = "sent"
                if lowCount == 1 && parent == "p2" { status = "parent_blocked" }
                if lowCount == 1 && parent == "p3" { status = "send_failed" }
                results.append(CodexParentNotifyResult(parentAddress: parent, ok: status == "sent",
                                                       status: status, helpers: ["h1"]))
            }
        }
        return try JSONEncoder().encode(CodexParentNotifyReply(ok: true, hcAvailable: true,
                                                              kind: kind, results: results))
    }
}

private func notificationHelper(_ parent: String) -> CodexSwitchSession {
    CodexSwitchSession(herdrAddress: "h" + parent, parentAddress: parent, name: "helper",
                       cwd: nil, state: "idle", role: "helper", instanceId: "a", sessionId: "s",
                       launcherPid: 10, childPid: 11, canAutoRestore: true, blockingReason: nil)
}

func runCodexParentNotifyTests() throws {
    let suite = "ferret.tests.notify." + UUID().uuidString
    let defaults = UserDefaults(suiteName: suite)!
    defer { defaults.removePersistentDomain(forName: suite) }
    let fixture = ParentDeliveryFixture()
    let client = CodexSwitchClient(runner: fixture.run)
    var instant = Date(timeIntervalSince1970: 1000)
    let notifier = CodexParentNotifier(client: client, defaults: defaults, now: { instant })
    let mock = CodexMockCLI()
    let coordinator = CodexSwitchCoordinator(client: mock.client())
    coordinator.parentNotifier = notifier
    coordinator.refreshState()
    try codexWait { !coordinator.busy }
    let quota = coordinator.quota!
    let completion = CodexSwitchCompletion(targetLabel: "新账号",
        restoredHelpers: [notificationHelper("p4"), notificationHelper("p1")],
        failedHelpers: [notificationHelper("p5")])
    let empty = CodexSwitchCompletion(targetLabel: "其他", restoredHelpers: [], failedHelpers: [])
    notifier.handleSwitchCompleted(empty)
    precondition(fixture.calls.isEmpty && notifier.isEnabled)
    func poll() throws {
        notifier.handleLowQuota(reply: quota, alerts: quota.lowAlerts)
        try codexWait { !notifier.inFlight }
    }
    try poll()
    precondition(notifier.notifiedSummary == "已通知主 Agent：p1")
    try poll()
    precondition(fixture.calls[1].contains("p1") && fixture.calls[1].contains("--exclude"))
    precondition(notifier.notifiedParents == ["p1", "p2", "p3"])
    try poll()
    precondition(fixture.calls[2].contains("p1,p2,p3"))
    instant = .distantFuture
    precondition(notifier.notifiedSummary.isEmpty)
    instant = Date(timeIntervalSince1970: 1000)
    notifier.handleSwitchCompleted(completion)
    try codexWait { !notifier.inFlight }
    precondition(fixture.calls.count == 3 && notifier.notifiedSummary.isEmpty && notifier.notifiedParents.isEmpty)
    notifier.handleLowQuota(reply: quota, alerts: quota.lowAlerts)
    notifier.handleSwitchCompleted(empty)
    try codexWait { !notifier.inFlight }
    precondition(fixture.calls.count == 4 && !fixture.calls[3].contains("--exclude") && notifier.notifiedParents.isEmpty)

    let bar = StatusBarController(quotaClient: QuotaClient(), coordinator: coordinator)
    let menu = NSMenu()
    bar.menuWillOpen(menu)
    let toggle = bar.switchMenu.items.last!
    precondition(toggle.title == "低额通知主 Agent 暂停 Helper" && toggle.state == .on)
    bar.switchMenu.performActionForItem(at: bar.switchMenu.numberOfItems - 1)
    precondition(toggle.state == .off && !notifier.isEnabled)
    precondition(!CodexParentNotifier(client: client, defaults: defaults).isEnabled)
    bar.menuDidClose(menu)
    try poll()
    notifier.handleSwitchCompleted(completion)
    precondition(fixture.calls.count == 4)

    var cycles: [CodexSwitchCompletion] = []
    coordinator.onSwitchCycleFinished = { cycles.append($0) }
    coordinator.executeSwitch(to: "next", confirmedAllIdle: true)
    try codexWait { !coordinator.busy }
    precondition(cycles.count == 1 && cycles[0].targetLabel == "另一个")
    precondition(cycles[0].restoredHelpers.map(\.herdrAddress) == ["ta"] && cycles[0].failedHelpers.isEmpty)
    precondition(coordinator.rows["ta"] == .restored)

    let recoveryMock = CodexMockCLI()
    let recovery = CodexSwitchCoordinator(client: recoveryMock.client())
    recovery.onSwitchCycleFinished = { cycles.append($0) }
    recoveryMock.pending = true
    recovery.refreshState()
    try codexWait { !recovery.busy }
    recovery.retryPendingRecovery()
    try codexWait { !recovery.busy }
    precondition(cycles.count == 2 && cycles.last?.targetLabel == "另一个")
    recoveryMock.failSwitch = true
    recovery.executeSwitch(to: "next", confirmedAllIdle: true)
    try codexWait { !recovery.busy }
    precondition(recovery.hasPaused)
    recoveryMock.state = "paused"
    recovery.retryResumePaused()
    try codexWait { !recovery.busy }
    precondition(!recovery.hasPaused && cycles.count == 2)

    let pausedMock = CodexMockCLI()
    pausedMock.pending = true
    pausedMock.state = "paused"
    let paused = CodexSwitchCoordinator(client: pausedMock.client())
    paused.onSwitchCycleFinished = { cycles.append($0) }
    paused.refreshState()
    try codexWait { !paused.busy }
    paused.retryPendingRecovery()
    try codexWait { !paused.busy }
    precondition(cycles.count == 2)
    paused.retryResumePaused()
    try codexWait { !paused.busy }
    precondition(cycles.count == 3 && cycles.last?.restoredHelpers.first?.herdrAddress == "ta")

    let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    defer { try? FileManager.default.removeItem(at: directory) }
    let ledger = CodexAlertLedger(url: directory.appendingPathComponent("ledger.json"),
                                  now: { Date(timeIntervalSince1970: 1000) })
    let monitor = CodexQuotaMonitor(client: mock.client(), ledger: ledger, defaults: defaults)
    var presented = 0
    var fresh = 0
    monitor.onFreshLowAlerts = { _, alerts in
        precondition(alerts.count == 2)
        fresh += 1
    }
    monitor.onLowQuotaAlert = { _, _ in presented += 1; return true }
    monitor.start()
    defer { monitor.stop() }
    try codexWait { fresh == 1 }
    monitor.checkNow()
    try codexWait { fresh == 2 }
    precondition(presented == 1)
    print("PASS: Codex parent notifications")
}
