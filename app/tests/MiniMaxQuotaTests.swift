import Cocoa

private func miniDecode(_ json: String) throws -> QuotaSnapshot {
    try JSONDecoder().decode(QuotaSnapshot.self, from: Data(json.utf8))
}

// 卡片上真实显示的文字：断言「不展示」而不是只测纯函数。
private func displayedTexts(_ view: NSView) -> [String] {
    var texts: [String] = []
    func walk(_ node: NSView) {
        if let field = node as? NSTextField, !field.stringValue.isEmpty { texts.append(field.stringValue) }
        node.subviews.forEach(walk)
    }
    walk(view)
    return texts
}

private func miniMaxSnapshot(_ data: String) -> String {
    "{\"schemaVersion\":1,\"cards\":[{\"id\":\"minimax\",\"status\":\"fresh\",\"source\":\"minimaxTokenPlan\","
        + "\"sampledAt\":\"2026-01-01T00:00:00Z\",\"checkedAt\":\"2026-01-01T00:00:00Z\",\"fromCache\":false,"
        + "\"data\":\(data)}]}"
}

private let miniMaxDataJSON = #"""
{"groups":[
 {"id":"group-1","kind":"text","available":true,"windows":[
   {"id":"interval","durationSeconds":18000,"remainingPercent":85,"remainingCount":850,"totalCount":1000,"resetsAt":"2026-01-01T05:00:00Z","limitState":"limited","boostPermille":null},
   {"id":"weekly","durationSeconds":604800,"remainingPercent":70,"remainingCount":700,"totalCount":1000,"resetsAt":"2026-01-05T00:00:00Z","limitState":"limited","boostPermille":1500}]},
 {"id":"group-2","kind":"image","available":false,"windows":[]},
 {"id":"group-3","kind":"speech","available":true,"windows":[
   {"id":"interval","durationSeconds":86400,"remainingPercent":null,"remainingCount":null,"totalCount":null,"resetsAt":null,"limitState":"unlimited","boostPermille":null}]}
]}
"""#

private let fourCardJSON = #"""
{"schemaVersion":1,"generatedAt":"2026-01-01T00:00:00Z","cards":[
 {"id":"deepseek","status":"fresh","source":"deepseekOfficial","sampledAt":"2026-01-01T00:00:00Z","checkedAt":"2026-01-01T00:00:00Z","fromCache":false,"data":{"available":true,"balances":[{"currency":"CNY","total":"1.00","toppedUp":"1.00","granted":"0.00"}]}},
 {"id":"codex","status":"fresh","source":"codexUsage","sampledAt":"2026-01-01T00:00:00Z","checkedAt":"2026-01-01T00:00:00Z","fromCache":false,"data":{"plan":"plus","sessionAccountVerified":true,"windows":[]}},
 {"id":"agy","status":"fresh","source":"agyUsage","sampledAt":"2026-01-01T00:00:00Z","checkedAt":"2026-01-01T00:00:00Z","fromCache":false,"data":{"groups":[]}},
 {"id":"minimax","status":"fresh","source":"minimaxTokenPlan","sampledAt":"2026-01-01T00:00:00Z","checkedAt":"2026-01-01T00:00:00Z","fromCache":false,"data":MINIMAX_DATA}
]}
"""#

private let threeCardJSON = #"""
{"schemaVersion":1,"generatedAt":"2026-01-01T00:00:00Z","cards":[
 {"id":"deepseek","status":"fresh","source":"deepseekOfficial","sampledAt":"2026-01-01T00:00:00Z","checkedAt":"2026-01-01T00:00:00Z","fromCache":false,"data":{"available":true,"balances":[]}},
 {"id":"codex","status":"fresh","source":"codexUsage","sampledAt":"2026-01-01T00:00:00Z","checkedAt":"2026-01-01T00:00:00Z","fromCache":false,"data":{"plan":null,"sessionAccountVerified":true,"windows":[]}},
 {"id":"agy","status":"fresh","source":"agyUsage","sampledAt":"2026-01-01T00:00:00Z","checkedAt":"2026-01-01T00:00:00Z","fromCache":false,"data":{"groups":[]}}
]}
"""#

func runMiniMaxQuotaTests() {
    var checks = 0
    func expect(_ condition: @autoclosure () -> Bool, _ message: String) {
        checks += 1
        guard condition() else { fatalError("FAIL minimax: " + message) }
    }
    _ = NSApplication.shared
    let now = Date(timeIntervalSince1970: 1_700_000_000)

    do {
        let data = try JSONDecoder().decode(MiniMaxData.self, from: Data(miniMaxDataJSON.utf8))
        expect(data.groups.count == 3 && data.groups[1].available == false, "MiniMax groups decode")
        expect(data.groups[0].kind == .text && data.groups[1].kind == .image, "group kinds")
        let rows = MiniMaxPresentation.rows(data)
        expect(rows.contains { $0.window.boostPermille == 1500 }, "weekly boost")
        expect(MiniMaxPresentation.boostText(rows.first { $0.window.boostPermille != nil }!.window) == "×1.5 周倍率",
               "weekly boost label")
        for (permille, expected) in [(1250, "×1.25 周倍率"), (1500, "×1.5 周倍率"), (1001, "×1.001 周倍率"), (2000, "×2 周倍率")] {
            let boostJSON = "{\"groups\":[{\"id\":\"g\",\"kind\":\"text\",\"available\":true,\"windows\":[{\"id\":\"weekly\",\"durationSeconds\":604800,\"remainingPercent\":50,\"limitState\":\"limited\",\"boostPermille\":\(permille)}]}]}"
            let boostData = try JSONDecoder().decode(MiniMaxData.self, from: Data(boostJSON.utf8))
            expect(MiniMaxPresentation.boostText(boostData.groups[0].windows[0]) == expected, "boost \(permille)")
        }
        expect(MiniMaxPresentation.windowTitle(data.groups[0].windows[1]) == "周", "weekly window label")
        let unlimited = data.groups[2].windows[0]
        expect(MiniMaxPresentation.statusText(unlimited) == "不限额", "unlimited status")
        expect(MiniMaxPresentation.countText(data.groups[0].windows[1]) == "剩余 700 / 1000 额度单位",
               "trusted count text")
        expect(MiniMaxCountLayout.lines(data.groups[0].windows[1]) == ["剩余 700 / 1000 额度单位"],
               "short counts stay one line")
        let countsJSON = #"{"groups":[{"id":"g","kind":"text","available":true,"windows":[{"id":"weekly","durationSeconds":604800,"remainingPercent":80,"remainingCount":9007199254740990,"totalCount":9007199254740991,"limitState":"limited"}]}]}"#
        let countsData = try JSONDecoder().decode(MiniMaxData.self, from: Data(countsJSON.utf8))
        let longLines = MiniMaxCountLayout.lines(countsData.groups[0].windows[0]) ?? []
        expect(longLines.count == 2, "large counts split into two lines")
        let font = NSFont.systemFont(ofSize: 12)
        for line in longLines {
            expect((line as NSString).size(withAttributes: [.font: font]).width <= 290,
                   "large count line fits 290 pt")
        }
        expect(MiniMaxCountLayout.tooltip(countsData.groups[0].windows[0])?.contains("总量 9007199254740991")
               == true, "large count tooltip full")
        expect(MiniMaxPresentation.missingGroupLabels(data) == ["图像"], "missing group label")
        expect(MiniMaxPresentation.statusText(data.groups[0].windows[1]) == "70%", "exhausted base percent")
        expect(QuotaFormatting.errorText("non_official_config", card: .minimax) == "请配置官方订阅地区和 Key",
               "MiniMax region error")
        expect(QuotaFormatting.errorText("missing_credentials", card: .minimax) == "未配置官方订阅 Key",
               "MiniMax missing key error")
        expect(QuotaFormatting.errorText("unsupported_auth", card: .minimax) == "需要官方订阅 Key",
               "MiniMax auth error")
    } catch {
        fatalError("FAIL minimax data: \(error)")
    }

    // 仅周窗口、共享周读数合并、耗尽文案。
    do {
        let weeklyJSON = #"{"groups":[{"id":"g","kind":"video","available":true,"windows":[{"id":"weekly","durationSeconds":604800,"remainingPercent":50,"limitState":"limited","boostPermille":1500}]}]}"#
        let weekly = try JSONDecoder().decode(MiniMaxData.self, from: Data(weeklyJSON.utf8))
        let rows = MiniMaxPresentation.rows(weekly)
        expect(rows.count == 1 && rows[0].window.id == "weekly", "weekly-only window")
        expect(MiniMaxPresentation.windowTitle(rows[0].window) == "周", "weekly-only title")
        let sharedJSON = #"{"groups":[{"id":"g1","kind":"text","available":true,"windows":[{"id":"weekly","durationSeconds":604800,"remainingPercent":50,"limitState":"limited","boostPermille":1000}]},{"id":"g2","kind":"image","available":true,"windows":[{"id":"weekly","durationSeconds":604800,"remainingPercent":50,"limitState":"limited","boostPermille":1000}]}]}"#
        let shared = try JSONDecoder().decode(MiniMaxData.self, from: Data(sharedJSON.utf8))
        let sharedRows = MiniMaxPresentation.rows(shared)
        expect(sharedRows.count == 1 && sharedRows[0].shared, "identical shared weekly merged")
        let differentJSON = sharedJSON.replacingOccurrences(of: "\"durationSeconds\":604800", with: "\"durationSeconds\":86400", options: [], range: sharedJSON.range(of: "\"durationSeconds\":604800", options: [], range: sharedJSON.range(of: "\"durationSeconds\":604800")!.upperBound..<sharedJSON.endIndex))
        let different = try JSONDecoder().decode(MiniMaxData.self, from: Data(differentJSON.utf8))
        expect(MiniMaxPresentation.rows(different).count == 2, "different weekly durations not merged")
        let exhaustedJSON = #"{"groups":[{"id":"g","kind":"other","available":true,"windows":[{"id":"interval","durationSeconds":18000,"remainingPercent":0,"limitState":"exhausted"}]}]}"#
        let exhausted = try JSONDecoder().decode(MiniMaxData.self, from: Data(exhaustedJSON.utf8))
        expect(MiniMaxPresentation.statusText(exhausted.groups[0].windows[0]) == "0% · 已耗尽", "exhausted status")
    } catch {
        fatalError("FAIL minimax weekly: \(error)")
    }

    // 严格校验：布尔百分比、计数倒挂、1970 时间、>2 窗口、空组。
    do {
        let decoder = JSONDecoder()
        let invalid = [
            #"{"groups":[{"id":"g","kind":"text","available":true,"windows":[{"id":"interval","durationSeconds":18000,"remainingPercent":true,"limitState":"limited"}]}]}"#,
            #"{"groups":[{"id":"g","kind":"text","available":true,"windows":[{"id":"interval","durationSeconds":18000,"remainingPercent":50,"remainingCount":2,"totalCount":1,"limitState":"limited"}]}]}"#,
            #"{"groups":[{"id":"g","kind":"text","available":true,"windows":[{"id":"interval","durationSeconds":18000,"remainingPercent":50,"resetsAt":"1970-01-01T00:00:00Z","limitState":"limited"}]}]}"#,
            #"{"groups":[{"id":"g","kind":"text","available":true,"windows":[{"id":"interval","durationSeconds":18000,"remainingPercent":50,"limitState":"limited"},{"id":"weekly","durationSeconds":604800,"remainingPercent":50,"limitState":"limited"},{"id":"interval2","durationSeconds":3600,"remainingPercent":50,"limitState":"limited"}]}]}"#,
            #"{"groups":[]}"#,
            #"{"groups":[{"id":"g","kind":true,"available":true,"windows":[]}]}"#,
            #"{"groups":[{"id":"g","kind":"text","available":true,"windows":[{"id":"interval","durationSeconds":18000,"remainingPercent":50,"limitState":true}]}]}"#,
        ]
        for json in invalid {
            expect((try? decoder.decode(MiniMaxData.self, from: Data(json.utf8))) == nil, "invalid MiniMax data rejected")
        }
    }

    // 在途旧卡（fromCache）显示“上次读取”，新采样显示“采样于”。
    do {
        let staleJSON = #"""
        {"schemaVersion":1,"cards":[{"id":"minimax","status":"stale","source":"minimaxTokenPlan","sampledAt":"2026-01-01T00:00:00Z","checkedAt":"2026-01-01T00:00:00Z","fromCache":true,"data":MINIMAX_DATA}]}
        """#
        let stale = try miniDecode(staleJSON.replacingOccurrences(of: "MINIMAX_DATA", with: miniMaxDataJSON))
        expect(QuotaFormatting.sampleText(stale.card(.minimax), now: now)?.contains("上次读取") == true,
               "in-flight MiniMax reading is last read")
        let freshJSON = staleJSON.replacingOccurrences(of: "\"stale\"", with: "\"fresh\"")
            .replacingOccurrences(of: "\"fromCache\":true", with: "\"fromCache\":false")
        let fresh = try miniDecode(freshJSON.replacingOccurrences(of: "MINIMAX_DATA", with: miniMaxDataJSON))
        expect(QuotaFormatting.sampleText(fresh.card(.minimax), now: now)?.contains("采样于") == true,
               "fresh MiniMax reading is sampled")
    } catch {
        fatalError("FAIL minimax sample text: \(error)")
    }

    // 卡片只展示周额度：5 小时 / 24 小时的短窗口不再出现。
    do {
        let snapshot = try miniDecode(fourCardJSON.replacingOccurrences(of: "MINIMAX_DATA", with: miniMaxDataJSON))
        let weeklyCard = MiniMaxQuotaCardView()
        weeklyCard.update(snapshot.card(.minimax), now: now)
        let texts = displayedTexts(weeklyCard)
        expect(!texts.contains { $0.contains("5 小时") || $0.contains("24 小时") }, "短窗口不展示")
        expect(texts.contains("文本 · 周"), "只展示周窗口")
        expect(texts.contains("图像 · 当前套餐未包含"), "缺额组仍提示")
        expect(texts.contains { $0.contains("剩余 700 / 1000") }, "周额度计数保留")
        expect(texts.contains { $0.contains("×1.5 周倍率") }, "周倍率保留")
        expect(texts.contains { $0.contains("重置") }, "重置倒计时保留")

        let sharedJSON = #"{"groups":[{"id":"g1","kind":"text","available":true,"windows":[{"id":"weekly","durationSeconds":604800,"remainingPercent":50,"limitState":"limited","boostPermille":1000}]},{"id":"g2","kind":"image","available":true,"windows":[{"id":"weekly","durationSeconds":604800,"remainingPercent":50,"limitState":"limited","boostPermille":1000}]}]}"#
        let sharedCard = MiniMaxQuotaCardView()
        sharedCard.update(try miniDecode(miniMaxSnapshot(sharedJSON)).card(.minimax), now: now)
        let sharedTexts = displayedTexts(sharedCard)
        expect(sharedTexts.contains("共享周额度 · 周"), "共享周额度合并展示")
        expect(sharedTexts.filter { $0.hasSuffix("· 周") }.count == 1, "合并后只有一条周额度")

        let intervalOnlyJSON = #"{"groups":[{"id":"g","kind":"text","available":true,"windows":[{"id":"interval","durationSeconds":18000,"remainingPercent":85,"limitState":"limited"}]}]}"#
        let emptyCard = MiniMaxQuotaCardView()
        emptyCard.update(try miniDecode(miniMaxSnapshot(intervalOnlyJSON)).card(.minimax), now: now)
        expect(displayedTexts(emptyCard).contains("暂无周额度"), "无周窗口时显示空态")

        // weekly 窗口标题固定为「周」，不再按时长映射。
        for seconds in [18_000, 86_400] {
            let json = "{\"groups\":[{\"id\":\"g\",\"available\":true,\"windows\":[{\"id\":\"weekly\",\"durationSeconds\":\(seconds)}]}]}"
            let card = MiniMaxQuotaCardView()
            card.update(try miniDecode(miniMaxSnapshot(json)).card(.minimax), now: now)
            let titles = displayedTexts(card)
            expect(titles.contains { $0.hasSuffix("· 周") }, "weekly 标题固定为周")
            expect(!titles.contains { $0.contains("5 小时") || $0.contains("24 小时") }, "weekly 不映射短窗口")
        }
        let twoJSON = #"{"groups":[{"id":"g1","available":true,"windows":[{"id":"weekly","durationSeconds":604800}]},{"id":"g2","available":true,"windows":[{"id":"weekly","durationSeconds":86400}]}]}"#
        let twoCard = MiniMaxQuotaCardView()
        twoCard.update(try miniDecode(miniMaxSnapshot(twoJSON)).card(.minimax), now: now)
        expect(displayedTexts(twoCard).filter { $0.hasSuffix("· 周") }.count == 2, "不同 durationSeconds 的周窗口不合并")
    } catch {
        fatalError("FAIL minimax weekly-only: \(error)")
    }

    // 四卡成功、旧三卡兼容与损坏第四卡隔离。
    do {
        let four = try miniDecode(fourCardJSON.replacingOccurrences(of: "MINIMAX_DATA", with: miniMaxDataJSON))
        expect(four.cards.count == 4 && four.card(.minimax) != nil, "four cards decode")
        let card = MiniMaxQuotaCardView()
        expect(card.title == "MiniMax", "MiniMax card title")
        card.update(four.card(.minimax), now: now)
        card.frame.size = NSSize(width: 312, height: 0)
        card.layoutSubtreeIfNeeded()
        expect(card.fittingSize.height > 60, "MiniMax card renders body")
        expect(QuotaCardID.allIDs == [.deepseek, .codex, .agy, .minimax], "card order")
        let three = try miniDecode(threeCardJSON)
        expect(three.cards.count == 3 && three.card(.minimax) == nil, "three-card cache compatible")
        let oldCache = QuotaPopoverViewController(now: { now })
        _ = oldCache.view
        oldCache.setLoading()
        oldCache.applyCache(three)
        oldCache.testLayout()
        expect(oldCache.testMiniMaxStatus == "读取中…", "three-card cache shows MiniMax loading")
        let brokenJSON = fourCardJSON
            .replacingOccurrences(of: "MINIMAX_DATA", with: #"{"groups":[{"id":"g","kind":"text","available":true,"windows":[{"id":"interval","durationSeconds":18000,"remainingPercent":101,"limitState":"limited"}]}]}"#)
        let broken = try miniDecode(brokenJSON)
        expect(broken.cards.count == 3 && broken.card(.minimax) == nil, "broken fourth card isolated")
    } catch {
        fatalError("FAIL minimax cards: \(error)")
    }

    // 初次磁盘缓存不展示 MiniMax；CLI 清空占位保持读取态；真实结果才展示。
    do {
        let four = try miniDecode(fourCardJSON.replacingOccurrences(of: "MINIMAX_DATA", with: miniMaxDataJSON))
        let controller = QuotaPopoverViewController(now: { now })
        _ = controller.view
        controller.setLoading()
        controller.applyCache(four)
        controller.testLayout()
        expect(controller.testMiniMaxStatus == "读取中…", "cached MiniMax waits for CLI")
        controller.setLoading()
        let placeholder = try miniDecode(threeCardJSON)
        controller.apply(placeholder)
        controller.testLayout()
        expect(controller.testMiniMaxStatus == "读取中…", "missing MiniMax stays loading")
        controller.apply(four)
        controller.testLayout()
        expect(controller.testMiniMaxStatus == "可用", "verified MiniMax displays")
        expect(controller.testDocumentHeight > 200, "four-card document rendered")
        controller.setLoading()
        controller.apply(placeholder)
        controller.testLayout()
        expect(controller.testMiniMaxStatus == "读取中…", "cleared placeholder does not restore old MiniMax")
        controller.finishRefreshing()
        controller.testLayout()
        expect(controller.testMiniMaxStatus == "不可用", "finished placeholder shows unavailable")
    } catch {
        fatalError("FAIL minimax cache: \(error)")
    }

    // 进程失败后退出读取态。
    do {
        let failed = QuotaPopoverViewController(now: { now })
        _ = failed.view
        failed.setLoading()
        failed.showError("额度读取失败")
        failed.testLayout()
        expect(failed.testMiniMaxStatus == "不可用", "failed refresh exits MiniMax loading")
    }

    // 四卡尺寸/滚动/关闭停表。
    do {
        let four = try miniDecode(fourCardJSON.replacingOccurrences(of: "MINIMAX_DATA", with: miniMaxDataJSON))
        let controller = QuotaPopoverViewController(now: { now })
        _ = controller.view
        controller.apply(four)
        controller.testLayout()
        expect(controller.testViewportHeight >= 300, "four-card viewport")
        controller.testSetScrollOffset(100)
        controller.apply(four)
        controller.testLayout()
        expect(controller.testScrollOffset.y >= 0, "four-card scroll clamped")
        controller.scrollToTop()
        expect(controller.testScrollOffset.y == 0, "four-card scroll top")

        let client = QuotaClient(cacheURL: FileManager.default.temporaryDirectory
            .appendingPathComponent("ferret-minimax-\(UUID().uuidString).json"),
            cliURL: URL(fileURLWithPath: "/tmp/fake-quota.py"), callbackQueue: .main)
        let popover = StatusBarPopover(quota: client, now: { now })
        popover.testApply(four)
        popover.testSimulateOpen()
        expect(popover.testIsCountdownRunning, "four-card countdown starts")
        popover.testSimulateSystemClose()
        expect(!popover.testIsCountdownRunning, "four-card countdown stops")
    } catch {
        fatalError("FAIL minimax popover: \(error)")
    }

    print("PASS: \(checks) minimax checks")
}
