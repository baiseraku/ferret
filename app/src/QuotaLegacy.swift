import Foundation

struct DeepSeekBalance: Decodable {
    let currency: String
    let total: String
    let toppedUp: String
    let granted: String

    enum CodingKeys: String, CodingKey { case currency, total, toppedUp, granted }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        let fromCache = decoder.userInfo[.quotaFromCache] as? Bool == true
        let rawCurrency = try c.decode(String.self, forKey: .currency)
        let rawTotal = try c.decode(String.self, forKey: .total)
        let rawTopped = try c.decode(String.self, forKey: .toppedUp)
        let rawGranted = try c.decode(String.self, forKey: .granted)
        if fromCache {
            guard ["CNY", "USD"].contains(rawCurrency),
                  let safeCurrency = QuotaCacheSanitizer.currency(rawCurrency),
                  let safeTotal = QuotaCacheSanitizer.amount(rawTotal),
                  let safeTopped = QuotaCacheSanitizer.amount(rawTopped),
                  let safeGranted = QuotaCacheSanitizer.amount(rawGranted) else {
                throw DecodingError.dataCorruptedError(forKey: .total, in: c,
                                                       debugDescription: "额度金额无效")
            }
            currency = safeCurrency; total = safeTotal; toppedUp = safeTopped; granted = safeGranted
        } else {
            currency = rawCurrency; total = rawTotal; toppedUp = rawTopped; granted = rawGranted
        }
    }
}

struct DeepSeekData: Decodable {
    let available: Bool
    let balances: [DeepSeekBalance]

    enum CodingKeys: String, CodingKey { case available, balances }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        available = try c.decode(Bool.self, forKey: .available)
        balances = try c.decode([DeepSeekBalance].self, forKey: .balances)
    }
}

struct LegacyQuotaWindow: Decodable {
    let id: String
    let label: String?
    let durationSeconds: Int?
    let remainingPercent: Double?
    let resetsAt: Date?

    enum CodingKeys: String, CodingKey { case id, label, durationSeconds, remainingPercent, resetsAt }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        let fromCache = decoder.userInfo[.quotaFromCache] as? Bool == true
        id = try c.decodeIfPresent(String.self, forKey: .id) ?? ""
        let rawLabel = try c.decodeIfPresent(String.self, forKey: .label)
        var duration = try c.decodeIfPresent(Int.self, forKey: .durationSeconds)
        var remaining = try c.decodeIfPresent(Double.self, forKey: .remainingPercent)
        if fromCache {
            if let value = duration, value <= 0 { duration = nil }
            if let value = remaining, !value.isFinite || value < 0 || value > 100 { remaining = nil }
            label = QuotaCacheSanitizer.legacyWindowLabel(duration: duration)
        } else {
            label = rawLabel
        }
        durationSeconds = duration
        remainingPercent = remaining
        resetsAt = QuotaDate.parse(try c.decodeIfPresent(String.self, forKey: .resetsAt))
    }
}

struct CodexData: Decodable {
    let plan: String?
    let windows: [LegacyQuotaWindow]
    let sessionAccountVerified: Bool?
    let subscriptionExpiresAt: Date?
    let subscriptionRenewsAt: Date?
    let subscriptionFromToken: Bool?

    enum CodingKeys: String, CodingKey {
        case plan, windows, sessionAccountVerified
        case subscriptionExpiresAt, subscriptionRenewsAt, subscriptionFromToken
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        let fromCache = decoder.userInfo[.quotaFromCache] as? Bool == true
        let rawPlan = try c.decodeIfPresent(String.self, forKey: .plan)
        plan = fromCache ? QuotaCacheSanitizer.plan(rawPlan) : rawPlan
        windows = try c.decode([LegacyQuotaWindow].self, forKey: .windows)
        sessionAccountVerified = try c.decodeIfPresent(Bool.self, forKey: .sessionAccountVerified)
        func date(_ key: CodingKeys) throws -> Date? {
            guard let raw = try c.decodeIfPresent(String.self, forKey: key) else { return nil }
            guard let value = QuotaCacheSanitizer.strictUTCSeconds(raw) else {
                throw DecodingError.dataCorruptedError(forKey: key, in: c,
                                                       debugDescription: "订阅时间不是严格 UTC 秒")
            }
            return value
        }
        subscriptionExpiresAt = try date(.subscriptionExpiresAt)
        subscriptionRenewsAt = try date(.subscriptionRenewsAt)
        subscriptionFromToken = try c.decodeIfPresent(Bool.self, forKey: .subscriptionFromToken)
    }
}

struct AntigravityGroup: Decodable {
    let id: String?
    let label: String
    let buckets: [LegacyQuotaWindow]

    enum CodingKeys: String, CodingKey { case id, label, buckets }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        let fromCache = decoder.userInfo[.quotaFromCache] as? Bool == true
        id = try c.decodeIfPresent(String.self, forKey: .id)
        let rawLabel = try c.decodeIfPresent(String.self, forKey: .label)
        label = fromCache ? (QuotaCacheSanitizer.legacyGroupLabel(rawLabel) ?? "") : (rawLabel ?? "")
        buckets = try c.decode([LegacyQuotaWindow].self, forKey: .buckets)
    }
}

