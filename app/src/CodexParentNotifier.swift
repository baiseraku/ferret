import Foundation

/// 主线程串行处理通知，避免切号先于在途低额提醒到达同一个主对话。
final class CodexParentNotifier {
    static let preference = "codexNotifyParentsEnabled"
    private struct Cycle: Hashable {
        let key: String
        let duration: Int
        let reset: TimeInterval
    }

    private let client: CodexSwitchClient
    private let defaults: UserDefaults
    private let now: () -> Date
    private var sent: [Cycle: Set<String>] = [:]
    var notifiedParents: Set<String> {
        let time = now().timeIntervalSince1970
        return sent.reduce(into: Set<String>()) { parents, item in
            if item.key.reset > time { parents.formUnion(item.value) }
        }
    }
    private(set) var inFlight = false
    private var generation = 0
    var onChange: (() -> Void)?

    init(client: CodexSwitchClient, defaults: UserDefaults = .standard, now: @escaping () -> Date = Date.init) {
        self.client = client
        self.defaults = defaults
        self.now = now
    }

    var isEnabled: Bool {
        get { defaults.object(forKey: Self.preference) == nil || defaults.bool(forKey: Self.preference) }
        set {
            guard newValue != isEnabled else { return }
            defaults.set(newValue, forKey: Self.preference)
            generation += 1
            sent.removeAll()
            onChange?()
        }
    }

    var notifiedSummary: String {
        notifiedParents.isEmpty ? "" : "已通知主 Agent：" + notifiedParents.sorted().joined(separator: "、")
    }

    func handleLowQuota(reply: CodexQuotaCheckReply, alerts: [CodexLowAlert]) {
        guard isEnabled, !inFlight, reply.ok,
              let account = reply.accounts.first(where: { $0.isActive && $0.status == "fresh" && $0.errorCode == nil })
        else { return }
        let time = now().timeIntervalSince1970
        let count = sent.count
        sent = sent.filter { $0.key.reset > time }
        if sent.count != count { onChange?() }
        var cycles = Set<Cycle>()
        var lines: [String] = []
        for alert in alerts where alert.accountId == account.id && alert.accountKey == account.accountKey {
            guard alert.rawRemainingPercent >= 0, alert.rawRemainingPercent < 10,
                  let reset = alert.resetsAtEpoch, reset.isFinite, reset > time else { continue }
            let cycle = Cycle(key: alert.accountKey, duration: alert.durationSeconds, reset: reset)
            guard cycles.insert(cycle).inserted else { continue }
            lines.append(alert.windowLabel + " 剩余 " + CodexAlertPanel.percentText(alert.rawRemainingPercent))
        }
        guard let first = cycles.first else { return }
        // 只有所有本次低额窗口都送达过的父终端才跳过。
        let excluded = cycles.reduce(sent[first] ?? []) { $0.intersection(sent[$1] ?? []) }
        let version = generation
        inFlight = true
        client.notifyParents(kind: "low_quota", exclude: excluded.sorted(), account: account.label,
                             detail: lines.joined(separator: "，")) { [weak self] result in
            guard let self else { return }
            defer { self.inFlight = false }
            guard self.generation == version, self.isEnabled,
                  case .success(let reply) = result, reply.ok, reply.kind == "low_quota" else { return }
            let delivered = reply.results.filter { $0.ok && $0.status == "sent" }.map(\.parentAddress)
            guard !delivered.isEmpty else { return }
            for cycle in cycles { self.sent[cycle, default: []].formUnion(delivered) }
            self.onChange?()
        }
    }

    func handleSwitchCompleted(_ completion: CodexSwitchCompletion) {
        // 切号后仅清理旧周期的提醒记录与界面摘要，不自动向主 Agent 发送切号提示。
        generation += 1
        sent.removeAll()
        onChange?()
    }
}
