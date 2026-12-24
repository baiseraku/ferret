import Cocoa

private struct CodexTestFailure: Error, CustomStringConvertible {
    let description: String
}

private func codexExpect(_ value: Bool, _ message: String) throws {
    if !value { throw CodexTestFailure(description: message) }
}

func codexWait(_ predicate: () -> Bool) throws {
    let deadline = Date().addingTimeInterval(4)
    while !predicate() && Date() < deadline {
        RunLoop.current.run(until: Date().addingTimeInterval(0.01))
    }
    try codexExpect(predicate(), "等待 Codex 主线程回调超时")
}

private func codexTestAlert(_ percent: Double = 9.99, _ seconds: Int = 18000,
                            _ reset: Double? = 2000, key: String = "key") -> CodexLowAlert {
    CodexLowAlert(accountId: "current", accountKey: key, label: "当前", durationSeconds: seconds,
                  windowLabel: seconds == 18000 ? "5 小时" : "7 天", remainingPercent: percent.rounded(),
                  rawRemainingPercent: percent, resetsAt: nil, resetsAtEpoch: reset)
}

private func codexTestLedger(_ directory: URL) throws {
    var time = Date(timeIntervalSince1970: 1000)
    let url = directory.appendingPathComponent("ledger.json")
    let ledger = CodexAlertLedger(url: url, now: { time })
    let five = codexTestAlert()
    let seven = codexTestAlert(0, 604800, 8000)
    let alerts = ledger.pending([five, seven, five, codexTestAlert(10), codexTestAlert(-1),
                                 codexTestAlert(2, 7200), codexTestAlert(2, 18000, nil),
                                 codexTestAlert(1, 18000, 1000)])
    try codexExpect(alerts == [five, seven], "只接受有效的两个窗口")
    try codexExpect(ledger.pending([codexTestAlert(10)]).isEmpty, "10% 不触发")
    try codexExpect(ledger.pending([codexTestAlert(-1)]).isEmpty, "负数不触发")
    ledger.markPresented(alerts)
    let attributes = try FileManager.default.attributesOfItem(atPath: url.path)
    try codexExpect(attributes[.posixPermissions] as? Int == 0o600, "账本权限")
    let reopened = CodexAlertLedger(url: url, now: { time })
    try codexExpect(reopened.pending(alerts).isEmpty, "重启后不重复")
    try codexExpect(reopened.pending([codexTestAlert(3, 18000, 1995),
                                      codexTestAlert(3, 18000, 2006)]).isEmpty, "reset 漂移")
    let early = codexTestAlert(1, 18000, 1939)
    let late = codexTestAlert(1, 18000, 2061)
    try codexExpect(reopened.pending([early, late]) == [early, late], "前后漂移超过 60 秒")
    try codexExpect(CodexAlertPanel.percentText(9.999) == "< 10%" &&
                    CodexAlertPanel.percentText(10) == "10.00%", "临界额度不进位")
    let other = codexTestAlert(key: "other")
    try codexExpect(reopened.pending([other]) == [other], "不同账号独立")
    reopened.dismiss([other])
    try codexExpect(reopened.pending([other]).isEmpty, "稍后不再提醒")
    time = Date(timeIntervalSince1970: 2001)
    let next = codexTestAlert(1, 18000, 20000)
    try codexExpect(reopened.pending([five, next, seven]) == [next], "新周期独立触发")
}

/// 并行的 quota/sessions 读取共享一份调用记录。不访问真实 CLI。
final class CodexMockCLI {
    private let lock = NSLock()
    private var history: [[String]] = []
    var state = "idle"
    var hcAvailable = true
    var accountStatus = "fresh"
    var pending = false
    var pendingError = false
    var active = true
    var targetStatus = "fresh"
    var live = false
    var targetError: String?
    var noSession = false
    var switchJSON = #"{"ok":true,"activeId":"next","toId":"next","daemonRestarted":true}"#
    var failStop = false
    var failSwitch = false
    var partial = false
    var manual = false
    var missing = false

    var calls: [[String]] {
        lock.lock()
        defer { lock.unlock() }
        return history
    }

