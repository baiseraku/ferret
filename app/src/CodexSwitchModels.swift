import Foundation

struct CodexErrorEnvelope: Codable {
    let ok: Bool
    let errorCode: String?
    let error: String?
}

struct CodexPendingReply: Codable {
    let ok: Bool
    let hasPending: Bool
    let txId: String?
    let fromId: String?
    let toId: String?
    let stage: String?
    let detail: String?
}

struct CodexSwitchAccount: Codable {
    let id: String
    let label: String
    let accountKey: String
    let isActive: Bool?
    let plan: String?
    let createdAt: String?
    let updatedAt: String?
    let lastSwitchedAt: String?
}

struct CodexAccountsReply: Codable {
    let ok: Bool
    let activeId: String?
    let unmanagedActive: Bool?
    let accounts: [CodexSwitchAccount]
}

struct CodexEnrollReply: Codable {
    let ok: Bool
    let account: CodexSwitchAccount?
    let errorCode: String?
    let error: String?
}

struct CodexAccountSwitchReply: Codable {
    let ok: Bool
    let activeId: String?
    let fromId: String?
    let toId: String?
    let daemonRestarted: Bool?
    let daemonDetail: String?
    let daemonStatus: String?
    let codexHomeFingerprint: String?
    let errorCode: String?
    let error: String?
}

struct CodexMagpieState: Codable {
    let openaiBaseUrl: String?
    let pointsToMagpie3425: Bool
    let mcpCountOn3425: Int
    let conflictWarning: String?
}

struct CodexQuotaWindow: Codable {
    let windowId: String
    let durationSeconds: Int
    let label: String
    let remainingPercent: Double
    let rawRemainingPercent: Double
    let resetsAt: String?
    let resetsAtEpoch: TimeInterval?
    let isLow: Bool
}

struct CodexQuotaAccount: Codable {
    let id: String
    let label: String
    let accountKey: String
    let isActive: Bool
    let status: String
    let errorCode: String?
    let plan: String?
    let windows: [CodexQuotaWindow]

    var credentialRevision: String? = nil

    var requiresEnrollment: Bool {
        status == "auth_expired" || errorCode == "auth_expired" || errorCode == "auth_failed"
            || errorCode == "invalid_auth"
    }
}

struct CodexLowAlert: Codable, Equatable {
    let accountId: String
    let accountKey: String
    let label: String
    let durationSeconds: Int
    let windowLabel: String
    let remainingPercent: Double
    let rawRemainingPercent: Double
    let resetsAt: String?
    let resetsAtEpoch: TimeInterval?
}

struct CodexQuotaCheckReply: Codable {
    let ok: Bool
    let thresholdPercent: Double
    let sampledAt: String
    let activeAccountKey: String?
    let magpieState: CodexMagpieState
    let accounts: [CodexQuotaAccount]
    let lowAlerts: [CodexLowAlert]
}

struct CodexSwitchSession: Codable, Equatable {
    let herdrAddress: String
    let parentAddress: String?
    let name: String?
    let cwd: String?
    let state: String
    let role: String
    let instanceId: String?
    let sessionId: String?
    let launcherPid: Int?
    let childPid: Int?
    let canAutoRestore: Bool
    let blockingReason: String?

    var initialRow: CodexRestoreRowState {
        if role == "unmanaged_main" { return .manual }
        if role == "helper" && instanceId == nil { return .helper }
        return .idle
    }

    var isIdle: Bool { state == "idle" || state == "done" }

    // Python 仅对已经空闲的实例给出 canAutoRestore，运行时用注册身份跟踪。
    var trackedID: String? {
        guard ["managed_main", "helper"].contains(role), let instanceId, !instanceId.isEmpty,
              !instanceId.contains(","), blockingReason != "CODEX_HOME 不一致",
              blockingReason != "unverified_terminal" else { return nil }
        return instanceId
    }

    var managedID: String? {
        canAutoRestore ? trackedID : nil
    }
}

struct T3CodexStatus: Codable {
    let required: Bool
    let state: String

    var note: String {
        switch state {
        case "shared": return "T3 Code 默认 Codex 共享登录，空闲后自动更新。"
        case "separate": return "T3 Code 登录目录不同，请核对 Home 和 Shadow home。"
        case "disabled": return "T3 Code 默认 Codex 未启用。"
        case "missing": return "请先打开 T3 Code 并配置默认 Codex。"
        default: return "无法确认 T3 Code 登录目录，请检查提供商设置。"
        }
    }
}

struct CodexSessionsReply: Codable {
    var t3: T3CodexStatus? = nil
    var herdrEnabled: Bool? = nil

    var accountBlocker: String? {
        if let t3, t3.required && t3.state != "shared" { return t3.note }
        return switchBlocker
    }

    let ok: Bool
    let hcAvailable: Bool
    let allIdle: Bool
    let blockingCount: Int
    let managedRestorableCount: Int
    let sessions: [CodexSwitchSession]

    var managedIDs: [String] { sessions.compactMap(\.managedID) }

    var readyManagedSessions: [CodexSwitchSession] {
        sessions.filter { $0.managedID != nil && $0.isIdle }
    }

    var busyManagedSessions: [CodexSwitchSession] {
        sessions.filter { $0.trackedID != nil && !$0.isIdle && $0.state != "paused" }
    }

    var switchBlocker: String? {
        guard ok, hcAvailable else { return "无法核实 Herdr 终端，请检查 hc 后刷新。" }
        let instances = sessions.compactMap(\.instanceId)
        guard Set(instances).count == instances.count else { return "受管实例重复，请刷新后重试。" }
        let ids = managedIDs
        guard Set(ids).count == ids.count, ids.count == managedRestorableCount,
              sessions.filter({ $0.canAutoRestore }).count == ids.count
        else { return "可恢复实例信息不一致，请刷新后重试。" }
        return nil
    }
}

struct CodexInstanceResult: Codable {
    let instanceId: String
    let ok: Bool
    let status: String
    let sessionId: String?
    let childPid: Int?
    let error: String?
}

struct CodexInstancesReply: Codable {
    let ok: Bool
    let results: [CodexInstanceResult]
}

enum CodexRestoreRowState: String {
    case deferred = "待空闲重启"
    case idle = "等待"
    case stopping = "停止中"
    case stopped = "已停止"
    case switching = "切换中"
    case resuming = "恢复中"
    case restored = "已恢复"
    case helper = "Helper · 不自动重启"
    case manual = "需人工处理"
    case failed = "失败"
}

struct CodexParentNotifyResult: Codable {
    let parentAddress: String
    let ok: Bool
    let status: String
    let helpers: [String]
}

struct CodexParentNotifyReply: Codable {
    let ok: Bool
    let hcAvailable: Bool
    let kind: String
    let results: [CodexParentNotifyResult]
}

struct CodexSwitchCompletion {
    let targetLabel: String
    let restoredHelpers: [CodexSwitchSession]
    let failedHelpers: [CodexSwitchSession]
}
