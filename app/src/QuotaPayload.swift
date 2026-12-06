import Foundation

struct QuotaBalanceDetail: Decodable {
    let label: String
    let value: String

    var isSafe: Bool {
        QuotaCacheSanitizer.text(label) != nil && QuotaCacheSanitizer.amount(value) != nil
    }
}

struct QuotaBalance: Decodable {
    let currency: String
    let total: String
    let details: [QuotaBalanceDetail]

    private enum CodingKeys: String, CodingKey { case currency, total, details }

    init(currency: String, total: String, details: [QuotaBalanceDetail]) {
        self.currency = currency
        self.total = total
        self.details = details
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        currency = try c.decode(String.self, forKey: .currency)
        total = try c.decode(String.self, forKey: .total)
        details = try c.decodeIfPresent([QuotaBalanceDetail].self, forKey: .details) ?? []
        guard QuotaCacheSanitizer.currency(currency) != nil, QuotaCacheSanitizer.amount(total) != nil,
              details.count <= 64, details.allSatisfy(\.isSafe) else {
            throw QuotaCacheSanitizer.corrupt(decoder)
        }
    }
}

struct QuotaSubscription: Decodable {
    let expiresAt: Date?
    let renewsAt: Date?
    let fromToken: Bool?

    private enum CodingKeys: String, CodingKey { case expiresAt, renewsAt, fromToken }

    init(expiresAt: Date?, renewsAt: Date?, fromToken: Bool?) {
        self.expiresAt = expiresAt
        self.renewsAt = renewsAt
        self.fromToken = fromToken
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        func date(_ key: CodingKeys) throws -> Date? {
            guard let raw = try c.decodeIfPresent(String.self, forKey: key) else { return nil }
            guard let date = QuotaCacheSanitizer.strictUTCSeconds(raw) else {
                throw QuotaCacheSanitizer.corrupt(decoder)
            }
            return date
        }
        expiresAt = try date(.expiresAt)
        renewsAt = try date(.renewsAt)
        fromToken = try c.decodeIfPresent(Bool.self, forKey: .fromToken)
    }
}

struct QuotaNotice: Decodable {
    enum Tone: String, Decodable { case muted, warning, normal }

    let text: String
    let tone: Tone

    private enum CodingKeys: String, CodingKey { case text, tone }

    init(text: String, tone: Tone) {
        self.text = text
        self.tone = tone
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        let raw = try c.decode(String.self, forKey: .text)
        guard let safe = QuotaCacheSanitizer.text(raw) else { throw QuotaCacheSanitizer.corrupt(decoder) }
        text = safe
        tone = try c.decodeIfPresent(Tone.self, forKey: .tone) ?? .normal
    }
}

struct QuotaWindow: Decodable {
    enum Kind: String, Decodable {
        case fiveHours = "5h"
        case daily, weekly, monthly, custom

        init(duration: Int?) {
            switch duration {
            case 18_000: self = .fiveHours
            case 86_400: self = .daily
            case 604_800: self = .weekly
            case 2_592_000: self = .monthly
            default: self = .custom
            }
        }

        var defaultDuration: Int? {
            switch self {
            case .fiveHours: return 18_000
            case .daily: return 86_400
            case .weekly: return 604_800
            case .monthly: return 2_592_000
            case .custom: return nil
            }
        }
    }

    enum Limit: String, Decodable { case limited, exhausted, unlimited, unknown }

    let id: String
    let kind: Kind
    let label: String?
    let durationSeconds: Int?
    let remainingPercent: Double?
    let resetsAt: Date?
    let limitState: Limit
    let remainingCount: Int?
    let totalCount: Int?
    let countUnit: String?
    let statusText: String?
    let notes: [String]
    let showDuration: Bool

    private enum CodingKeys: String, CodingKey {
        case id, kind, label, durationSeconds, remainingPercent, resetsAt, limitState
        case remainingCount, totalCount, countUnit, statusText, notes, showDuration
    }

