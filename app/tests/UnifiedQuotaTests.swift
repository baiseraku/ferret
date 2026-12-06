import Cocoa

func runUnifiedQuotaTests() throws {
    var checks = 0
    func expect(_ condition: @autoclosure () -> Bool, _ message: String) {
        checks += 1
        guard condition() else { fatalError("FAIL unified quota: " + message) }
    }

    let path = URL(fileURLWithPath: ROOT).appendingPathComponent("app/tests/fixtures/quota-v2-synthetic.json")
    let fixture = try Data(contentsOf: path)
    let snapshot = try JSONDecoder().decode(QuotaSnapshot.self, from: fixture)
    let sampled = QuotaDate.parse("2026-12-06T12:00:00Z")!
    let id = "synthetic-agent"
    let source = snapshot.card(id)
    expect(snapshot.isSupported && snapshot.schemaVersion == 2 && source?.plan == "studio", "open v2 IDs and plans")
    expect(source?.payload?.balances.map(\.currency) == ["CNY", "EUR"], "multiple currencies")
    let popover = QuotaPopoverViewController(now: { sampled })
    _ = popover.view
    popover.screenHeight = 260
    popover.apply(snapshot)
    popover.testLayout()
    expect(popover.cards.map(\.id) == [id] && popover.cards.first?.title == "Synthetic Agent", "dynamic discovery")
    let card = popover.cards[0]
    func bars(_ view: NSView) -> [QuotaProgressBar] { uiDescendants(view).compactMap { $0 as? QuotaProgressBar } }
    func texts(_ view: NSView) -> [String] { uiDescendants(view).compactMap { ($0 as? NSTextField)?.stringValue } }
    let progress = bars(card)
    expect(progress.map(\.referencePercent) == [50, 50, 50], "5h, weekly and monthly pace markers")
    expect(progress.map { $0.bounds.width } == [147, 147, 302] && progress.allSatisfy { $0.bounds.height == 10 },
           "pace markers fit mixed groups at their expected sizes")
    expect(QuotaFormatting.duration(2_592_000) == "月" && QuotaFormatting.duration(5_184_000) == "2 个月",
           "monthly duration formatting")
    let labels = texts(card)
    for value in ["CNY 61.93", "EUR 19.50", "充值", "合成提示", "剩余 750 / 1000 次", "×1.5 月倍率"] {
        expect(labels.contains(value), "renders \(value)")
    }
    expect(labels.contains { $0.hasPrefix("套餐有效至") } && labels.contains { $0.hasPrefix("预计 2027年") },
           "subscription dates render on separate lines across years")
    let viewport = uiDescendants(popover.view).compactMap { $0 as? QuotaScrollViewport }.first!
    expect(popover.testDocumentHeight > popover.testViewportHeight && viewport.testBottomCornerRadius == 14,
           "new card crosses the 14 pt bottom trim")
    expect(viewport.testFadeLayer != nil && viewport.scroll.contentView.layer?.mask == nil,
           "stationary fade and outer corner clipping")
    popover.testSetScrollOffset(popover.testDocumentHeight)
    expect(viewport.testBottomCornerRadius == 14, "the bottom corner mask remains active at the end")

    let partial = #"""
    {"schemaVersion":2,"cards":[
      {"id":"balance-only","title":"Balance Only","status":"fresh","payload":{"balances":[{"currency":"JPY","total":"8"}]}},
      {"id":"period-only","title":"Period Only","status":"fresh","payload":{"windowGroups":[{"id":"cycles","windows":[
        {"id":"daily","kind":"daily","remainingPercent":50,"resetsAt":"2026-12-07T00:00:00Z"},
        {"id":"custom","kind":"custom","durationSeconds":7200,"remainingPercent":60,"resetsAt":"2026-12-06T13:00:00Z"}]}]}},
      {"id":"empty","title":"Empty","status":"unavailable","checkedAt":"2026-12-06T12:00:00Z","emptyMessage":"暂无合成额度"}
    ]}
    """#
    popover.apply(try JSONDecoder().decode(QuotaSnapshot.self, from: Data(partial.utf8)))
    popover.finishRefreshing()
    popover.testLayout()
    expect(popover.cards.map(\.id) == ["balance-only", "period-only", "empty"], "accepts added cards and removes old cards")
    expect(bars(popover.cards[0]).isEmpty && !texts(popover.cards[0]).contains("暂无额度数据")
           && !texts(popover.cards[0]).contains(where: { $0.hasPrefix("套餐有效至") }), "balance-only omits absent blocks")
    expect(bars(popover.cards[1]).map(\.referencePercent) == [50, 50]
           && !texts(popover.cards[1]).contains { $0.hasPrefix("JPY") }, "daily and custom window-only card")
    expect(texts(popover.cards[2]).contains("暂无合成额度"), "adapter empty state")
    expect(popover.testScrollOffset.y <= max(0, popover.testDocumentHeight - popover.testViewportHeight),
           "size changes clamp the scroll offset")

    let decoder = JSONDecoder()
    decoder.userInfo[.quotaFromCache] = true
    let polluted = partial.replacingOccurrences(of: "Balance Only", with: "sk-injected-secret")
        .replacingOccurrences(of: #""total":"8""#, with: #""total":"NaN""#)
        .replacingOccurrences(of: "Period Only", with: "<script>")
        .replacingOccurrences(of: "暂无合成额度", with: "https://invalid")
    let cleaned = try decoder.decode(QuotaSnapshot.self, from: Data(polluted.utf8))
    expect(cleaned.cards.map(\.id) == ["period-only", "empty"], "rejects a malformed balance only")
    expect(cleaned.card("period-only")?.title == "period-only" && cleaned.card("empty")?.emptyMessage == "暂无额度数据",
           "cache rejects unsafe display strings")
    expect(cleaned.cards.allSatisfy { $0.fromCache == true }, "disk provenance overrides wire fields")

    let manyCards = (0..<33).map { ["id": "agent-\($0)"] }
    let diskBoundary = try JSONSerialization.data(withJSONObject: [
        "schemaVersion": 2, "cards": Array(manyCards.prefix(32)),
    ])
    let diskOverflow = try JSONSerialization.data(withJSONObject: ["schemaVersion": 2, "cards": manyCards])
    let boundary = try decoder.decode(QuotaSnapshot.self, from: diskBoundary)
    expect(boundary.cards.count == 32, "accepts the disk cache card limit")
    do {
        _ = try decoder.decode(QuotaSnapshot.self, from: diskOverflow)
        fatalError("FAIL unified quota: accepted an oversized disk cache")
    } catch DecodingError.dataCorrupted(let context) {
        expect(context.codingPath.last?.stringValue == "cards", "rejects oversized disk cache before constructing cards")
    }
    let largeLive = try JSONDecoder().decode(QuotaSnapshot.self, from: diskOverflow)
    expect(largeLive.cards.count == 33, "leaves live discovery unrestricted")

    let verification = #"""
    {"schemaVersion":2,"cards":[
      {"id":"minimax","status":"fresh","requireLiveVerification":false,"fromCache":false,
       "payload":{"balances":[{"currency":"CNY","total":"12"}]}},
      {"id":"future-verified","status":"fresh","requireLiveVerification":true,
       "payload":{"balances":[{"currency":"USD","total":"13"}]}},
      {"id":"ordinary","status":"fresh","requireLiveVerification":false,
       "payload":{"balances":[{"currency":"EUR","total":"14"}]}}
    ]}
    """#
    let verificationData = Data(verification.utf8)
    let diskVerification = try decoder.decode(QuotaSnapshot.self, from: verificationData)
    expect(diskVerification.card("minimax")?.requireLiveVerification == true, "disk cannot opt MiniMax out of verification")
    expect(diskVerification.card("future-verified")?.requireLiveVerification == true, "future Agent can request verification")
    expect(diskVerification.card("ordinary")?.requireLiveVerification == false, "ordinary Agent can display cached quotas")
    let missingFlag = verification.replacingOccurrences(of: #""requireLiveVerification":false,"fromCache":false,"#,
                                                        with: "")
    let diskWithoutFlag = try decoder.decode(QuotaSnapshot.self, from: Data(missingFlag.utf8))
    expect(diskWithoutFlag.card("minimax")?.requireLiveVerification == true, "disk cannot omit MiniMax verification")
    let cachedPopover = QuotaPopoverViewController(now: { sampled })
    _ = cachedPopover.view
    cachedPopover.applyCache(diskVerification)
    expect(cachedPopover.cards.compactMap { $0.currentCard?.id } == ["ordinary"], "protected balances stay hidden on disk")
    cachedPopover.apply(try JSONDecoder().decode(QuotaSnapshot.self, from: verificationData))
    expect(cachedPopover.cards.compactMap { $0.currentCard?.id } == ["minimax", "future-verified", "ordinary"],
           "CLI snapshot releases the protected balances")
    print("PASS: \(checks) unified quota checks")
}
