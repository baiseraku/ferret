import Cocoa

private let quotaFullJSON = #"""
{"schemaVersion":1,"generatedAt":"2026-01-01T00:00:00Z","cards":[{"id":"deepseek","status":"fresh","source":"deepseekOfficial","credentialSource":"dsh","sampledAt":"2026-01-01T00:00:00Z","checkedAt":"2026-01-01T00:00:00Z","errorCode":null,"data":{"available":true,"balances":[{"currency":"CNY","total":"12.30","toppedUp":"10.00","granted":"2.30"},{"currency":"USD","total":"1.50","toppedUp":"1.00","granted":"0.50"}]}},{"id":"codex","status":"stale","source":"codexSession","sampledAt":"2025-12-31T23:58:00Z","checkedAt":"2026-01-01T00:00:00Z","errorCode":"auth_failed","data":{"plan":null,"sessionAccountVerified":false,"windows":[{"id":"primary","label":"5 小时","durationSeconds":18000,"remainingPercent":62,"resetsAt":"2026-01-01T01:00:00Z"}]}},{"id":"agy","status":"unavailable","source":null,"sampledAt":null,"checkedAt":"2026-01-01T00:00:00Z","errorCode":"missing_cli","data":null}]}
"""#

private func decodeQuota(_ json: String) throws -> QuotaSnapshot {
    try JSONDecoder().decode(QuotaSnapshot.self, from: Data(json.utf8))
}

private func quotaOneCard(_ id: String, total: String = "1.00") -> String {
    """
    {"schemaVersion":1,"generatedAt":"2026-01-01T00:00:00Z","cards":[{"id":"\(id)","status":"fresh","source":"deepseekOfficial","sampledAt":"2026-01-01T00:00:00Z","checkedAt":"2026-01-01T00:00:00Z","errorCode":null,"data":{"available":true,"balances":[{"currency":"CNY","total":"\(total)","toppedUp":"\(total)","granted":"0.00"}]}}]}
    """
}

private func quotaTempCache(_ json: String?) -> URL {
    let folder = FileManager.default.temporaryDirectory
        .appendingPathComponent("ferret-quota-\(UUID().uuidString)", isDirectory: true)
    try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
    let url = folder.appendingPathComponent("quota-cache.json")
    if let json { try? Data(json.utf8).write(to: url) }
    return url
}

private func quotaWait(_ semaphore: DispatchSemaphore, _ seconds: TimeInterval = 2) -> Bool {
    semaphore.wait(timeout: .now() + seconds) == .success
}

private final class QuotaFakeHandle: QuotaProcessHandle {
    var onStdout: ((Data) -> Void)?
    var onStderr: ((Data) -> Void)?
    var onExit: ((Int32) -> Void)?
    let started = DispatchSemaphore(value: 0)

    func start() throws { started.signal() }
    func terminate() { onExit?(-9) }
}

private final class QuotaFakeLauncher {
    private let lock = NSLock()
    private var handles: [QuotaFakeHandle] = []
    private var calls: [[String]] = []
    let spawned = DispatchSemaphore(value: 0)

    func factory(_ executable: URL, _ arguments: [String]) throws -> QuotaProcessHandle {
        let handle = QuotaFakeHandle()
        lock.lock()
        handles.append(handle)
        calls.append(arguments)
        lock.unlock()
        spawned.signal()
        return handle
    }

    func handle(_ index: Int) -> QuotaFakeHandle? {
        lock.lock(); defer { lock.unlock() }
        return handles.indices.contains(index) ? handles[index] : nil
    }

    func arguments(_ index: Int) -> [String] {
        lock.lock(); defer { lock.unlock() }
        return calls.indices.contains(index) ? calls[index] : []
    }

    var count: Int {
        lock.lock(); defer { lock.unlock() }
        return handles.count
    }
}

func runQuotaTests() {
    var checks = 0
    func expect(_ condition: @autoclosure () -> Bool, _ message: String) {
        checks += 1
        guard condition() else { fatalError("FAIL quota: " + message) }
    }
    let fixedNow = Date(timeIntervalSince1970: 1_700_000_000)

    // JSON v1：完整、可选字段、未知版本与未知错误码。
    do {
        let fixtureURL = URL(fileURLWithPath: ROOT + "/app/tests/fixtures/quota-v1.json")
        if let data = try? Data(contentsOf: fixtureURL),
           let fixture = try? JSONDecoder().decode(QuotaSnapshot.self, from: data) {
            expect(fixture.isSupported && fixture.cards.count == 3, "shared Python fixture")
        }
        let snapshot = try decodeQuota(quotaFullJSON)
        expect(snapshot.schemaVersion == 1 && snapshot.isSupported, "v1 schema")
        expect(snapshot.generatedAt != nil && snapshot.cards.count == 3, "three cards")
        expect(snapshot.card(.deepseek)?.deepSeek?.balances.count == 2, "multi-currency DeepSeek card")
        expect(snapshot.card(.deepseek)?.credentialSource == .dsh, "credential source")
        expect(snapshot.card(.codex)?.source == .codexSession, "codex session source")
        expect(snapshot.card(.codex)?.codex?.sessionAccountVerified == false, "session account flag")
        expect(snapshot.card(.codex)?.codex?.windows.first?.remainingPercent == 62, "window percent")
        expect(snapshot.card(.agy)?.antigravity == nil, "null data decodes")
        expect(snapshot.card(.agy)?.errorCode == "missing_cli", "error code")
        let missing = try decodeQuota(#"{"schemaVersion":1,"cards":[{"id":"codex"}]}"#)
        expect(missing.cards.count == 1 && missing.card(.codex)?.status == .unknown, "missing optional status")
        expect(missing.card(.codex)?.codex == nil, "missing data is nil")
        let future = try decodeQuota(#"{"schemaVersion":9,"cards":[]}"#)
        expect(future.schemaVersion == 9 && !future.isSupported, "unknown schema version")
        let unknown = try decodeQuota(#"""
        {"schemaVersion":1,"cards":[{"id":"deepseek","status":"error","errorCode":"future_code","data":null}]}
        """#)
        expect(unknown.card(.deepseek)?.errorCode == "future_code", "unknown error code preserved")
        let invalidCard = try decodeQuota(#"{"schemaVersion":1,"cards":[{"id":"future","status":"fresh"},{"id":"agy"}]}"#)
        expect(invalidCard.cards.count == 1, "unknown card id skipped")
    } catch {
        fatalError("FAIL quota decode: \(error)")
    }

    // 百分比、时长、倒计时和金额格式化。
    expect(QuotaFormatting.percent(nil) == "—", "nil percent")
    expect(QuotaFormatting.percent(0) == "0%" && QuotaFormatting.percent(100) == "100%", "percent bounds")
    expect(QuotaFormatting.percent(62.5) == "62.5%", "decimal percent")
    expect(QuotaFormatting.percent(120) == "100%" && QuotaFormatting.percent(-1) == "0%", "percent clamp")
    expect(QuotaFormatting.duration(18_000) == "5 小时", "five-hour duration")
    expect(QuotaFormatting.duration(604_800) == "周", "week duration")
    expect(QuotaFormatting.duration(5_400) == "90 分钟", "minute duration")
    expect(QuotaFormatting.duration(nil) == "—", "nil duration")
    expect(QuotaFormatting.resetText(fixedNow.addingTimeInterval(8_100), now: fixedNow)
           == "2 小时 15 分钟后重置", "near reset")
    expect(QuotaFormatting.resetText(fixedNow.addingTimeInterval(-1), now: fixedNow) == "等待刷新", "past reset")
    expect(QuotaFormatting.resetText(fixedNow.addingTimeInterval(5 * 3_600), now: fixedNow)
           == "5 小时后重置", "whole-hour reset")
    let farReset = QuotaFormatting.resetText(fixedNow.addingTimeInterval(25 * 3_600), now: fixedNow) ?? ""
    expect(farReset.hasSuffix(" 重置") && !farReset.contains("小时后重置"), "cross-day reset uses date")
    expect(QuotaFormatting.amount(currency: "CNY", raw: "12.30") == "CNY 12.30", "decimal amount")
    expect(QuotaFormatting.amount(currency: "USD", raw: "bad") == "—", "invalid amount")
    expect(QuotaFormatting.errorText("missing_credentials", card: .deepseek) == "未配置官方 Key", "DeepSeek auth text")
    expect(QuotaFormatting.errorText("missing_credentials", card: .codex) == "需要 ChatGPT 登录", "Codex auth text")
    expect(QuotaFormatting.errorText("missing_cli", card: .agy) == "未找到 agy", "AGY missing text")
    expect(QuotaFormatting.errorText("future", card: .codex) == "读取额度失败", "unknown error text")

    // 缓存立即展示、缺失和未知版本降级。
    let queue = DispatchQueue(label: "local.ferret.quota.tests")
    do {
        let url = quotaTempCache(quotaFullJSON)
        let client = QuotaClient(cacheURL: url, cliURL: URL(fileURLWithPath: "/tmp/fake-quota.py"),
                                 callbackQueue: queue, processFactory: QuotaFakeLauncher().factory)
        let semaphore = DispatchSemaphore(value: 0)
        var cached: QuotaSnapshot?
        client.onCache = { cached = $0; semaphore.signal() }
        client.loadCache()
        expect(quotaWait(semaphore), "cache callback")
        expect(cached?.cards.count == 3, "cache snapshot")
        let missingURL = quotaTempCache(nil)
        let missingClient = QuotaClient(cacheURL: missingURL, cliURL: URL(fileURLWithPath: "/tmp/fake-quota.py"),
                                        callbackQueue: queue, processFactory: QuotaFakeLauncher().factory)
        let missingSemaphore = DispatchSemaphore(value: 0)
        var missing: QuotaSnapshot?
        missingClient.onCache = { missing = $0; missingSemaphore.signal() }
        missingClient.loadCache()
        expect(quotaWait(missingSemaphore) && missing == nil, "missing cache")
        let futureURL = quotaTempCache(#"{"schemaVersion":9,"cards":[]}"#)
        let futureClient = QuotaClient(cacheURL: futureURL, cliURL: URL(fileURLWithPath: "/tmp/fake-quota.py"),
                                       callbackQueue: queue, processFactory: QuotaFakeLauncher().factory)
        let futureSemaphore = DispatchSemaphore(value: 0)
        var futureCache: QuotaSnapshot?
        futureClient.onCache = { futureCache = $0; futureSemaphore.signal() }
        futureClient.loadCache()
        expect(quotaWait(futureSemaphore) && futureCache == nil, "unsupported cache ignored")
    }

    // 分块 NDJSON、末尾半行和慢速进程。
    do {
        let launcher = QuotaFakeLauncher()
        let client = QuotaClient(cacheURL: quotaTempCache(nil), cliURL: URL(fileURLWithPath: "/tmp/fake-quota.py"),
                                 timeout: 2, now: { fixedNow }, callbackQueue: queue,
                                 processFactory: launcher.factory)
        let snapshotSemaphore = DispatchSemaphore(value: 0)
        let failureSemaphore = DispatchSemaphore(value: 0)
        var received: QuotaSnapshot?
        client.onSnapshot = { received = $0; snapshotSemaphore.signal() }
        client.onFailure = { _ in failureSemaphore.signal() }
        client.refresh()
        expect(quotaWait(launcher.spawned), "stream process spawn")
        guard let handle = launcher.handle(0) else { fatalError("FAIL quota: handle") }
        expect(quotaWait(handle.started), "stream process start")
        expect(client.lastRequestAt == fixedNow, "injected clock")
        let data = Data((quotaFullJSON + "\n").utf8)
        handle.onStdout?(Data(data.prefix(37)))
        handle.onStdout?(Data(data.dropFirst(37)))
        expect(quotaWait(snapshotSemaphore), "split NDJSON line")
        expect(received?.cards.count == 3, "stream snapshot")
        handle.onStdout?(Data(#"{"schemaVersion":1,"cards":"#.utf8))
        handle.onExit?(0)
        expect(!quotaWait(failureSemaphore, 0.3), "half line at EOF ignored")
    }

    // 真实 Process 路径：Python 写一行 NDJSON 后退出，读至 EOF 再结算。
    do {
        let folder = FileManager.default.temporaryDirectory
            .appendingPathComponent("ferret-quota-script-\(UUID().uuidString)", isDirectory: true)
        try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let scriptURL = folder.appendingPathComponent("fake_cli.py")
        let line = quotaOneCard("deepseek", total: "3.14") + "\n"
        let script = "import sys\nsys.stdout.write(" + String(reflecting: line) + ")\nsys.stdout.flush()\n"
        try? script.write(to: scriptURL, atomically: true, encoding: .utf8)
        let client = QuotaClient(cacheURL: folder.appendingPathComponent("cache.json"), cliURL: scriptURL,
                                 timeout: 5, callbackQueue: queue)
        let snapshotSemaphore = DispatchSemaphore(value: 0)
        let failureSemaphore = DispatchSemaphore(value: 0)
        var received: QuotaSnapshot?
        client.onSnapshot = { received = $0; snapshotSemaphore.signal() }
        client.onFailure = { _ in failureSemaphore.signal() }
        client.refresh()
        expect(quotaWait(snapshotSemaphore, 5), "real Python process snapshot")
        expect(received?.card(.deepseek)?.deepSeek?.balances.first?.total == "3.14", "real process data")
        expect(!quotaWait(failureSemaphore, 0.3), "real process exits cleanly")
    }

    // 普通请求在途时排队一次 force；旧版本回调丢弃；force 在途合并。
    do {
        let launcher = QuotaFakeLauncher()
        let client = QuotaClient(cacheURL: quotaTempCache(nil), cliURL: URL(fileURLWithPath: "/tmp/fake-quota.py"),
                                 timeout: 2, callbackQueue: queue, processFactory: launcher.factory)
        let snapshotSemaphore = DispatchSemaphore(value: 0)
        var snapshotCount = 0
        var lastTotal = ""
        client.onSnapshot = { snapshot in
            snapshotCount += 1
            lastTotal = snapshot.card(.deepseek)?.deepSeek?.balances.first?.total ?? ""
            snapshotSemaphore.signal()
        }
        client.refresh()
        expect(quotaWait(launcher.spawned), "first spawn")
        guard let first = launcher.handle(0) else { fatalError("FAIL quota: first") }
        expect(quotaWait(first.started), "first start")
        client.refresh()
        client.refresh(force: true)
        Thread.sleep(forTimeInterval: 0.15)
        first.onStdout?(Data((quotaOneCard("deepseek", total: "9.99") + "\n").utf8))
        expect(!quotaWait(snapshotSemaphore, 0.15), "stale callback dropped")
        first.onExit?(0)
        expect(quotaWait(launcher.spawned), "queued force spawn")
        guard let second = launcher.handle(1) else { fatalError("FAIL quota: second") }
        expect(quotaWait(second.started), "force start")
        expect(launcher.arguments(1).contains("--force"), "force argument")
        second.onStdout?(Data((quotaOneCard("deepseek", total: "2.00") + "\n").utf8))
        expect(quotaWait(snapshotSemaphore), "force snapshot")
        expect(lastTotal == "2.00" && snapshotCount == 1, "force result applied once")
        client.refresh(force: true)
        client.refresh(force: true)
        Thread.sleep(forTimeInterval: 0.15)
        expect(launcher.count == 2, "force clicks coalesced")
        second.onExit?(0)
    }

    // 失败降级保留最后一份有效快照。
    do {
        let launcher = QuotaFakeLauncher()
        let client = QuotaClient(cacheURL: quotaTempCache(nil), cliURL: URL(fileURLWithPath: "/tmp/fake-quota.py"),
                                 timeout: 2, callbackQueue: queue, processFactory: launcher.factory)
        let snapshotSemaphore = DispatchSemaphore(value: 0)
        let failureSemaphore = DispatchSemaphore(value: 0)
        client.onSnapshot = { _ in snapshotSemaphore.signal() }
        client.onFailure = { _ in failureSemaphore.signal() }
        client.refresh()
        expect(quotaWait(launcher.spawned), "fallback first spawn")
        guard let first = launcher.handle(0) else { fatalError("FAIL quota: fallback first") }
        expect(quotaWait(first.started), "fallback first start")
        first.onStdout?(Data((quotaOneCard("deepseek") + "\n").utf8))
        expect(quotaWait(snapshotSemaphore), "fallback first snapshot")
        first.onExit?(0)
        client.refresh(force: true)
        expect(quotaWait(launcher.spawned), "fallback second spawn")
        guard let second = launcher.handle(1) else { fatalError("FAIL quota: fallback second") }
        expect(quotaWait(second.started), "fallback second start")
        second.onExit?(1)
        expect(quotaWait(failureSemaphore), "fallback failure")
        expect(client.currentSnapshot?.cards.count == 1, "last snapshot retained on failure")
    }

    // 固定 now 的倒计时启停、卡片状态与 Codex 会话标注。
    _ = NSApplication.shared
    let controller = QuotaPopoverViewController(now: { fixedNow })
    _ = controller.view
    if let snapshot = try? decodeQuota(quotaFullJSON) {
        controller.apply(snapshot)
        controller.isVisible = true
        controller.startCountdown()
        expect(controller.isCountdownRunning, "countdown starts while visible")
        controller.isVisible = false
        controller.stopCountdown()
        expect(!controller.isCountdownRunning, "countdown stops when closed")
        let card = CodexQuotaCardView()
        card.update(snapshot.card(.codex), now: fixedNow)
        expect(card.displayedStatusText == "会话快照", "codex session badge")
    } else {
        expect(false, "fixture decode for card")
    }

    print("PASS: \(checks) quota checks")
}
