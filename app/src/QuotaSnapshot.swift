import Foundation

enum QuotaStatus: String, Decodable {
    case fresh, stale, error, unavailable, unknown
}

struct QuotaCard: Decodable {
    enum SampleStyle: String, Decodable { case standard, previous, previousWhenCached }

    let id: String
    let agentId: String
    let title: String
    let plan: String?
    let status: QuotaStatus
    let source: String?
    let credentialSource: String?
    let sampledAt: Date?
    let checkedAt: Date?
    let errorCode: String?
    let errorMessage: String?
    let fromCache: Bool?
    let emptyMessage: String
    let requireLiveVerification: Bool
    let payload: QuotaPayload?
    let statusText: String?
    let errorPrefix: String?
    let sampleStyle: SampleStyle
    let legacy: LegacyQuotaCard?

    enum CodingKeys: String, CodingKey {
        case id, agentId, title, plan, status, source, credentialSource, sampledAt, checkedAt
        case errorCode, errorMessage, fromCache, emptyMessage, requireLiveVerification, payload
        case statusText, errorPrefix, sampleStyle, data
    }

    init(from decoder: Decoder) throws {
        try self.init(from: decoder, legacyVersion: false)
    }

    init(from decoder: Decoder, legacyVersion: Bool) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        guard let safeID = QuotaCacheSanitizer.identifier(try c.decode(String.self, forKey: .id)) else {
            throw QuotaCacheSanitizer.corrupt(decoder)
        }
        id = safeID
        status = (try? c.decode(QuotaStatus.self, forKey: .status)) ?? .unknown
        source = QuotaCacheSanitizer.identifier(try? c.decode(String.self, forKey: .source))
        credentialSource = QuotaCacheSanitizer.identifier(try? c.decode(String.self, forKey: .credentialSource))
        let cached = decoder.userInfo[.quotaFromCache] as? Bool == true
        sampledAt = QuotaDate.parse(try? c.decode(String.self, forKey: .sampledAt))
        checkedAt = QuotaDate.parse(try? c.decode(String.self, forKey: .checkedAt))
        let rawError = try? c.decode(String.self, forKey: .errorCode)
        errorCode = legacyVersion && cached ? QuotaCacheSanitizer.errorCode(rawError)
            : (QuotaCacheSanitizer.identifier(rawError) ?? (legacyVersion && rawError != nil ? "runner_failed" : nil))
        fromCache = cached ? true : (try? c.decode(Bool.self, forKey: .fromCache))

        if legacyVersion {
            let value = try LegacyQuotaCard(id: id, source: source, error: errorCode, data: c)
            legacy = value
            agentId = value.agentId
            title = value.title
            plan = value.codex?.plan
            payload = value.payload
            emptyMessage = value.emptyMessage
            requireLiveVerification = value.requireLiveVerification
            errorMessage = value.errorMessage
            statusText = value.statusText
            errorPrefix = value.errorPrefix
            sampleStyle = value.sampleStyle
        } else {
            legacy = nil
            agentId = QuotaCacheSanitizer.identifier(try? c.decode(String.self, forKey: .agentId)) ?? id
            func text(_ key: CodingKeys) -> String? {
                QuotaCacheSanitizer.text(try? c.decode(String.self, forKey: key))
            }
            title = text(.title) ?? id
            plan = text(.plan)
            emptyMessage = text(.emptyMessage) ?? "暂无额度数据"
            let verificationRequested = try c.decodeIfPresent(Bool.self, forKey: .requireLiveVerification) ?? false
            // 磁盘快照可以要求核验，但不能解除 MiniMax 已有的核验要求。
            requireLiveVerification = verificationRequested || (cached && id == "minimax")
            errorMessage = text(.errorMessage)
            statusText = text(.statusText)
            errorPrefix = text(.errorPrefix)
            sampleStyle = (try? c.decode(SampleStyle.self, forKey: .sampleStyle)) ?? .standard
            payload = try c.decodeIfPresent(QuotaPayload.self, forKey: .payload)
            if payload != nil, status == .unavailable || status == .error {
                throw QuotaCacheSanitizer.corrupt(decoder)
            }
        }
    }
}

struct QuotaSnapshot: Decodable {
    private static let diskCardLimit = 32

    let schemaVersion: Int
    let generatedAt: Date?
    let cards: [QuotaCard]

    private enum CodingKeys: String, CodingKey { case schemaVersion, generatedAt, cards }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        let version = try c.decodeIfPresent(Int.self, forKey: .schemaVersion) ?? 0
        schemaVersion = version
        generatedAt = QuotaDate.parse(try c.decodeIfPresent(String.self, forKey: .generatedAt))
        guard version == 1 || version == 2, c.contains(.cards), try !c.decodeNil(forKey: .cards) else {
            cards = []
            return
        }
        var entries = try c.nestedUnkeyedContainer(forKey: .cards)
        let diskCache = decoder.userInfo[.quotaFromCache] as? Bool == true
        if diskCache, let count = entries.count, count > Self.diskCardLimit {
            throw DecodingError.dataCorruptedError(forKey: .cards, in: c, debugDescription: "额度缓存卡片超出上限")
        }
        var decoded: [QuotaCard] = []
        var ids = Set<String>()
        while !entries.isAtEnd {
            let entry = try entries.superDecoder()
            if let card = try? QuotaCard(from: entry, legacyVersion: version == 1), ids.insert(card.id).inserted {
                decoded.append(card)
            }
        }
        cards = decoded
    }

    var isSupported: Bool { schemaVersion == 1 || schemaVersion == 2 }

    func card(_ id: String) -> QuotaCard? { cards.first { $0.id == id } }
}

enum QuotaDate {
    static func parse(_ raw: String?) -> Date? {
        guard let raw, !raw.isEmpty else { return nil }
        let formatter = ISO8601DateFormatter()
        formatter.formatOptions = [.withInternetDateTime]
        if let date = formatter.date(from: raw) { return date }
        formatter.formatOptions.insert(.withFractionalSeconds)
        return formatter.date(from: raw)
    }
}