struct AntigravityData: Decodable {
    let groups: [AntigravityGroup]

    enum CodingKeys: String, CodingKey { case groups }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        groups = try c.decode([AntigravityGroup].self, forKey: .groups)
    }
}


struct LegacyQuotaCard {
    let id: String
    let source: String?
    let error: String?
    let deepSeek: DeepSeekData?
    let codex: CodexData?
    let antigravity: AntigravityData?
    let minimax: MiniMaxData?

    private static let titles = [
        "deepseek": "DeepSeek", "codex": "Codex", "agy": "Antigravity", "minimax": "MiniMax",
    ]

    init(id: String, source: String?, error: String?,
         data: KeyedDecodingContainer<QuotaCard.CodingKeys>) throws {
        guard Self.titles[id] != nil else {
            throw DecodingError.dataCorruptedError(forKey: .id, in: data, debugDescription: "未知旧版额度卡片")
        }
        self.id = id
        self.source = source
        self.error = error
        deepSeek = id == "deepseek" ? try data.decodeIfPresent(DeepSeekData.self, forKey: .data) : nil
        codex = id == "codex" ? try data.decodeIfPresent(CodexData.self, forKey: .data) : nil
        antigravity = id == "agy" ? try data.decodeIfPresent(AntigravityData.self, forKey: .data) : nil
        minimax = id == "minimax" ? try data.decodeIfPresent(MiniMaxData.self, forKey: .data) : nil
    }

    var title: String { Self.titles[id] ?? id }
    var agentId: String { ["deepseek": "dsh", "agy": "antigravity"][id] ?? id }
    var requireLiveVerification: Bool { id == "minimax" }
    var emptyMessage: String {
        if id == "deepseek" { return "暂无余额数据" }
        if id == "minimax", minimax != nil { return "暂无周额度" }
        return "暂无额度数据"
    }

    var statusText: String? { source == "codexSession" ? "会话快照" : nil }
    var errorPrefix: String? { source == "codexSession" ? "实时查询失败" : nil }

    var sampleStyle: QuotaCard.SampleStyle {
        switch source {
        case "codexSession": return .previous
        case "minimaxTokenPlan": return .previousWhenCached
        default: return .standard
        }
    }

    var errorMessage: String? { Self.errorMessage(error, id: id) }

    static func errorMessage(_ code: String?, id: String) -> String? {
        switch (id, code) {
        case ("minimax", "missing_credentials"): return "未配置官方订阅 Key"
        case ("minimax", "unsupported_auth"): return "需要官方订阅 Key"
        case ("minimax", "non_official_config"): return "请配置官方订阅地区和 Key"
        case ("codex", "missing_credentials"), ("codex", "unsupported_auth"): return "需要 ChatGPT 登录"
        case ("agy", "missing_cli"), ("agy", "missing_credentials"), ("agy", "unsupported_auth"): return "未找到 agy"
        case ("deepseek", "missing_credentials"), ("deepseek", "unsupported_auth"), (_, "non_official_config"):
            return "未配置官方 Key"
        default: return nil
        }
    }

    var payload: QuotaPayload? {
        if let deepSeek {
            return QuotaPayload(accountAvailable: deepSeek.available, balances: deepSeek.balances.map {
                QuotaBalance(currency: $0.currency, total: $0.total, details: [
                    QuotaBalanceDetail(label: "充值", value: $0.toppedUp),
                    QuotaBalanceDetail(label: "赠金", value: $0.granted),
                ].filter { !$0.value.isEmpty })
            })
        }
        if let codex {
            var notices: [QuotaNotice] = []
            if codex.sessionAccountVerified == false {
                notices.append(QuotaNotice(text: "账号未核验", tone: .warning))
            }
            if let error, let errorPrefix {
                let message = errorMessage ?? QuotaFormatting.errorText(error)
                notices.append(QuotaNotice(text: "\(errorPrefix)：\(message)", tone: .normal))
            }
            return QuotaPayload(subscription: codex.subscription, notices: notices, windowGroups: [
                QuotaWindowGroup(id: "default", label: nil, layout: .stack, windows: codex.windows.map(\.unified)),
            ])
        }
        if let antigravity {
            return QuotaPayload(windowGroups: antigravity.groups.enumerated().map { index, group in
                QuotaWindowGroup(id: group.id ?? "group-\(index + 1)",
                                 label: group.label.isEmpty ? "模型组 \(index + 1)" : group.label,
                                 layout: .columns, windows: group.buckets.map(\.unified))
            })
        }
        return minimax.map(MiniMaxPresentation.payload)
    }
}

extension CodexData {
    var subscription: QuotaSubscription {
        QuotaSubscription(expiresAt: subscriptionExpiresAt, renewsAt: subscriptionRenewsAt,
                          fromToken: subscriptionFromToken)
    }
}

private extension LegacyQuotaWindow {
    var unified: QuotaWindow {
        QuotaWindow(id: id, kind: .init(duration: durationSeconds), label: label, durationSeconds: durationSeconds,
                    remainingPercent: remainingPercent, resetsAt: resetsAt)
    }
}
