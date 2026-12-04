import Cocoa

// MARK: - 额度文案的纯格式化层：不含视图，方便单测直接断言。
enum QuotaFormatting {
    static func percent(_ value: Double?) -> String {
        guard let value, value.isFinite else { return "—" }
        let clamped = min(max(value, 0), 100)
        if abs(clamped.rounded() - clamped) < 0.05 { return "\(Int(clamped.rounded()))%" }
        return String(format: "%.1f%%", clamped)
    }

    static func duration(_ seconds: Int?) -> String {
        guard let seconds, seconds > 0 else { return "—" }
        if seconds % 604_800 == 0 {
            let value = seconds / 604_800
            return value == 1 ? "周" : "\(value) 周"
        }
        if seconds % 86_400 == 0 {
            let value = seconds / 86_400
            return value == 1 ? "1 天" : "\(value) 天"
        }
        if seconds % 3_600 == 0 {
            let value = seconds / 3_600
            return value == 1 ? "1 小时" : "\(value) 小时"
        }
        if seconds % 60 == 0 {
            let value = seconds / 60
            return value == 1 ? "1 分钟" : "\(value) 分钟"
        }
        return "\(seconds) 秒"
    }

    static func resetText(_ date: Date?, now: Date) -> String? {
        guard let date else { return nil }
        let interval = date.timeIntervalSince(now)
        if interval <= 0 { return "等待刷新" }
        if interval < 86_400 {
            let minutes = max(1, Int(ceil(interval / 60)))
            let hours = minutes / 60
            let remainder = minutes % 60
            if hours > 0 && remainder > 0 { return "\(hours) 小时 \(remainder) 分钟后重置" }
            if hours > 0 { return "\(hours) 小时后重置" }
            return "\(remainder) 分钟后重置"
        }
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "zh_CN")
        formatter.timeZone = .current
        let sameYear = Calendar.current.component(.year, from: date) == Calendar.current.component(.year, from: now)
        // 跨年改用紧凑数字日期：中文年月日写法实测 159 pt，放不进 Antigravity 的 147 pt 双列。
        formatter.dateFormat = sameYear ? "M月d日 HH:mm" : "yyyy/M/d HH:mm"
        return "\(formatter.string(from: date)) 重置"
    }

    static func amount(currency: String, raw: String) -> String {
        let value = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !value.isEmpty, Decimal(string: value, locale: Locale(identifier: "en_US_POSIX")) != nil else {
            return "—"
        }
        return currency.isEmpty ? value : "\(currency) \(value)"
    }

    static func timeText(_ date: Date?, now: Date) -> String? {
        guard let date else { return nil }
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "zh_CN")
        formatter.timeZone = .current
        let sameDay = Calendar.current.isDate(date, inSameDayAs: now)
        formatter.dateFormat = sameDay ? "HH:mm" : "M月d日 HH:mm"
        return formatter.string(from: date)
    }

    static func errorText(_ code: String?, card: QuotaCardID) -> String {
        switch code {
        case "missing_credentials", "unsupported_auth":
            if card == .minimax { return code == "missing_credentials" ? "未配置官方订阅 Key" : "需要官方订阅 Key" }
            return card == .codex ? "需要 ChatGPT 登录" : (card == .agy ? "未找到 agy" : "未配置官方 Key")
        case "non_official_config":
            return card == .minimax ? "请配置官方订阅地区和 Key" : "未配置官方 Key"
        case "missing_cli": return card == .agy ? "未找到 agy" : "未找到所需工具"
        case "auth_failed": return "凭据验证失败"
        case "timeout": return "读取超时"
        case "network": return "网络暂不可用"
        case "rate_limited": return "查询过于频繁"
        case "upstream", "invalid_response": return "暂时无法读取额度"
        case "local_read", "runner_failed": return "读取额度失败"
        default: return "读取额度失败"
        }
    }

    static func statusText(_ card: QuotaCard?) -> String {
        guard let card else { return "读取中…" }
        switch card.status {
        case .fresh:
            if card.id == .deepseek, card.deepSeek?.available == false { return "账户不可用" }
            return "可用"
        case .stale:
            return card.source == .codexSession ? "会话快照" : "上次读取"
        case .error:
            return errorText(card.errorCode, card: card.id)
        case .unavailable:
            return card.errorCode.map { errorText($0, card: card.id) } ?? "不可用"
        case .unknown:
            return "读取额度失败"
        }
    }

    static func statusColor(_ card: QuotaCard?) -> NSColor {
        guard let card else { return .tertiaryLabelColor }
        switch card.status {
        case .fresh:
            if card.id == .deepseek, card.deepSeek?.available == false { return Theme.menuOrange }
            return Theme.accent
        case .stale: return Theme.menuOrange
        case .error: return Theme.bad
        case .unavailable, .unknown: return .tertiaryLabelColor
        }
    }

    static func subscriptionLines(_ data: CodexData, now: Date) -> [String] {
        func dateText(_ date: Date) -> String {
            let formatter = DateFormatter()
            formatter.locale = Locale(identifier: "zh_CN")
            formatter.timeZone = .current
            let sameYear = Calendar.current.component(.year, from: date)
                == Calendar.current.component(.year, from: now)
            formatter.dateFormat = sameYear ? "M月d日" : "yyyy年M月d日"
            return formatter.string(from: date)
        }
        if let renew = data.subscriptionRenewsAt {
            if let expires = data.subscriptionExpiresAt,
               Calendar.current.isDate(expires, inSameDayAs: renew) {
                return ["套餐有效至 \(dateText(expires))（自动续费）"]
            }
            if let expires = data.subscriptionExpiresAt {
                return ["套餐有效至 \(dateText(expires))", "预计 \(dateText(renew)) 自动续费"]
            }
            return ["套餐有效至 \(dateText(renew)) · 预计续费"]
        }
        if let expires = data.subscriptionExpiresAt {
            let prefix = data.subscriptionFromToken == true ? "订阅快照有效至 " : "套餐有效至 "
            return [prefix + dateText(expires)]
        }
        return []
    }

    static func subscriptionText(_ data: CodexData, now: Date) -> String? {
        let lines = subscriptionLines(data, now: now)
        return lines.isEmpty ? nil : lines.joined(separator: " · ")
    }

    static func sampleText(_ card: QuotaCard?, now: Date) -> String? {
        guard let card, let sampled = card.sampledAt, let time = timeText(sampled, now: now) else { return nil }
        if card.source == .codexSession { return "上次读取 \(time)" }
        if card.fromCache == false && card.status == .fresh { return "采样于 \(time)" }
        if card.source == .minimaxTokenPlan && card.fromCache == true { return "上次读取 \(time)" }
        if card.status == .stale { return time }
        return "上次读取 \(time)"
    }
}
