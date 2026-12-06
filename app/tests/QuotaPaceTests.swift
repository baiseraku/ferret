import Cocoa

func runQuotaPaceTests() throws {
    var checks = 0
    func expect(_ condition: @autoclosure () -> Bool, _ message: String) {
        checks += 1
        guard condition() else { fatalError("FAIL quota pace: " + message) }
    }

    let now = QuotaDate.parse("2026-01-01T00:00:00Z")!
    func reference(_ remaining: TimeInterval?, duration: Int? = 18_000) -> Double? {
        QuotaPace.referencePercent(durationSeconds: duration, resetsAt: remaining.map(now.addingTimeInterval), now: now)
    }

    expect(reference(18_000) == 100, "a full cycle starts at 100% remaining")
    expect(reference(9_000) == 50, "half the time remaining gives 50%")
    expect(reference(0.5).map { $0 > 0 && $0 < 0.01 } == true, "fractional time before reset remains positive")
    expect(reference(0) == nil && reference(-1) == nil, "elapsed reset hides the reference")
    expect(reference(nil) == nil, "missing reset hides the reference")
    for duration in [nil, 0, -18_000] {
        expect(reference(9_000, duration: duration) == nil, "missing or invalid duration hides the reference")
    }
    expect(reference(18_001) == 100 && reference(18_060) == 100, "clock skew is capped through 60 seconds")
    expect(reference(18_060.5) == nil, "clock skew beyond tolerance hides the reference")

    expect(QuotaPace.summary(actualRemaining: 50.4, referenceRemaining: 50)
           == "当前剩余 50.4% · 匀速参考 50%（与匀速持平）", "less than half a point is even")
    expect(QuotaPace.summary(actualRemaining: 50.5, referenceRemaining: 50)
           == "当前剩余 50.5% · 匀速参考 50%（富余 0.5%）", "positive half-point is surplus")
    expect(QuotaPace.summary(actualRemaining: 49.5, referenceRemaining: 50)
           == "当前剩余 49.5% · 匀速参考 50%（偏快 0.5%）", "negative half-point is faster usage")
    expect(QuotaPace.summary(actualRemaining: 62, referenceRemaining: nil) == "当前剩余 62%", "actual only")
    expect(QuotaPace.summary(actualRemaining: nil, referenceRemaining: nil) == "当前剩余 —", "missing actual")
    expect(QuotaPace.summary(actualRemaining: nil, referenceRemaining: 50)
           == "当前剩余 — · 匀速参考 50%", "an unknown actual has no pace comparison")

    let snapshot = try JSONDecoder().decode(QuotaSnapshot.self, from: Data(paceJSON.utf8))
    var clock = now
    let popover = QuotaPopoverViewController(now: { clock })
    _ = popover.view
    popover.apply(snapshot)
    popover.testLayout()

    func bars(in id: String) -> [QuotaProgressBar] {
        let card = popover.cards.first { $0.id == id }!
        return uiDescendants(card).compactMap { $0 as? QuotaProgressBar }
    }

    let codex = bars(in: "codex")
    expect(codex.map(\.referencePercent) == [50, 50, 50, nil], "Codex short, weekly, extra and unknown-duration windows")
    expect(codex.map { $0.bounds.height } == [10, 10, 10, 6], "standalone bar heights with and without a marker")
    expect(codex.map { $0.trackRect.minY } == [2, 2, 2, 0] && codex.allSatisfy { $0.trackRect.height == 6 },
           "the 6 pt track is centered in either height")
    expect(codex.map { $0.bounds.width } == [302, 302, 302, 302], "Codex single-column width")
    expect(codex[3].toolTip == "当前剩余 —", "missing actual uses a dash in the tooltip")
    for bar in codex {
        expect(bar.isAccessibilityElement() && bar.accessibilityLabel() == bar.toolTip,
               "VoiceOver reads the same summary as the tooltip")
    }

    let antigravity = bars(in: "agy")
    expect(antigravity.map(\.referencePercent) == [50, nil, 50], "Antigravity single and paired windows can show a reference")
    expect(antigravity.map { $0.bounds.width } == [147, 147, 302], "Antigravity paired and single columns keep their widths")
    let paired = antigravity.prefix(2)
    expect(paired.allSatisfy { $0.bounds.height == 10 }, "both columns reserve marker height")
    let trackCenters = paired.map { $0.convert($0.trackRect, to: popover.view).midY }
    expect(trackCenters[0] == trackCenters[1], "tracks align when only one column has a marker")
    let resetBaselines = paired.map { bar in
        let reset = (bar.superview as! NSStackView).arrangedSubviews.last as! NSTextField
        let offset = reset.lastBaselineOffsetFromBottom
        let y = reset.isFlipped ? reset.bounds.maxY - offset : reset.bounds.minY + offset
        return reset.convert(NSPoint(x: 0, y: y), to: popover.view).y
    }
    expect(resetBaselines[0] == resetBaselines[1], "reset labels share a baseline when only one column has a marker")
    let minimax = bars(in: "minimax")
    expect(minimax.map(\.referencePercent) == [25, 50], "MiniMax uses the supplied duration or a weekly fallback")
    expect(minimax.map(\.percent) == [70, 0], "exhausted MiniMax uses zero actual and unlimited has no bar")
    expect(minimax[1].toolTip == "当前剩余 0% · 匀速参考 50%（偏快 50%）", "exhausted MiniMax retains its reference")
    expect(bars(in: "deepseek").isEmpty, "DeepSeek is balance-only")

    clock = now.addingTimeInterval(60)
    popover.apply(snapshot)
    popover.testLayout()
    expect(bars(in: "codex").first?.referencePercent == reference(8_940),
           "rerendering one minute later uses the current time")
    clock = now.addingTimeInterval(9_000)
    popover.apply(snapshot)
    popover.testLayout()
    let expired = bars(in: "codex").first!
    expect(expired.referencePercent == nil && expired.bounds.height == 6 && expired.toolTip == "当前剩余 40%",
           "the bar returns to a single track at reset")
    expect(bars(in: "agy").prefix(2).allSatisfy { $0.bounds.height == 6 },
           "both columns collapse to track height when neither has a marker")

    for appearance in [NSAppearance.Name.aqua, .darkAqua] {
        let empty = PaceBitmap(percent: 0, appearance: appearance)
        let trackRows = (0..<20).filter { empty.pixel(100, $0).alphaComponent > 0 }
        expect(trackRows == Array(4..<16), "the centered track occupies exactly 6 pt at 2× in \(appearance.rawValue)")
        expect(empty.pixel(20, 10) == empty.pixel(274, 10), "a zero actual shows only the empty track")

        for (reference, columns) in [(0.0, 0..<7), (0.01, 0..<7), (50, 143..<151), (100, 287..<294)] {
            let marker = PaceBitmap(percent: 0, reference: reference, appearance: appearance)
            let center = (columns.lowerBound + columns.upperBound) / 2
            expect(marker.pixel(center, 0).alphaComponent > 0.5 && marker.pixel(center, 19).alphaComponent > 0.5,
                   "the marker reaches both ends of its 10 pt capsule at \(reference)% in \(appearance.rawValue)")
            expect(marker.peakContrast(against: empty, columns: columns) >= 2,
                   "the marker is visible on empty track at \(reference)% in \(appearance.rawValue)")
            expect((-2..<296).filter { !columns.contains($0) }.allSatisfy { x in
                (-2..<22).allSatisfy { marker.pixel(x, $0) == empty.pixel(x, $0) }
            } && (-2..<296).allSatisfy { x in
                [-2, -1, 20, 21].allSatisfy { marker.pixel(x, $0).alphaComponent == 0 }
            }, "the clamped marker leaves the empty track intact outside its capsule at \(reference)%")
        }

        for percent in [10.0, 30.0, 80.0] {
            let fill = PaceBitmap(percent: percent, appearance: appearance)
            let marker = PaceBitmap(percent: percent, reference: percent / 2, appearance: appearance)
            let center = Int((147 * percent / 100).rounded())
            let columns = (center - 4)..<(center + 4)
            expect(marker.peakContrast(against: fill, columns: columns) >= 2,
                   "the marker is visible on \(percent)% colored fill in \(appearance.rawValue)")
            let glassOnTrack = PaceBitmap(percent: 0, reference: percent / 2, appearance: appearance)
            expect(marker.pixel(center, 10) != glassOnTrack.pixel(center, 10), "the underlying fill tints the glass")
        }

        let edge = PaceBitmap(percent: 50, appearance: appearance)
        let marker = PaceBitmap(percent: 50, reference: 50, appearance: appearance)
        expect(marker.peakContrast(against: edge, columns: 143..<147) >= 2
               && marker.peakContrast(against: edge, columns: 147..<151) >= 2,
               "the marker remains visible on both sides of the fill boundary in \(appearance.rawValue)")
    }

    print("PASS: \(checks) quota pace checks")
}

