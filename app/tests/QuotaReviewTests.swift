import Cocoa

private func quotaReviewDecode(_ json: String, fromCache: Bool = false) throws -> QuotaSnapshot {
    let decoder = JSONDecoder()
    if fromCache { decoder.userInfo[.quotaFromCache] = true }
    return try decoder.decode(QuotaSnapshot.self, from: Data(json.utf8))
}

private func quotaReviewWait(_ semaphore: DispatchSemaphore, _ seconds: TimeInterval = 2) -> Bool {
    semaphore.wait(timeout: .now() + seconds) == .success
}

func runQuotaReviewTests() {
    var checks = 0
    func expect(_ condition: @autoclosure () -> Bool, _ message: String) {
        checks += 1
        guard condition() else { fatalError("FAIL quota review: " + message) }
    }
    let fixedNow = Date(timeIntervalSince1970: 1_700_000_000)
    let queue = DispatchQueue(label: "local.ferret.quota.review")

    // 磁盘缓存：未知错误码/套餐/窗口标签不进模型，缺失 DeepSeek available 时整卡丢弃。
    let cacheJSON = #"""
    {"schemaVersion":1,"generatedAt":"2026-01-01T00:00:00Z","cards":[
      {"id":"codex","status":"fresh","source":"codexUsage","sampledAt":"2026-01-01T00:00:00Z","checkedAt":"2026-01-01T00:00:00Z","errorCode":"sk-secret-error","data":{"plan":"sk-secret-plan","sessionAccountVerified":true,"windows":[{"id":"primary","label":"sk-secret-label","durationSeconds":18000,"remainingPercent":62,"resetsAt":null}]}},
      {"id":"agy","status":"fresh","source":"agyUsage","sampledAt":"2026-01-01T00:00:00Z","checkedAt":"2026-01-01T00:00:00Z","errorCode":null,"data":{"groups":[{"id":"g","label":"sk-secret-group","buckets":[]}]}},
      {"id":"deepseek","status":"fresh","source":"deepseekOfficial","sampledAt":"2026-01-01T00:00:00Z","checkedAt":"2026-01-01T00:00:00Z","errorCode":null,"data":{"balances":[]}}
    ]}
    """#
    do {
        let snapshot = try quotaReviewDecode(cacheJSON, fromCache: true)
        expect(snapshot.cards.count == 2 && snapshot.card("deepseek") == nil, "missing required DeepSeek field drops card")
        let codex = snapshot.card("codex")
        expect(codex?.errorCode == nil && codex?.codex?.plan == nil, "cache drops unknown error/plan")
        expect(codex?.codex?.windows.first?.label == "5 小时", "cache rebuilds window label")
        expect(snapshot.card("agy")?.antigravity?.groups.first?.label == "", "cache drops unknown group text")
        expect(codex?.codex?.windows.first?.label?.contains("sk-secret") == false, "cache never echoes raw label")
    } catch {
        fatalError("FAIL quota review cache decode: \(error)")
    }
    do {
        let cacheURL = FileManager.default.temporaryDirectory
            .appendingPathComponent("ferret-quota-review-cache-\(UUID().uuidString).json")
        try Data(cacheJSON.utf8).write(to: cacheURL)
        let client = QuotaClient(cacheURL: cacheURL, cliURL: URL(fileURLWithPath: "/tmp/fake-quota.py"),
                                 callbackQueue: queue)
        let semaphore = DispatchSemaphore(value: 0)
        var cached: QuotaSnapshot?
        client.onCache = { cached = $0; semaphore.signal() }
        client.loadCache()
        expect(quotaReviewWait(semaphore) && cached?.card("codex")?.errorCode == nil
               && cached?.card("agy")?.antigravity?.groups.first?.label == "", "cache client applies sanitizer")
    } catch {
        fatalError("FAIL quota review cache client: \(error)")
    }
    do {
        _ = try quotaReviewDecode(#"{"schemaVersion":true,"cards":[]}"#)
        expect(false, "boolean schema version must fail")
    } catch {
        expect(true, "boolean schema version rejected")
    }

    // 金额必须是整串十进制数字，数字前缀+后缀污染不能通过。
    do {
        let decoder = JSONDecoder()
        decoder.userInfo[.quotaFromCache] = true
        let payloads = [
            #"{"currency":"CNY","total":"12.30evil","toppedUp":"10.00","granted":"2.30"}"#,
            #"{"currency":"CNY","total":"12.30","toppedUp":"10.00evil","granted":"2.30"}"#,
            #"{"currency":"CNY","total":"12.30","toppedUp":"10.00","granted":"2.30evil"}"#,
        ]
        for payload in payloads {
            do {
                _ = try decoder.decode(DeepSeekBalance.self, from: Data(payload.utf8))
                expect(false, "polluted amount must be rejected")
            } catch {
                expect(true, "polluted amount rejected")
            }
        }
        let unicodeAmount = "{\"currency\":\"CNY\",\"total\":\"12.30\u{0663}\",\"toppedUp\":\"10.00\",\"granted\":\"2.30\"}"
        do {
            _ = try decoder.decode(DeepSeekBalance.self, from: Data(unicodeAmount.utf8))
            expect(false, "non-ASCII digit amount must be rejected")
        } catch {
            expect(true, "non-ASCII digit amount rejected")
        }
    }

    // Codex 缓存日期只接受严格 ASCII UTC 秒；后缀、换行、非法日历日期全部拒绝。
    do {
        let goodJSON = #"""
        {"schemaVersion":1,"cards":[{"id":"codex","status":"fresh","source":"codexUsage","fromCache":true,"data":{"plan":null,"sessionAccountVerified":true,"subscriptionExpiresAt":"2026-02-03T12:34:56Z","subscriptionRenewsAt":"2026-02-01T00:00:00Z","windows":[]}}]}
        """#
        let good = try quotaReviewDecode(goodJSON, fromCache: true)
        expect(good.card("codex")?.codex?.subscriptionExpiresAt != nil, "strict UTC date accepted")
        expect(QuotaCacheSanitizer.strictUTCSeconds("2026-02-03T12:34:56Z") != nil, "strict parser positive")
        let badDates = [
            "2026-02-03T12:34:56Zx",
            "2026-02-03T12:34:56Z\n",
            "2026-02-30T00:00:00Z",
            "2026-02-03T12:34:56+00:00",
        ]
        for badDate in badDates {
            expect(QuotaCacheSanitizer.strictUTCSeconds(badDate) == nil, "strict parser rejects \(badDate)")
        }
        for badDate in ["2026-02-03T12:34:56Zx", "2026-02-30T00:00:00Z"] {
            let badJSON = "{\"schemaVersion\":1,\"cards\":[{\"id\":\"codex\",\"status\":\"fresh\",\"source\":\"codexUsage\",\"fromCache\":true,\"data\":{\"plan\":null,\"sessionAccountVerified\":true,\"subscriptionExpiresAt\":\"\(badDate)\",\"windows\":[]}}]}"
            let bad = try? quotaReviewDecode(badJSON, fromCache: true)
            expect(bad?.card("codex") == nil, "bad cached subscription date rejects card")
        }
    } catch {
        fatalError("FAIL quota review strict dates: \(error)")
    }

    // 未知错误码只显示固定中文短句，不能把机器码放进 tooltip。
    let liveJSON = #"""
    {"schemaVersion":1,"generatedAt":"2026-01-01T00:00:00Z","cards":[
      {"id":"codex","status":"stale","source":"codexSession","sampledAt":"2025-12-31T23:58:00Z","checkedAt":"2026-01-01T00:00:00Z","errorCode":"sk-secret-error","data":{"plan":null,"sessionAccountVerified":false,"windows":[{"id":"primary","label":"5 小时","durationSeconds":18000,"remainingPercent":62,"resetsAt":null}]}}
    ]}
    """#
    do {
        let snapshot = try quotaReviewDecode(liveJSON)
        let card = snapshot.card("codex")
        let view = UnifiedQuotaCardView(id: "codex")
        view.update(card, now: fixedNow)
        expect(view.displayedStatusText == "会话快照", "codex session status shown once")
        expect(view.displayedStatusToolTip?.contains("sk-secret") == false, "tooltip hides raw error code")
        expect(view.displayedStatusToolTip == "实时查询失败：读取额度失败", "unknown code maps to generic text")
        expect(legacyQuotaError("sk-secret-error", id: "codex") == "读取额度失败",
               "unknown error maps to generic text")
    } catch {
        fatalError("FAIL quota review live decode: \(error)")
    }

    // DeepSeek available=false：琥珀点 + 只显示一次“账户不可用”。
    do {
        let json = #"""
        {"schemaVersion":1,"generatedAt":"2026-01-01T00:00:00Z","cards":[{"id":"deepseek","status":"fresh","source":"deepseekOfficial","sampledAt":"2026-01-01T00:00:00Z","checkedAt":"2026-01-01T00:00:00Z","errorCode":null,"data":{"available":false,"balances":[{"currency":"CNY","total":"0.00","toppedUp":"0.00","granted":"0.00"}]}}]}
        """#
        let snapshot = try quotaReviewDecode(json)
        expect(QuotaFormatting.statusText(snapshot.card("deepseek")) == "账户不可用", "DeepSeek unavailable text once")
        let view = UnifiedQuotaCardView(id: "deepseek")
        view.update(snapshot.card("deepseek"), now: fixedNow)
        expect(view.displayedStatusText == "账户不可用", "DeepSeek header status once")
    } catch {
        fatalError("FAIL quota review DeepSeek unavailable: \(error)")
    }

    // 磁盘读数标上次读取，实时 fresh 才标采样于；会话快照始终上次读取。
    let sampleJSON = #"""
    {"schemaVersion":1,"generatedAt":"2026-01-01T00:00:00Z","cards":[
      {"id":"deepseek","status":"fresh","source":"deepseekOfficial","sampledAt":"2026-01-01T00:00:00Z","checkedAt":"2026-01-01T00:00:00Z","errorCode":null,"fromCache":false,"data":{"available":true,"balances":[{"currency":"CNY","total":"12.30","toppedUp":"10.00","granted":"2.30"}]}},
      {"id":"codex","status":"stale","source":"codexSession","sampledAt":"2025-12-31T23:58:00Z","checkedAt":"2026-01-01T00:00:00Z","errorCode":"auth_failed","fromCache":false,"data":{"plan":null,"sessionAccountVerified":false,"windows":[]}},
      {"id":"agy","status":"fresh","source":"agyUsage","sampledAt":"2026-01-01T00:00:00Z","checkedAt":"2026-01-01T00:00:00Z","errorCode":null,"fromCache":false,"data":{"groups":[]}}
    ]}
    """#
    do {
        let live = try quotaReviewDecode(sampleJSON)
        let cached = try quotaReviewDecode(sampleJSON, fromCache: true)
        expect(QuotaFormatting.sampleText(cached.card("deepseek"), now: fixedNow)?.contains("上次读取") == true,
               "cache reading is last read")
        expect(QuotaFormatting.sampleText(live.card("deepseek"), now: fixedNow)?.contains("采样于") == true,
               "live fresh reading is sampled now")
        expect(QuotaFormatting.sampleText(live.card("codex"), now: fixedNow)?.contains("上次读取") == true,
               "codex session always last read")
    } catch {
        fatalError("FAIL quota review sample decode: \(error)")
    }

    // 代理探测在途时保存设置：必须保持 .checking，而不是短暂回到“尚未检查”。
    do {
        let inFlight = ProxyRefreshPlan.afterSettingsChange(inFlight: true, mode: .auto)
        expect(inFlight?.kind == .checking && inFlight?.summaryText == "检查中…",
               "settings while probing stays checking")
        expect(ProxyRefreshPlan.afterSettingsChange(inFlight: false, mode: .auto) == nil,
               "idle settings lets restart set checking")
        let checking = ProxyRefreshPlan.checkingResult(mode: .manual)
        expect(checking.kind == .checking && checking.modeLabel == "手动代理", "checking mode label")
    }

    // 流式首帧：未完成占位卡显示“读取中”，不能闪“不可用”；最终行切换；有缓存时保留缓存。
    do {
        let partialJSON = #"""
        {"schemaVersion":1,"generatedAt":"2026-01-01T00:00:00Z","cards":[
          {"id":"deepseek","status":"fresh","source":"deepseekOfficial","sampledAt":"2026-01-01T00:00:00Z","checkedAt":"2026-01-01T00:00:00Z","errorCode":null,"fromCache":false,"data":{"available":true,"balances":[{"currency":"CNY","total":"1.00","toppedUp":"1.00","granted":"0.00"}]}},
          {"id":"codex","status":"unavailable","source":null,"sampledAt":null,"checkedAt":null,"errorCode":null,"fromCache":false,"data":null},
          {"id":"agy","status":"unavailable","source":null,"sampledAt":null,"checkedAt":null,"errorCode":null,"fromCache":false,"data":null}
        ]}
        """#
        let finalJSON = #"""
        {"schemaVersion":1,"generatedAt":"2026-01-01T00:01:00Z","cards":[
          {"id":"deepseek","status":"fresh","source":"deepseekOfficial","sampledAt":"2026-01-01T00:00:00Z","checkedAt":"2026-01-01T00:00:00Z","errorCode":null,"fromCache":false,"data":{"available":true,"balances":[]}},
          {"id":"codex","status":"unavailable","source":null,"sampledAt":null,"checkedAt":"2026-01-01T00:01:00Z","errorCode":"auth_failed","fromCache":false,"data":null},
          {"id":"agy","status":"unavailable","source":null,"sampledAt":null,"checkedAt":"2026-01-01T00:01:00Z","errorCode":"missing_cli","fromCache":false,"data":null}
        ]}
        """#
        let partial = try quotaReviewDecode(partialJSON)
        let final = try quotaReviewDecode(finalJSON)
        let client = QuotaClient(cacheURL: FileManager.default.temporaryDirectory
            .appendingPathComponent("ferret-quota-stream-\(UUID().uuidString).json"),
            cliURL: URL(fileURLWithPath: "/tmp/fake-quota.py"), callbackQueue: queue)
        let live = StatusBarPopover(quota: client, now: { fixedNow })
        live.testSetLoading()
        live.testApply(partial)
        expect(live.testStatus("codex") == "读取中…", "stream placeholder stays loading")
        live.testApply(final)
        expect(live.testStatus("codex") != "读取中…", "final line leaves loading")
        live.testFinishRefreshing()

        let cached = try quotaReviewDecode(sampleJSON, fromCache: true)
        let cachedPopover = StatusBarPopover(quota: client, now: { fixedNow })
        cachedPopover.testApplyCache(cached)
        cachedPopover.testSetLoading()
        cachedPopover.testApply(partial)
        expect(cachedPopover.testStatus("codex") == "会话快照", "cached card survives placeholder")
        cachedPopover.testFinishRefreshing()
    } catch {
        fatalError("FAIL quota review streaming: \(error)")
    }

    // 子进程 SIGTERM 后短暂等待回收，句柄在退出后才释放。
    do {
        let handle = ProcessQuotaHandle(executable: URL(fileURLWithPath: "/bin/sleep"), arguments: ["5"])
        let exitSemaphore = DispatchSemaphore(value: 0)
        handle.onExit = { _ in exitSemaphore.signal() }
        try handle.start()
        usleep(100_000)
        let start = Date()
        handle.terminate()
        expect(Date().timeIntervalSince(start) < 3, "terminate waits for process")
        expect(quotaReviewWait(exitSemaphore, 2), "terminated process exits")
    } catch {
        expect(false, "process terminate: \(error)")
    }

    // NSPopover delegate 与系统关闭路径：关闭后新快照不能重启倒计时。
    _ = NSApplication.shared
    let client = QuotaClient(cacheURL: FileManager.default.temporaryDirectory
        .appendingPathComponent("ferret-quota-review-\(UUID().uuidString).json"),
        cliURL: URL(fileURLWithPath: "/tmp/fake-quota.py"), callbackQueue: queue)
    let popover = StatusBarPopover(quota: client, now: { fixedNow })
    expect(popover.testHasDelegate, "popover delegate is bound")
    if let snapshot = try? quotaReviewDecode(sampleJSON) {
        popover.testApply(snapshot)
        popover.testSimulateOpen()
        expect(popover.testIsCountdownRunning, "countdown starts while visible")
        popover.testSimulateSystemClose()
        expect(!popover.testIsCountdownRunning, "system close stops countdown")
        popover.testApply(snapshot)
        expect(!popover.testIsCountdownRunning, "closed popover does not restart countdown")
    } else {
        expect(false, "popover fixture decode")
    }

    print("PASS: \(checks) quota review checks")
}
