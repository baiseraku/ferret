import Foundation

enum QuotaPace {
    static func referencePercent(durationSeconds: Int?, resetsAt: Date?, now: Date) -> Double? {
        guard let durationSeconds, durationSeconds > 0, let resetsAt else { return nil }
        let duration = Double(durationSeconds)
        let remaining = resetsAt.timeIntervalSince(now)
        guard remaining > 0, remaining <= duration + 60 else { return nil }
        return min(remaining / duration, 1) * 100
    }

    static func summary(actualRemaining: Double?, referenceRemaining: Double?) -> String {
        let actual = "当前剩余 \(QuotaFormatting.percent(actualRemaining))"
        guard let referenceRemaining else { return actual }
        let comparison = "\(actual) · 匀速参考 \(QuotaFormatting.percent(referenceRemaining))"
        guard let actualRemaining else { return comparison }
        let delta = actualRemaining - referenceRemaining
        if abs(delta) < 0.5 { return comparison + "（与匀速持平）" }
        let difference = QuotaFormatting.percent(abs(delta))
        return comparison + (delta > 0 ? "（富余 \(difference)）" : "（偏快 \(difference)）")
    }
}