private struct PaceBitmap {
    private let bitmap: NSBitmapImageRep

    init(percent: Double, reference: Double? = nil, appearance: NSAppearance.Name) {
        let bar = QuotaProgressBar(percent: percent, referencePercent: reference, reserveReferenceHeight: true)
        bar.frame.size = NSSize(width: 147, height: 10)
        // Draw at 2× with 1 pt of padding to detect bleeding past the view bounds.
        bitmap = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: 298, pixelsHigh: 24,
                                  bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
                                  colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
        let context = NSGraphicsContext(bitmapImageRep: bitmap)!.cgContext
        context.translateBy(x: 2, y: 22)
        context.scaleBy(x: 2, y: -2)
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = NSGraphicsContext(cgContext: context, flipped: true)
        NSAppearance(named: appearance)!.performAsCurrentDrawingAppearance { bar.draw(bar.bounds) }
        NSGraphicsContext.restoreGraphicsState()
    }

    func pixel(_ x: Int, _ y: Int) -> NSColor {
        bitmap.colorAt(x: x + 2, y: y + 2)!
    }

    func peakContrast(against base: PaceBitmap, columns: Range<Int>) -> CGFloat {
        var peak: CGFloat = 1
        for x in columns {
            for y in 7...12 where base.pixel(x, y).alphaComponent == 1 {
                peak = max(peak, contrast(pixel(x, y), base.pixel(x, y)))
            }
        }
        return peak
    }
}

