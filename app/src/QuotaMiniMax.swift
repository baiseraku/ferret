import Foundation

enum MiniMaxGroupKind: String, Decodable {
    case text, image, speech, video, other

    init(from decoder: Decoder) throws {
        let raw = try decoder.singleValueContainer().decode(String.self)
        self = MiniMaxGroupKind(rawValue: raw) ?? .other
    }

    var label: String {
        switch self {
        case .text: return "文本"
        case .image: return "图像"
        case .speech: return "语音"
        case .video: return "视频"
        case .other: return "其他"
        }
    }
}

enum MiniMaxLimitState: String, Decodable {
    case limited, exhausted, unlimited, unknown

    init(from decoder: Decoder) throws {
        let raw = try decoder.singleValueContainer().decode(String.self)
        self = MiniMaxLimitState(rawValue: raw) ?? .unknown
    }
}

struct MiniMaxWindow: Decodable {
    let id: String
    let durationSeconds: Int?
    let remainingPercent: Double?
    let remainingCount: Int?
    let totalCount: Int?
    let resetsAt: Date?
    let limitState: MiniMaxLimitState
    let boostPermille: Int?

    enum CodingKeys: String, CodingKey {
        case id, durationSeconds, remainingPercent, remainingCount, totalCount
        case resetsAt, limitState, boostPermille
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(String.self, forKey: .id)
        guard ["interval", "weekly"].contains(id) else {
            throw DecodingError.dataCorruptedError(forKey: .id, in: c, debugDescription: "未知窗口")
        }
        durationSeconds = try c.decodeIfPresent(Int.self, forKey: .durationSeconds)
        if let value = durationSeconds, value <= 0 {
            throw DecodingError.dataCorruptedError(forKey: .durationSeconds, in: c, debugDescription: "窗口时长无效")
        }
        remainingPercent = try c.decodeIfPresent(Double.self, forKey: .remainingPercent)
        if let value = remainingPercent, !QuotaCacheSanitizer.isValidPercent(value) {
            throw DecodingError.dataCorruptedError(forKey: .remainingPercent, in: c, debugDescription: "百分比无效")
        }
        remainingCount = try c.decodeIfPresent(Int.self, forKey: .remainingCount)
        totalCount = try c.decodeIfPresent(Int.self, forKey: .totalCount)
        guard QuotaCacheSanitizer.isValidCountPair(remainingCount, totalCount) else {
            throw DecodingError.dataCorruptedError(forKey: .totalCount, in: c, debugDescription: "计数无效")
        }
        if let raw = try c.decodeIfPresent(String.self, forKey: .resetsAt) {
            guard let date = QuotaDate.parse(raw), Calendar.current.component(.year, from: date) >= 2000 else {
                throw DecodingError.dataCorruptedError(forKey: .resetsAt, in: c, debugDescription: "重置时间无效")
            }
            resetsAt = date
        } else {
            resetsAt = nil
        }
        if let raw = try c.decodeIfPresent(String.self, forKey: .limitState) {
            limitState = MiniMaxLimitState(rawValue: raw) ?? .unknown
        } else {
            limitState = .unknown
        }
        boostPermille = try c.decodeIfPresent(Int.self, forKey: .boostPermille)
        if let boost = boostPermille {
            guard id == "weekly", boost > 0 else {
                throw DecodingError.dataCorruptedError(forKey: .boostPermille, in: c, debugDescription: "倍率无效")
            }
        }
    }
}

struct MiniMaxGroup: Decodable {
    let id: String
    let kind: MiniMaxGroupKind
    let available: Bool
    let windows: [MiniMaxWindow]

    enum CodingKeys: String, CodingKey { case id, kind, available, windows }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(String.self, forKey: .id)
        guard !id.isEmpty else {
            throw DecodingError.dataCorruptedError(forKey: .id, in: c, debugDescription: "组标识为空")
        }
        if let raw = try c.decodeIfPresent(String.self, forKey: .kind) {
            kind = MiniMaxGroupKind(rawValue: raw) ?? .other
        } else {
            kind = .other
        }
        available = try c.decode(Bool.self, forKey: .available)
        windows = try c.decodeIfPresent([MiniMaxWindow].self, forKey: .windows) ?? []
        guard windows.count <= 2, Set(windows.map(\.id)).count == windows.count else {
            throw DecodingError.dataCorruptedError(forKey: .windows, in: c, debugDescription: "窗口数量或标识重复")
        }
    }
}

