import Cocoa

private func layoutSnapshot(_ json: String) throws -> QuotaSnapshot {
    try JSONDecoder().decode(QuotaSnapshot.self, from: Data(json.utf8))
}

private let fullLayoutJSON = #"""
{"schemaVersion":1,"generatedAt":"2026-01-01T00:00:00Z","cards":[
  {"id":"deepseek","status":"fresh","source":"deepseekOfficial","sampledAt":"2026-01-01T00:00:00Z","checkedAt":"2026-01-01T00:00:00Z","errorCode":null,"fromCache":false,"data":{"available":true,"balances":[{"currency":"CNY","total":"61.93","toppedUp":"10.00","granted":"2.30"}]}},
  {"id":"codex","status":"fresh","source":"codexUsage","sampledAt":"2026-01-01T00:00:00Z","checkedAt":"2026-01-01T00:00:00Z","errorCode":null,"fromCache":false,"data":{"plan":"plus","sessionAccountVerified":true,"windows":[
    {"id":"w1","label":"5 小时","durationSeconds":18000,"remainingPercent":40,"resetsAt":"2026-01-01T05:00:00Z"},
    {"id":"w2","label":"周","durationSeconds":604800,"remainingPercent":78,"resetsAt":"2026-01-05T00:00:00Z"},
    {"id":"w3","label":"窗口 3","durationSeconds":3600,"remainingPercent":90,"resetsAt":"2026-01-01T01:00:00Z"}]}},
  {"id":"agy","status":"fresh","source":"agyUsage","sampledAt":"2026-01-01T00:00:00Z","checkedAt":"2026-01-01T00:00:00Z","errorCode":null,"fromCache":false,"data":{"groups":[
    {"id":"gemini","label":"Gemini","buckets":[
      {"id":"g1","label":"5 小时","durationSeconds":18000,"remainingPercent":85,"resetsAt":"2026-01-01T02:00:00Z"},
      {"id":"g2","label":"周","durationSeconds":604800,"remainingPercent":70,"resetsAt":"2026-01-05T00:00:00Z"}]},
    {"id":"claude","label":"Claude/GPT","buckets":[
      {"id":"c1","label":"5 小时","durationSeconds":18000,"remainingPercent":42,"resetsAt":"2026-01-01T02:00:00Z"},
      {"id":"c2","label":"周","durationSeconds":604800,"remainingPercent":64,"resetsAt":"2026-01-05T00:00:00Z"}]}]}}
]}
"""#

func runPopoverLayoutTests() {
    var checks = 0
    func expect(_ condition: @autoclosure () -> Bool, _ message: String) {
        checks += 1
        guard condition() else { fatalError("FAIL popover: " + message) }
    }
    _ = NSApplication.shared
    let now = Date(timeIntervalSince1970: 1_700_000_000)

    // 加载态：三张占位卡 + 上下各 12 pt 不裁剪，初始偏移为 0。
    let loading = QuotaPopoverViewController(now: { now })
    _ = loading.view
    loading.testLayout()
    expect(loading.preferredContentSize.width == 350, "350 pt width")
    expect(loading.testViewportHeight >= loading.testDocumentHeight, "loading document fully visible")
    expect(loading.testDocumentHeight >= 169, "loading document includes 24 pt padding")
    expect(loading.testScrollOffset.y == 0, "loading starts at top")
    expect(loading.testConnectionHeight < 60, "connection is compact")

    // 完整数据：常规屏视口约 414，460 pt 屏约 322。
    do {
        let snapshot = try layoutSnapshot(fullLayoutJSON)
        let ready = QuotaPopoverViewController(now: { now })
        _ = ready.view
        ready.apply(snapshot)
        ready.testLayout()
        expect(ready.testConnectionHeight < 60, "ready connection is compact")
        expect(ready.testViewportHeight >= 400, "ready viewport ~414")
        ready.screenHeight = 460
        ready.refreshSize()
        ready.testLayout()
        expect(ready.testViewportHeight >= 310, "short screen viewport ~322")
        expect(ready.preferredContentSize.height < 460, "short screen content capped")
    } catch {
        fatalError("FAIL popover full fixture: \(error)")
    }

    // 失败后重试：错误区清除并回落。
    let errorPopover = QuotaPopoverViewController(now: { now })
    _ = errorPopover.view
    errorPopover.testLayout()
    let loadingHeight = errorPopover.preferredContentSize.height
    errorPopover.showError("额度读取没有返回数据")
    errorPopover.testLayout()
    expect(errorPopover.preferredContentSize.height > loadingHeight, "error adds height")
    errorPopover.setLoading()
    errorPopover.testLayout()
    expect(errorPopover.preferredContentSize.height == loadingHeight, "retry drops error height")

    // 重开归零 vs 打开中刷新保留偏移。
    do {
        let snapshot = try layoutSnapshot(fullLayoutJSON)
        let popover = QuotaPopoverViewController(now: { now })
        _ = popover.view
        popover.apply(snapshot)
        popover.testLayout()
        popover.testSetScrollOffset(200)
        let preserved = popover.testScrollOffset.y
        expect(preserved > 0, "scroll offset can be set")
        popover.apply(snapshot)
        popover.testLayout()
        expect(popover.testScrollOffset.y == preserved, "refresh keeps offset")
        popover.scrollToTop()
        expect(popover.testScrollOffset.y == 0, "reopen scrolls to top")
    } catch {
        fatalError("FAIL popover scroll fixture: \(error)")
    }

    // 长代理地址不遮挡“代理不通”。
    let proxy = QuotaPopoverViewController(now: { now })
    _ = proxy.view
    proxy.updateConnection(serverName: "Very Long Server Name That Should Truncate", sshText: "SSH 不可达", sshOK: false,
                           proxy: ProxyHealthResult(kind: .unreachable,
                                                    modeLabel: "手动代理 http://127.0.0.1:7897/very/long/path/that/keeps/going",
                                                    summaryText: "代理不通", detailText: "detail", latencyMs: nil,
                                                    checkedAt: now))
    proxy.testLayout()
    expect(proxy.testProxyStatusFits, "proxy status label is not truncated")
    expect(proxy.testConnectionHeight < 60, "long proxy keeps connection compact")

    // Codex 套餐到期/续费字段与格式化。
    do {
        let json = #"""
        {"schemaVersion":1,"generatedAt":"2026-01-01T00:00:00Z","cards":[{"id":"codex","status":"fresh","source":"codexUsage","sampledAt":"2026-01-01T00:00:00Z","checkedAt":"2026-01-01T00:00:00Z","fromCache":false,"data":{"plan":"plus","sessionAccountVerified":true,"subscriptionExpiresAt":"2026-01-31T00:00:00Z","subscriptionRenewsAt":"2026-02-01T00:00:00Z","subscriptionFromToken":true,"windows":[]}}]}
        """#
        let snapshot = try layoutSnapshot(json)
        let data = snapshot.card(.codex)?.codex
        expect(data?.subscriptionExpiresAt != nil && data?.subscriptionRenewsAt != nil, "subscription dates decode")
        expect(QuotaFormatting.subscriptionText(data!, now: now)?.contains("套餐有效至") == true, "renewal line")
        let sameDayJSON = #"""
        {"schemaVersion":1,"cards":[{"id":"codex","status":"fresh","source":"codexUsage","fromCache":false,"data":{"plan":null,"sessionAccountVerified":true,"subscriptionExpiresAt":"2026-01-31T00:00:00Z","subscriptionRenewsAt":"2026-01-31T12:00:00Z","windows":[]}}]}
        """#
        let sameDay = try layoutSnapshot(sameDayJSON).card(.codex)?.codex
        expect(QuotaFormatting.subscriptionText(sameDay!, now: now)?.contains("自动续费") == true, "same-day renewal line")
        let tokenJSON = #"""
        {"schemaVersion":1,"cards":[{"id":"codex","status":"fresh","source":"codexUsage","fromCache":false,"data":{"plan":null,"sessionAccountVerified":true,"subscriptionExpiresAt":"2027-01-31T00:00:00Z","subscriptionFromToken":true,"windows":[]}}]}
        """#
        let token = try layoutSnapshot(tokenJSON).card(.codex)?.codex
        expect(QuotaFormatting.subscriptionText(token!, now: now)?.contains("订阅快照有效至") == true, "token snapshot line")
        let badJSON = #"""
        {"schemaVersion":1,"cards":[{"id":"codex","status":"fresh","source":"codexUsage","fromCache":false,"data":{"plan":null,"sessionAccountVerified":true,"subscriptionExpiresAt":"not-a-date","windows":[]}}]}
        """#
        let bad = try? layoutSnapshot(badJSON)
        expect(bad?.card(.codex) == nil, "invalid subscription date rejects card")
        let crossJSON = #"""
        {"schemaVersion":1,"cards":[{"id":"codex","status":"fresh","source":"codexUsage","fromCache":false,"data":{"plan":null,"sessionAccountVerified":true,"subscriptionExpiresAt":"2027-01-31T00:00:00Z","subscriptionRenewsAt":"2027-02-01T00:00:00Z","windows":[]}}]}
        """#
        let cross = try layoutSnapshot(crossJSON).card(.codex)?.codex
        let lines = QuotaFormatting.subscriptionLines(cross!, now: now)
        expect(lines.count == 2, "cross-year dates use two lines")
        let bodyWidth: CGFloat = 302
        for line in lines {
            let width = (line as NSString).size(withAttributes: [.font: NSFont.systemFont(ofSize: 12)]).width
            expect(width <= bodyWidth, "cross-year subscription line fits 302 pt")
        }
    } catch {
        fatalError("FAIL popover subscription fixture: \(error)")
    }

    // Antigravity 双列：最长跨年重置时间在 8 pt 列间距下 100% 完整不截断。
    do {
        let json = #"""
        {"schemaVersion":1,"cards":[{"id":"agy","status":"fresh","source":"agyUsage","sampledAt":"2026-01-01T00:00:00Z","checkedAt":"2026-01-01T00:00:00Z","fromCache":false,"data":{"groups":[{"id":"gemini","label":"Gemini","buckets":[
          {"id":"g1","label":"5 小时","durationSeconds":18000,"remainingPercent":85,"resetsAt":"2027-12-31T23:59:00Z"},
          {"id":"g2","label":"周","durationSeconds":604800,"remainingPercent":70,"resetsAt":"2027-12-31T23:59:00Z"}]}]}}]}
        """#
        let snapshot = try layoutSnapshot(json)
        let card = AntigravityQuotaCardView()
        card.update(snapshot.card(.agy), now: now)
        let cardWidth = QuotaPopoverViewController.popoverWidth - 24
        card.frame.size = NSSize(width: cardWidth, height: 0)
        card.layoutSubtreeIfNeeded()
        expect(card.frame.width == cardWidth, "agy card laid out at panel width")
        var resets = 0
        func walk(_ node: NSView) {
            if let field = node as? NSTextField, field.stringValue.hasSuffix("重置"), let font = field.font {
                resets += 1
                let needed = (field.stringValue as NSString).size(withAttributes: [.font: font]).width
                expect(field.frame.width + 0.5 >= needed,
                       "agy cross-year reset is not truncated: " + field.stringValue)
            }
            node.subviews.forEach(walk)
        }
        walk(card)
        expect(resets == 2, "agy two columns both render reset text")
    } catch {
        fatalError("FAIL popover agy cross-year fixture: \(error)")
    }

    print("PASS: \(checks) popover checks")
}