private let paceJSON = #"""
{"schemaVersion":1,"cards":[
  {"id":"deepseek","status":"fresh","data":{"available":true,"balances":[{"currency":"CNY","total":"61.93","toppedUp":"59.63","granted":"2.30"}]}},
  {"id":"codex","status":"fresh","data":{"windows":[
    {"id":"short","durationSeconds":18000,"remainingPercent":40,"resetsAt":"2026-01-01T02:30:00Z"},
    {"id":"weekly","durationSeconds":604800,"remainingPercent":60,"resetsAt":"2026-01-04T12:00:00Z"},
    {"id":"extra","durationSeconds":3600,"remainingPercent":50,"resetsAt":"2026-01-01T00:30:00Z"},
    {"id":"unknown","resetsAt":"2026-01-01T01:00:00Z"}]}},
  {"id":"agy","status":"fresh","data":{"groups":[
    {"label":"双列","buckets":[
      {"id":"short","durationSeconds":18000,"remainingPercent":85,"resetsAt":"2026-01-01T02:30:00Z"},
      {"id":"weekly","remainingPercent":70,"resetsAt":"2026-01-04T12:00:00Z"}]},
    {"label":"单列","buckets":[
      {"id":"extra","durationSeconds":3600,"remainingPercent":42,"resetsAt":"2026-01-01T00:30:00Z"}]}]}},
  {"id":"minimax","status":"fresh","data":{"groups":[
    {"id":"text","kind":"text","available":true,"windows":[
      {"id":"weekly","durationSeconds":86400,"remainingPercent":70,"resetsAt":"2026-01-01T06:00:00Z","limitState":"limited"}]},
    {"id":"image","kind":"image","available":true,"windows":[
      {"id":"weekly","remainingPercent":30,"resetsAt":"2026-01-04T12:00:00Z","limitState":"exhausted"}]},
    {"id":"video","kind":"video","available":true,"windows":[
      {"id":"weekly","resetsAt":"2026-01-04T12:00:00Z","limitState":"unlimited"}]}]}}
]}
"""#