struct MiniMaxData: Decodable {
    let groups: [MiniMaxGroup]

    enum CodingKeys: String, CodingKey { case groups }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        groups = try c.decode([MiniMaxGroup].self, forKey: .groups)
        guard !groups.isEmpty, groups.count <= 32,
              Set(groups.map(\.id)).count == groups.count else {
            throw DecodingError.dataCorruptedError(forKey: .groups, in: c, debugDescription: "分组数量或标识无效")
        }
    }
}

enum MiniMaxPresentation {
    struct WindowRow {
        let groupLabel: String
        let window: MiniMaxWindow
        var shared: Bool
    }

    static func groupLabel(_ group: MiniMaxGroup) -> String {
        group.kind.label
    }

    static func missingGroupLabels(_ data: MiniMaxData) -> [String] {
        data.groups.filter { !$0.available }.map { $0.kind.label }
    }

    static func rows(_ data: MiniMaxData) -> [WindowRow] {
        var rows: [WindowRow] = []
        var firstWeekly: [String: Int] = [:]
        for group in data.groups where group.available {
            for window in group.windows {
                let key = fingerprint(window)
                if window.id == "weekly", let index = firstWeekly[key] {
                    rows[index].shared = true
                    continue
                }
                let row = WindowRow(groupLabel: groupLabel(group), window: window, shared: false)
                if window.id == "weekly" { firstWeekly[key] = rows.count }
                rows.append(row)
            }
        }
        return rows
    }

    static func fingerprint(_ window: MiniMaxWindow) -> String {
        [window.id, String(window.durationSeconds ?? -1), String(window.remainingPercent ?? -1),
         String(window.remainingCount ?? -1), String(window.totalCount ?? -1),
         String(window.resetsAt?.timeIntervalSince1970 ?? -1), window.limitState.rawValue,
         String(window.boostPermille ?? -1)].joined(separator: "|")
    }

    static func windowTitle(_ window: MiniMaxWindow) -> String {
        // 周窗口固定显示「周」：服务端偶尔给出 5 小时 / 24 小时时长的 weekly 窗口。
        if window.id == "weekly" { return "周" }
        switch window.durationSeconds {
        case 18_000: return "5 小时"
        case 86_400: return "24 小时"
        case 604_800: return "周"
        default: return "通用"
        }
    }

    static func statusText(_ window: MiniMaxWindow) -> String {
        switch window.limitState {
        case .unlimited: return "不限额"
        case .exhausted: return "0% · 已耗尽"
        case .limited, .unknown:
            return QuotaFormatting.percent(window.remainingPercent)
        }
    }

    static func countText(_ window: MiniMaxWindow) -> String? {
        guard let remaining = window.remainingCount, let total = window.totalCount else { return nil }
        return "剩余 \(remaining) / \(total) 额度单位"
    }

    static func boostText(_ window: MiniMaxWindow) -> String? {
        guard let boost = window.boostPermille else { return nil }
        let whole = boost / 1000
        let remainder = boost % 1000
        if remainder == 0 { return "×\(whole) 周倍率" }
        var fraction = String(format: "%03d", remainder)
        while fraction.hasSuffix("0") { fraction.removeLast() }
        return "×\(whole).\(fraction) 周倍率"
    }
}

extension MiniMaxPresentation {
    static func payload(_ data: MiniMaxData) -> QuotaPayload {
        let notices = missingGroupLabels(data).map {
            QuotaNotice(text: "\($0) · 当前套餐未包含", tone: .muted)
        }
        let weekly = rows(data).filter { $0.window.id == "weekly" }
        let windows = weekly.enumerated().map { index, row in
            let window = row.window
            let group = row.shared ? "共享周额度" : row.groupLabel
            return QuotaWindow(id: "weekly-\(index + 1)", kind: .weekly, label: "\(group) · 周",
                               durationSeconds: window.durationSeconds ?? 604_800,
                               remainingPercent: window.remainingPercent, resetsAt: window.resetsAt,
                               limitState: QuotaWindow.Limit(rawValue: window.limitState.rawValue) ?? .unknown,
                               remainingCount: window.remainingCount, totalCount: window.totalCount,
                               countUnit: "额度单位", notes: boostText(window).map { [$0] } ?? [],
                               showDuration: false)
        }
        let groups = windows.isEmpty ? [] : [
            QuotaWindowGroup(id: "default", label: nil, layout: .stack, windows: windows),
        ]
        return QuotaPayload(notices: notices, windowGroups: groups)
    }
}
