import Foundation

extension CodingUserInfoKey {
    static let quotaFromCache = CodingUserInfoKey(rawValue: "local.ferret.quota.fromCache")!
}

enum QuotaCacheSanitizer {
    static let errorCodes: Set<String> = [
        "missing_credentials", "unsupported_auth", "non_official_config", "missing_cli",
        "auth_failed", "timeout", "network", "rate_limited", "upstream",
        "invalid_response", "local_read", "runner_failed",
    ]
    static let plans: Set<String> = ["free", "plus", "pro", "team", "business", "enterprise", "edu"]

    static func errorCode(_ raw: String?) -> String? {
        guard let raw, errorCodes.contains(raw) else { return nil }
        return raw
    }

    static func plan(_ raw: String?) -> String? {
        guard let raw else { return nil }
        let value = raw.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        return plans.contains(value) ? value : nil
    }

    static func legacyWindowLabel(duration: Int?) -> String? {
        switch duration {
        case 18_000: return "5 小时"
        case 604_800: return "周"
        default: return nil
        }
    }

    static func legacyGroupLabel(_ raw: String?) -> String? {
        let value = (raw ?? "").lowercased()
        if value.contains("gemini") { return "Gemini" }
        if value.contains("claude") || value.contains("gpt") { return "Claude/GPT" }
        return nil
    }

    static func currency(_ raw: String?) -> String? {
        guard let raw, raw.utf8.count == 3,
              raw.utf8.allSatisfy({ (65...90).contains($0) }) else { return nil }
        return raw
    }

    static func isValidPercent(_ value: Double) -> Bool {
        value.isFinite && value >= 0 && value <= 100
    }

    static func isValidCountPair(_ remaining: Int?, _ total: Int?) -> Bool {
        if remaining == nil && total == nil { return true }
        guard let remaining, let total else { return false }
        let limit = 9_007_199_254_740_991
        return remaining >= 0 && total > 0 && remaining <= total && total <= limit
    }

    static func strictUTCSeconds(_ raw: String) -> Date? {
        guard raw.utf8.count == 20,
              raw.range(of: #"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$"#,
                        options: .regularExpression) != nil else { return nil }
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.timeZone = TimeZone(secondsFromGMT: 0)
        formatter.dateFormat = "yyyy-MM-dd'T'HH:mm:ss'Z'"
        formatter.isLenient = false
        guard let date = formatter.date(from: raw), formatter.string(from: date) == raw else { return nil }
        return date
    }

    static func amount(_ raw: String?) -> String? {
        guard let raw, raw.utf8.count <= 38,
              raw.range(of: #"\A[0-9]+(?:\.[0-9]+)?\z"#, options: .regularExpression) != nil else { return nil }
        return raw
    }

    static func identifier(_ raw: String?) -> String? {
        guard let raw, raw.range(of: #"\A[A-Za-z0-9][A-Za-z0-9_-]{0,63}\z"#,
                                 options: .regularExpression) != nil, !containsToken(raw) else { return nil }
        return raw
    }

    static func text(_ raw: String?) -> String? {
        guard let raw, !raw.trimmingCharacters(in: .whitespaces).isEmpty,
              raw.range(of: #"\A[A-Za-z0-9\u3400-\u9fff ＋（）·×+()./%：:,_-]{1,120}\z"#,
                        options: .regularExpression) != nil, !containsToken(raw) else { return nil }
        return raw
    }

    private static func containsToken(_ text: String) -> Bool {
        text.range(of: #"(?:\b(?:sk[-_]|eyJ|Bearer\b)|[A-Za-z0-9_-]{25}|://)"#,
                   options: [.regularExpression, .caseInsensitive]) != nil
    }

    static func corrupt(_ decoder: Decoder) -> DecodingError {
        .dataCorrupted(.init(codingPath: decoder.codingPath, debugDescription: "额度数据无效"))
    }
}
