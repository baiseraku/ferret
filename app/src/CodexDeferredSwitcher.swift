import Foundation

/// 一批等待项共用一个已确认的目标。更换目标时以最新复核清单整体替换。
final class CodexDeferredSwitcher {
    private weak var owner: CodexSwitchCoordinator?
    private let client: CodexSwitchClient
    private let interval: TimeInterval
    private var timer: Timer?
    private var sleeping = false
    private var stopped = false
    private var polling = false
    private var generation = 0
    private var entries: [String: CodexSwitchSession] = [:]
    private(set) var targetID: String?
    private(set) var targetLabel = ""
    var count: Int { entries.count }
    var running: Bool { timer?.isValid == true }

    init(owner: CodexSwitchCoordinator, client: CodexSwitchClient, interval: TimeInterval) {
        self.owner = owner
        self.client = client
        self.interval = interval
    }

    deinit { timer?.invalidate() }

    func contains(_ item: CodexSwitchSession) -> Bool {
        guard let id = item.instanceId, let old = entries[id] else { return false }
        return old.herdrAddress == item.herdrAddress && old.launcherPid == item.launcherPid
    }

    func replace(_ items: [CodexSwitchSession], target: String, label: String) {
        generation += 1
        entries.removeAll()
        for item in items {
            if let id = item.trackedID { entries[id] = item }
        }
        targetID = target
        targetLabel = label
        schedule()
    }

    func setSleeping(_ value: Bool) {
        sleeping = value
        generation += 1
        schedule()
    }

    func stop() {
        stopped = true
        generation += 1
        schedule()
    }

    private func schedule() {
        timer?.invalidate()
        timer = nil
        guard !entries.isEmpty, !sleeping, !stopped else { return }
        let tick = Timer(timeInterval: interval, repeats: true) { [weak self] _ in self?.poll() }
        timer = tick
        RunLoop.main.add(tick, forMode: .common)
    }

    private var canPoll: Bool {
        guard let owner else { return false }
        return !sleeping && !stopped && !owner.busy && !owner.pendingRecovery
            && owner.currentID == targetID && !entries.isEmpty
    }

    private func poll() {
        guard canPoll, !polling else { return }
        polling = true
        let version = generation
        client.listSessions { [weak self] result in
            guard let self else { return }
            self.polling = false
            guard self.generation == version, self.canPoll, case .success(let reply) = result,
                  reply.switchBlocker == nil else { return }
            self.reconcile(reply)
        }
    }

    private func reconcile(_ reply: CodexSessionsReply) {
        var closed: [String] = []
        var failed: [CodexSwitchSession] = []
        var ready: [CodexSwitchSession] = []
        for (id, old) in entries {
            guard let item = reply.sessions.first(where: { $0.instanceId == id }) else {
                closed.append(old.herdrAddress)
                entries.removeValue(forKey: id)
                continue
            }
            guard old.launcherPid != nil, contains(item) else {
                failed.append(old)
                entries.removeValue(forKey: id)
                continue
            }
            if item.isIdle && item.managedID == id { ready.append(item) }
        }
        if entries.isEmpty { schedule() }
        guard !closed.isEmpty || !failed.isEmpty || !ready.isEmpty else { return }
        owner?.processDeferred(reply, ready: ready, closed: closed, failed: failed)
    }

    func remove(_ item: CodexSwitchSession) {
        if let id = item.instanceId { entries.removeValue(forKey: id) }
        if entries.isEmpty { schedule() }
    }
}

extension CodexSwitchClient {
    /// 即时与延迟两条路径均只使用停机前最后一次复核的 UUID 和 PID。
    func stopVerified(_ items: [CodexSwitchSession], completion: @escaping (CodexInstancesReply?) -> Void) {
        var expected: [String: [String: Any]] = [:]
        for item in items {
            guard let id = item.managedID else { return completion(nil) }
            var check: [String: Any] = ["sessionId": item.sessionId as Any]
            if let pid = item.childPid { check["childPid"] = pid }
            expected[id] = check
        }
        var partial: CodexInstancesReply?
        stopSessions(instances: items.compactMap(\.managedID), expected: expected, partial: { partial = $0 }) {
            completion((try? $0.get()) ?? partial)
        }
    }
}

extension CodexSwitchCoordinator {
    var deferredCount: Int { deferred.count }

    func modeChanged() {
        modeRefreshPending = busy
        guard !busy else { return }
        refreshState(reuse: true)
    }

    var switchHint: String {
        if busy || pendingRecovery || hasPaused || sessions?.accountBlocker != nil { return message }
        if deferredCount > 0 {
            return "正监控 \(deferredCount) 个运行中终端，空闲后自动重启。" + message
        }
        if message.isEmpty, let snapshot = sessions, !snapshot.busyManagedSessions.isEmpty {
            return "先切空闲对话，运行中受管终端空闲后自动切换。"
        }
        return message
    }
}

struct CodexDeferredBatch {
    var waiting: [CodexSwitchSession] = []
    var finished: [CodexSwitchSession] = []

    init(_ items: [CodexSwitchSession], reply: CodexInstancesReply?) {
        let results = Dictionary(grouping: reply?.results ?? [], by: \.instanceId)
        for item in items {
            guard let id = item.managedID else { continue }
            let matches = results[id] ?? []
            if matches.count == 1, let result = matches.first, !result.ok,
               result.error == "expectation_mismatch", result.status != "stopped" {
                waiting.append(item)
            } else {
                finished.append(item)
            }
        }
    }

    static func apply(_ items: [CodexSwitchSession], reply: CodexInstancesReply?,
                      success: CodexRestoreRowState, rows: inout [String: CodexRestoreRowState],
                      paused: inout [String: CodexSwitchSession]) -> [CodexSwitchSession] {
        let matches = CodexDeferredBatch.verified(items, reply: reply, success: success)
        for item in items {
            guard let id = item.managedID else { continue }
            let ok = matches.contains(id)
            rows[item.herdrAddress] = ok ? success : .failed
            if success == .restored && ok {
                paused.removeValue(forKey: id)
            } else if success == .restored || ok {
                paused[id] = item
            }
        }
        return items.filter { matches.contains($0.managedID ?? "") }
    }

    private static func verified(_ items: [CodexSwitchSession], reply: CodexInstancesReply?,
                         success: CodexRestoreRowState) -> Set<String> {
        let results = reply?.results ?? []
        let groups = Dictionary(grouping: results, by: \.instanceId)
        var confirmed = Set<String>()
        for item in items {
            guard let id = item.managedID else { continue }
            let matches = groups[id] ?? []
            let validStates = success == .stopped ? ["stopped"] : ["running", "restored", "resumed"]
            let ok = matches.count == 1 && matches[0].ok && validStates.contains(matches[0].status) &&
                (matches[0].sessionId == item.sessionId || (success == .restored && item.sessionId == nil))
            if ok { confirmed.insert(id) }
        }
        return confirmed
    }
}