    init(id: String, kind: Kind, label: String?, durationSeconds: Int?, remainingPercent: Double?,
         resetsAt: Date?, limitState: Limit = .limited, remainingCount: Int? = nil,
         totalCount: Int? = nil, countUnit: String? = nil, statusText: String? = nil,
         notes: [String] = [], showDuration: Bool = true) {
        self.id = id
        self.kind = kind
        self.label = label
        self.durationSeconds = durationSeconds
        self.remainingPercent = remainingPercent
        self.resetsAt = resetsAt
        self.limitState = limitState
        self.remainingCount = remainingCount
        self.totalCount = totalCount
        self.countUnit = countUnit
        self.statusText = statusText
        self.notes = notes
        self.showDuration = showDuration
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        guard let safeID = QuotaCacheSanitizer.identifier(try c.decode(String.self, forKey: .id)) else {
            throw QuotaCacheSanitizer.corrupt(decoder)
        }
        id = safeID
        durationSeconds = try c.decodeIfPresent(Int.self, forKey: .durationSeconds)
        kind = try c.decodeIfPresent(Kind.self, forKey: .kind) ?? Kind(duration: durationSeconds)
        remainingPercent = try c.decodeIfPresent(Double.self, forKey: .remainingPercent)
        remainingCount = try c.decodeIfPresent(Int.self, forKey: .remainingCount)
        totalCount = try c.decodeIfPresent(Int.self, forKey: .totalCount)
        if let raw = try c.decodeIfPresent(String.self, forKey: .resetsAt) {
            guard let date = QuotaCacheSanitizer.strictUTCSeconds(raw) else {
                throw QuotaCacheSanitizer.corrupt(decoder)
            }
            resetsAt = date
        } else { resetsAt = nil }
        limitState = try c.decodeIfPresent(Limit.self, forKey: .limitState) ?? .limited
        func text(_ key: CodingKeys) throws -> String? {
            QuotaCacheSanitizer.text(try c.decodeIfPresent(String.self, forKey: key))
        }
        label = try text(.label)
        countUnit = try text(.countUnit)
        statusText = try text(.statusText)
        let rawNotes = try c.decodeIfPresent([String].self, forKey: .notes) ?? []
        notes = rawNotes.compactMap(QuotaCacheSanitizer.text)
        showDuration = try c.decodeIfPresent(Bool.self, forKey: .showDuration) ?? true
        guard rawNotes.count == notes.count, notes.count <= 64,
              durationSeconds.map({ (1...9_007_199_254_740_991).contains($0) }) ?? true,
              remainingPercent.map(QuotaCacheSanitizer.isValidPercent) ?? true,
              QuotaCacheSanitizer.isValidCountPair(remainingCount, totalCount) else {
            throw QuotaCacheSanitizer.corrupt(decoder)
        }
    }
}

struct QuotaWindowGroup: Decodable {
    enum Layout: String, Decodable { case stack, columns }

    let id: String
    let label: String?
    let layout: Layout
    let windows: [QuotaWindow]

    private enum CodingKeys: String, CodingKey { case id, label, layout, windows }

    init(id: String, label: String?, layout: Layout, windows: [QuotaWindow]) {
        self.id = id
        self.label = label
        self.layout = layout
        self.windows = windows
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        guard let safeID = QuotaCacheSanitizer.identifier(try c.decode(String.self, forKey: .id)) else {
            throw QuotaCacheSanitizer.corrupt(decoder)
        }
        id = safeID
        label = QuotaCacheSanitizer.text(try c.decodeIfPresent(String.self, forKey: .label))
        layout = try c.decodeIfPresent(Layout.self, forKey: .layout) ?? .stack
        windows = try c.decodeIfPresent([QuotaWindow].self, forKey: .windows) ?? []
        guard windows.count <= 64, Set(windows.map(\.id)).count == windows.count else {
            throw QuotaCacheSanitizer.corrupt(decoder)
        }
    }
}

struct QuotaPayload: Decodable {
    var accountAvailable: Bool?
    var balances: [QuotaBalance] = []
    var subscription: QuotaSubscription?
    var notices: [QuotaNotice] = []
    var windowGroups: [QuotaWindowGroup] = []

    private enum CodingKeys: String, CodingKey { case accountAvailable, balances, subscription, notices, windowGroups }

    init(accountAvailable: Bool? = nil, balances: [QuotaBalance] = [],
         subscription: QuotaSubscription? = nil, notices: [QuotaNotice] = [],
         windowGroups: [QuotaWindowGroup] = []) {
        self.accountAvailable = accountAvailable
        self.balances = balances
        self.subscription = subscription
        self.notices = notices
        self.windowGroups = windowGroups
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        accountAvailable = try c.decodeIfPresent(Bool.self, forKey: .accountAvailable)
        balances = try c.decodeIfPresent([QuotaBalance].self, forKey: .balances) ?? []
        subscription = try c.decodeIfPresent(QuotaSubscription.self, forKey: .subscription)
        notices = try c.decodeIfPresent([QuotaNotice].self, forKey: .notices) ?? []
        windowGroups = try c.decodeIfPresent([QuotaWindowGroup].self, forKey: .windowGroups) ?? []
        guard balances.count <= 64, notices.count <= 64, windowGroups.count <= 64,
              Set(windowGroups.map(\.id)).count == windowGroups.count else {
            throw QuotaCacheSanitizer.corrupt(decoder)
        }
    }
}
