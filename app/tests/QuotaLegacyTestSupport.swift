import Foundation

extension QuotaCard {
    var deepSeek: DeepSeekData? { legacy?.deepSeek }
    var codex: CodexData? { legacy?.codex }
    var antigravity: AntigravityData? { legacy?.antigravity }
    var minimax: MiniMaxData? { legacy?.minimax }
}

extension QuotaFormatting {
    static func subscriptionLines(_ data: CodexData, now: Date) -> [String] {
        subscriptionLines(data.subscription, now: now)
    }

    static func subscriptionText(_ data: CodexData, now: Date) -> String? {
        subscriptionText(data.subscription, now: now)
    }
}

func legacyQuotaError(_ code: String?, id: String) -> String {
    LegacyQuotaCard.errorMessage(code, id: id) ?? QuotaFormatting.errorText(code)
}

enum MiniMaxCountLayout {
    static func lines(_ window: MiniMaxWindow) -> [String]? {
        QuotaCountLayout.lines(remaining: window.remainingCount, total: window.totalCount, unit: "额度单位")
    }

    static func tooltip(_ window: MiniMaxWindow) -> String? {
        QuotaCountLayout.tooltip(remaining: window.remainingCount, total: window.totalCount, unit: "额度单位")
    }
}