    func client() -> CodexSwitchClient {
        CodexSwitchClient(runner: { try self.run($0) })
    }

    private func run(_ args: [String]) throws -> Data {
        lock.lock()
        defer { lock.unlock() }
        history.append(args)
        let command = args.prefix(2).joined(separator: " ")
        switch command {
        case "accounts pending":
            return Data((pending ? #"{"ok":true,"hasPending":true,"toId":"next"}"# :
                #"{"ok":true,"hasPending":false}"#).utf8)
        case "accounts retry-pending":
            pending = false
            pendingError = false
            return Data(switchJSON.utf8)
        case "quota check":
            if pendingError {
                return Data(#"{"ok":false,"errorCode":"restart_pending","error":"待修复"}"#.utf8)
            }
            let liveID = live ? "__live__" : "current"
            let account = CodexQuotaAccount(id: liveID, label: "当前", accountKey: "key",
                isActive: active, status: accountStatus, errorCode: nil, plan: nil, windows: [])
            let other = CodexQuotaAccount(id: "next", label: "另一个", accountKey: "other",
                isActive: false, status: targetStatus, errorCode: targetError, plan: "plus", windows: [])
            let magpie = CodexMagpieState(openaiBaseUrl: nil, pointsToMagpie3425: true,
                                          mcpCountOn3425: 1, conflictWarning: nil)
            let alerts = [codexTestAlert(), codexTestAlert(0, 604800, 8000)].map { item in
                CodexLowAlert(accountId: liveID, accountKey: item.accountKey, label: item.label,
                    durationSeconds: item.durationSeconds, windowLabel: item.windowLabel,
                    remainingPercent: item.remainingPercent, rawRemainingPercent: item.rawRemainingPercent,
                    resetsAt: nil, resetsAtEpoch: item.resetsAtEpoch)
            }
            return try JSONEncoder().encode(CodexQuotaCheckReply(ok: true, thresholdPercent: 10,
                sampledAt: "2026-12-13T00:00:00Z", activeAccountKey: "key", magpieState: magpie,
                accounts: [account, other], lowAlerts: alerts))
        case "sessions list":
            let sessions = ["a", "b"].map { id in
                CodexSwitchSession(herdrAddress: "t" + id, parentAddress: nil, name: nil, cwd: "/tmp/test",
                    state: state, role: id == "a" ? "helper" : (manual ? "unmanaged_main" : "managed_main"), instanceId: manual ? nil : id,
                    sessionId: id == "b" ? nil : id + "-session", launcherPid: 900, childPid: 901,
                    canAutoRestore: !manual, blockingReason: nil)
            }
            return try JSONEncoder().encode(CodexSessionsReply(ok: true, hcAvailable: hcAvailable,
                allIdle: true, blockingCount: 0, managedRestorableCount: manual ? 0 : 2, sessions: sessions))
        case "sessions stop", "sessions resume":
            let stopping = command == "sessions stop"
            let failed = stopping ? failStop : partial
            let rawIDs = args.firstIndex(of: "--instances").flatMap {
                args.indices.contains($0 + 1) ? args[$0 + 1] : nil
            }
            let ids = rawIDs?.components(separatedBy: ",") ?? []
            let items = (missing ? ["a"] : ids).map { id in
                CodexInstanceResult(instanceId: id, ok: !(id == "b" && failed),
                    status: stopping ? "stopped" : "running",
                    sessionId: id == "b" || (!stopping && noSession) ? nil : id + "-session",
                    childPid: nil, error: nil)
            }
            return try JSONEncoder().encode(CodexInstancesReply(ok: !failed, results: items))
        case "accounts switch":
            return Data((failSwitch ? #"{"ok":false,"error":"PRIVATE"}"# :
                switchJSON).utf8)
        case "accounts enroll":
            return Data(#"{"ok":true,"account":{"id":"a","label":"测试","accountKey":"key"}}"#.utf8)
        case "accounts list":
            return Data(#"{"ok":true,"unmanagedActive":false,"accounts":[]}"#.utf8)
        default:
            throw CodexTestFailure(description: "意外命令")
        }
    }
}

private func codexTestMonitor(_ directory: URL) throws {
    let mock = CodexMockCLI()
    let suite = "ferret.tests." + UUID().uuidString
    guard let defaults = UserDefaults(suiteName: suite) else {
        throw CodexTestFailure(description: "测试偏好初始化失败")
    }
    defer { defaults.removePersistentDomain(forName: suite) }
    let ledger = CodexAlertLedger(url: directory.appendingPathComponent("monitor.json"),
                                  now: { Date(timeIntervalSince1970: 1000) })
    let monitor = CodexQuotaMonitor(client: mock.client(), ledger: ledger, defaults: defaults)
    var updates = 0
    var batches: [[CodexLowAlert]] = []
    monitor.onQuotaUpdate = { _ in updates += 1 }
    var canPresent = false
    monitor.onLowQuotaAlert = { _, alerts in
        guard canPresent else { return false }
        batches.append(alerts)
        return true
    }
    monitor.setSleeping(true)
    monitor.start()
    monitor.checkNow(force: true)
    try codexExpect(mock.calls.isEmpty, "休眠不检查")
    mock.accountStatus = "stale"
    monitor.setSleeping(false)
    try codexWait { updates == 1 }
    try codexExpect(batches.isEmpty, "会话快照不弹窗")
    mock.accountStatus = "fresh"
    monitor.checkNow(force: true)
    try codexWait { updates == 2 }
    try codexExpect(ledger.pending([codexTestAlert()]).count == 1, "展示失败不记账")
    canPresent = true
    mock.active = false
    monitor.checkNow()
    try codexWait { updates == 3 }
    try codexExpect(batches.isEmpty, "非活跃账号不提醒")
    mock.active = true
    mock.live = true
    monitor.checkNow()
    try codexWait { updates == 4 }
    try codexExpect(batches.count == 1 && batches[0].count == 2, "双窗口合并")
    monitor.setSleeping(true)
    monitor.checkNow()
    monitor.setSleeping(false)
    try codexWait { updates == 5 }
    monitor.notifySwitched()
    try codexWait { updates == 6 }
    try codexExpect(batches.count == 1 && mock.calls.count == 6, "唤醒及切号补查不重复")
    defaults.set(false, forKey: CodexQuotaMonitor.preference)
    monitor.checkNow(force: true)
    monitor.stop()
    try codexExpect(mock.calls.allSatisfy { $0 == ["quota", "check", "--threshold", "10"] }
                    && mock.calls.count == 6, "关闭提醒后不查询")
}

private func codexTestCoordinator() throws {
    let list = ["sessions", "list"]
    let stop = ["sessions", "stop", "--instances", "a,b"]
    let change = ["accounts", "switch", "--to", "next"]
    let resume = ["sessions", "resume", "--instances", "a,b"]
    for scenario in ["unconfirmed", "offline", "stop", "missing",
                     "switch", "success", "partial", "manual"] {
        let mock = CodexMockCLI()
        mock.hcAvailable = scenario != "offline"
        mock.failStop = scenario == "stop"
        mock.failSwitch = scenario == "switch"
        mock.partial = scenario == "partial"
        mock.manual = scenario == "manual"
        mock.missing = scenario == "missing"
        let coordinator = CodexSwitchCoordinator(client: mock.client())
        var steps: [CodexRestoreRowState] = []
        var switched = 0
        var main = true
        coordinator.onChange = { [weak coordinator] in
            main = main && Thread.isMainThread
            if let state = coordinator?.rows["ta"] { steps.append(state) }
        }
        coordinator.onSwitched = { switched += 1 }
        coordinator.executeSwitch(to: "next", confirmedAllIdle: scenario != "unconfirmed")
        try codexWait { !coordinator.busy }
        try codexExpect(main && !coordinator.message.isEmpty && !coordinator.message.contains("PRIVATE"),
                        "主线程回调与错误脱敏")
        let normalized = mock.calls.map { call -> [String] in
            call.prefix(4) == stop[...] ? stop : call
        }
        if let stopCall = mock.calls.first(where: { $0.prefix(2) == ["sessions", "stop"] }) {
            try codexExpect(stopCall.contains("--expected"), "停止请求携带预期校验")
        }
        switch scenario {
        case "unconfirmed":
            try codexExpect(mock.calls.isEmpty, "未确认禁止执行")
        case "stop", "missing":
            try codexExpect(normalized == [list, stop] && coordinator.rows["tb"] == .failed, "停止失败中止")
        case "switch":
            try codexExpect(normalized == [list, stop, change] && switched == 0, "切号失败不恢复")
        case "success", "partial":
            try codexExpect(normalized == [list, stop, change, resume] && switched == 1,
                            "单向切号、冻结恢复集合")
            try codexExpect(steps.suffix(5) == [.stopping, .stopped, .switching, .resuming, .restored],
                            "受管行状态")
            try codexExpect(coordinator.rows["tb"] == (mock.partial ? .failed : .restored), "恢复逐项判定")
        case "manual":
            try codexExpect(normalized == [list, change] && coordinator.rows["ta"] == .helper && coordinator.message.contains("1 个终端需人工处理"), "跳过 Helper")
        default:
            try codexExpect(normalized == [list], "无法核实不得切号")
        }
    }
}

private func codexTestPanel() throws {
    let mock = CodexMockCLI()
    let coordinator = CodexSwitchCoordinator(client: mock.client())
    let panel = CodexAlertPanel(coordinator: coordinator)
    panel.show(relativeTo: nil, expanded: false, alerts: [codexTestAlert()])
    try codexExpect(!panel.isExpanded && mock.calls.isEmpty, "紧凑提醒")
    try codexExpect(!panel.show(relativeTo: nil, expanded: true, alerts: []), "无锚点不展示")
    coordinator.refreshState()
    try codexWait { !coordinator.busy }
    try codexExpect(!panel.isExpanded && coordinator.quota?.accounts.count == 2 &&
                    coordinator.sessions?.managedIDs == ["a", "b"], "展开时刷新清单")
    mock.state = "working"
    coordinator.executeSwitch(to: "next", confirmedAllIdle: true)
    try codexWait { !coordinator.busy }
    try codexExpect(mock.calls.last?[1] == "switch" && coordinator.deferredCount == 2,
                    "点击时重新核实")
    coordinator.enrollCurrent(label: " 测试 ")
    try codexWait { !coordinator.busy }
    try codexExpect(mock.calls.contains(["accounts", "enroll", "--label", "测试"]), "登记账号")
    _ = NSApplication.shared
    let area = NSScreen.main!.visibleFrame
    let host = NSWindow(contentRect: NSRect(x: area.minX + 20, y: area.minY + 20, width: 50, height: 30),
                        styleMask: .borderless, backing: .buffered, defer: false)
    let button = host.contentView!
    try codexExpect(panel.show(relativeTo: button, expanded: false, alerts: []), "侧栏弹出")
    guard let window = host.childWindows?.first(where: { $0 is NSPanel && $0.isVisible && $0.level == host.level })
    else { throw CodexTestFailure(description: "找不到面板") }
    let root = window.contentView
    panel.close()
    try codexExpect(!panel.isVisible, "缩回立即失活")
    try codexExpect(panel.toggle(relativeTo: button), "缩回中重开")
    try codexWait { !coordinator.busy }
    RunLoop.current.run(until: Date().addingTimeInterval(0.35))
    try codexExpect(panel.isVisible, "旧回调不能隐藏新窗口")
    if !NSWorkspace.shared.accessibilityDisplayShouldReduceMotion {
        try codexExpect(window.contentView === root && window.frame.minX == host.frame.maxX + 8, "侧栏复用及定位")
    }
    panel.close(animated: false)
}

private func codexTestRecovery() throws {
    let mock = CodexMockCLI()
    mock.pendingError = true
    let client = mock.client()
    var decoded = false
    client.checkQuota {
        if case .failure(.cli("restart_pending", "待修复")) = $0 { decoded = true }
    }
    try codexWait { decoded }
    let coordinator = CodexSwitchCoordinator(client: client)
    mock.state = "paused"
    coordinator.refreshState()
    try codexWait { !coordinator.busy }
    try codexExpect(coordinator.pendingRecovery && coordinator.hasPaused, "保留修复入口和已停对话")
    coordinator.retryPendingRecovery()
    try codexWait { !coordinator.busy }
    try codexExpect(!coordinator.pendingRecovery && coordinator.hasPaused &&
                    mock.calls.contains(["accounts", "retry-pending"]), "重启成功后仍可恢复")
    coordinator.retryResumePaused()
    try codexWait { !coordinator.busy }
    try codexExpect(!coordinator.hasPaused && coordinator.rows["ta"] == .restored, "恢复已停对话")
    mock.pending = true
    coordinator.refreshState()
    try codexWait { !coordinator.busy }
    try codexExpect(coordinator.pendingRecovery, "主动发现待修复事务")

    let batch = CodexMockCLI()
    batch.partial = true
    let retry = CodexSwitchCoordinator(client: batch.client())
    retry.executeSwitch(to: "next", confirmedAllIdle: true)
    try codexWait { !retry.busy }
    batch.state = "paused"
    batch.partial = false
    retry.retryResumePaused()
    try codexWait { !retry.busy }
    try codexExpect(batch.calls.last == ["sessions", "resume", "--instances", "b"], "仅重试失败实例")
}

private func codexTestStrictSwitch() throws {
    for json in [#"{"ok":true}"#, #"{"ok":true,"toId":"next"}"#,
                 #"{"ok":true,"activeId":"","toId":"next"}"#,
                 #"{"ok":true,"activeId":"next","toId":"wrong"}"#,
                 #"{"ok":true,"activeId":"next","daemonStatus":"failed"}"#] {
        let mock = CodexMockCLI()
        mock.switchJSON = json
        let coordinator = CodexSwitchCoordinator(client: mock.client())
        coordinator.executeSwitch(to: "next", confirmedAllIdle: true)
        try codexWait { !coordinator.busy }
        try codexExpect(mock.calls.last?[1] == "switch" && coordinator.hasPaused, "未确认成功不得恢复")
    }
    let mock = CodexMockCLI()
    let unconfirmed = CodexMockCLI()
    unconfirmed.switchJSON = #"{"ok":true,"activeId":"next","daemonRestarted":false}"#
    let warning = CodexSwitchCoordinator(client: unconfirmed.client())
    warning.executeSwitch(to: "next", confirmedAllIdle: true)
    try codexWait { !warning.busy }
    try codexExpect(warning.message.contains("重启未确认"), "服务重启未确认必须提示")
    mock.noSession = true
    let coordinator = CodexSwitchCoordinator(client: mock.client())
    coordinator.executeSwitch(to: "next", confirmedAllIdle: true)
    try codexWait { !coordinator.busy }
    try codexExpect(coordinator.rows["ta"] == .failed, "缺少会话 ID 不算恢复")
    for code in ["auth_expired", "auth_failed", "invalid_auth", "status"] {
        mock.targetError = code == "status" ? nil : code
        mock.targetStatus = code == "status" ? "auth_expired" : "fresh"
        coordinator.refreshState()
        try codexWait { !coordinator.busy }
        let before = mock.calls.count
        coordinator.executeSwitch(to: "next", confirmedAllIdle: true)
        try codexExpect(coordinator.message.contains("重新登录") && mock.calls.count == before, "拦截过期目标")
    }
}

func runCodexSwitchTests() throws {
    try codexTestRecovery()
    try codexTestStrictSwitch()
    let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
    defer { try? FileManager.default.removeItem(at: directory) }
    try codexTestLedger(directory)
    try codexTestMonitor(directory)
    try codexTestCoordinator()
    try codexTestPanel()
}

#if FERRET_CODEX_STANDALONE
@main
private struct CodexStandaloneTests {
    static func main() throws {
        try runCodexSwitchTests()
        print("PASS CodexSwitchTests")
    }
}
#endif
