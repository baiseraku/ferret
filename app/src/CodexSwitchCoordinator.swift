import Foundation

/// 所有入口及状态通知都在主线程。冻结本次实例集合，不根据切号后的新清单恢复。
final class CodexSwitchCoordinator {
    var onChange: (() -> Void)?
    var onStatusChange: (() -> Void)?
    private(set) var registeredAccounts: [CodexQuotaAccount] = []
    private(set) var currentID: String?
    var managementCompletion: ((Bool, String) -> Void)?
    private var quickTarget: String?
    private var quickFailure: (() -> Void)?

    func notifyChange() {
        onChange?()
        onStatusChange?()
    }

    private var recentQuota: CodexQuotaCheckReply?
    private var previewAccounts: [CodexQuotaAccount]?
    var displayAccounts: [CodexQuotaAccount] {
        quota?.accounts ?? previewAccounts ?? registeredAccounts
    }

    func cacheAccounts(_ reply: CodexQuotaCheckReply) {
        guard !busy, reply.ok else { return }
        storeAccounts(reply)
        notifyChange()
    }

    private func storeAccounts(_ reply: CodexQuotaCheckReply) {
        quota = reply
        recentQuota = reply
        registeredAccounts = reply.accounts.filter { $0.id != "__live__" && !$0.id.isEmpty }
        currentID = registeredAccounts.first(where: { $0.isActive })?.id
    }

    // 菜单快照只用于展示。每次点击重新读取三项状态，再走完整的终端复核流程。
    func quickSwitch(to id: String, lowSource: String? = nil, onFailure: @escaping () -> Void) {
        guard !busy, !pendingRecovery, !hasPaused else { return onFailure() }
        alertSource = lowSource
        quickTarget = id
        quickFailure = onFailure
        refreshState(reuse: lowSource == nil)
    }

    var desktop: DesktopRestarting?
    private var alertSource: String?
    var onSwitched: (() -> Void)?
    var onSwitchCycleFinished: ((CodexSwitchCompletion) -> Void)?
    var parentNotifier: CodexParentNotifier? {
        didSet {
            oldValue?.onChange = nil
            parentNotifier?.onChange = { [weak self] in self?.notifyChange() }
        }
    }
    // 只在账号切换已确认后发送恢复通知，避免把停机失败后的回滚误报成切号。
    private var confirmedTarget: String?
    let client: CodexSwitchClient
    private(set) var quota: CodexQuotaCheckReply?
    private(set) var sessions: CodexSessionsReply?
    private(set) var rows: [String: CodexRestoreRowState] = [:]
    private(set) var switchCompleted = false
    var message = ""
    var busy = false
    private(set) var needsRefresh = false
    private(set) var pendingRecovery = false
    private var pendingTarget: String?
    private var restartRequired = false
    private var pendingCheck: CodexPendingReply?
    private var paused: [String: CodexSwitchSession] = [:]
    var hasPaused: Bool { !paused.isEmpty }
    private var pendingReads = 0
    var modeRefreshPending = false
    private var warning = ""

    private let pollInterval: TimeInterval
    private(set) lazy var deferred = CodexDeferredSwitcher(owner: self, client: client, interval: pollInterval)
    private var pendingBusy: [CodexSwitchSession] = []

    init(client: CodexSwitchClient = CodexSwitchClient(), pollInterval: TimeInterval = 3) {
        self.pollInterval = pollInterval
        self.client = client
    }

    func refreshState(reuse: Bool = false) {
        guard !busy else { return }
        busy = true
        needsRefresh = true
        pendingReads = 3
        restartRequired = false
        pendingCheck = nil
        message = "正在检查账号状态…"
        rows.removeAll()
        quota = nil
        sessions = nil
        notifyChange()
        client.loadPanelQuota(reuse: reuse, cached: recentQuota, preview: { [weak self] accounts in
            self?.previewAccounts = accounts
            self?.notifyChange()
        }) { [weak self] result in
            guard let self else { return }
            if case .success(let value) = result, value.ok { self.quota = value }
            if case .failure(.cli("restart_pending", _)) = result { self.restartRequired = true }
            self.readFinished()
        }
        client.pendingStatus { [weak self] result in
            guard let self else { return }
            self.pendingCheck = try? result.get()
            self.readFinished()
        }
        client.listSessions { [weak self] result in
            guard let self else { return }
            if case .success(let value) = result, value.ok { self.sessions = value }
            self.readFinished()
        }
    }

    private func readFinished() {
        pendingReads -= 1
        guard pendingReads == 0 else { return }
        previewAccounts = nil
        pendingRecovery = restartRequired || (pendingCheck?.hasPending ?? pendingRecovery)
        pendingTarget = pendingCheck?.toId
        if let quota { storeAccounts(quota) }
        needsRefresh = pendingRecovery || pendingCheck?.ok != true || quota == nil || sessions == nil
        if let sessions {
            if sessions.herdrEnabled == false { deferred.replace([], target: "", label: "") }
            sessions.reconcilePaused(&paused, rows: &rows)
            for item in sessions.sessions {
                if let id = item.managedID, item.state == "paused" {
                    // 暂停后 hc 不再提供 parent，保留已核验的原 helper 身份。
                    if paused[id] == nil { paused[id] = item }
                    rows[item.herdrAddress] = .stopped
                } else {
                    rows[item.herdrAddress] = deferred.contains(item) ? .deferred : item.initialRow
                }
            }
        }
        if pendingRecovery { return finish("上次切换未完成，请先修复后台服务。") }
        if confirmedTarget != nil, !hasPaused, deferredCount == 0, sessions != nil { reportRecovery([]) }
        let info = needsRefresh ? "无法读取账号、恢复状态或终端，请刷新重试。" : sessions?.accountBlocker ?? ""
        if let target = quickTarget, info.isEmpty, !hasPaused {
            if let source = alertSource, quota?.allowsLowSwitch(from: source, to: target) != true {
                return finish("账号或额度已变化，未切换。请重新选择。")
            }
            quickTarget = nil
            busy = false
            guard registeredAccounts.contains(where: { $0.id == target }) else {
                return finish("目标账号未登记，请重新选择。")
            }
            return executeSwitch(to: target, confirmedAllIdle: true)
        }
        finish(info)
    }

    func executeSwitch(to targetAccountId: String, confirmedAllIdle: Bool) {
        guard !busy else { return }
        guard !pendingRecovery else { return finish("请先修复后台服务。") }
        guard confirmedAllIdle else { return finish("请先确认切换账号。") }
        if needsRefresh && deferredCount > 0 && !hasPaused {
            // 连续切号时刷新账号和 pending 状态，再复核可停实例。
            return quickSwitch(to: targetAccountId, onFailure: {})
        }
        guard !needsRefresh, !targetAccountId.isEmpty else { return finish("请刷新并选择目标账号。") }
        if quota?.accounts.first(where: { $0.id == targetAccountId })?.requiresEnrollment == true {
            return finish("目标账号登录已过期，需重新登记。")
        }
        if let quota, !quota.accounts.contains(where: { $0.id == targetAccountId && !$0.isActive }) {
            return finish("请选择其他已登记账号。")
        }
        guard !hasPaused else { return finish("请先恢复已停对话。") }
        if let reason = sessions?.accountBlocker { return finish(reason) }
        busy = true
        warning = ""
        guard let desktop else { return checkTerminals(targetAccountId) }
        message = "正在请求 Codex 正常退出…"
        notifyChange()
        desktop.prepare { [weak self] error in
            guard let self else { return }
            if let error { return self.finish(error) }
            self.checkTerminals(targetAccountId)
        }
    }

    private func checkTerminals(_ targetAccountId: String) {
        message = "正在复核切换条件…"
        notifyChange()
        client.listSessions { [weak self] result in
            guard let self else { return }
            guard case .success(let current) = result else {
                return self.finish("复核终端失败，未切换账号。")
            }
            self.sessions = current
            self.rows.removeAll()
            for item in current.sessions {
                self.rows[item.herdrAddress] = self.deferred.contains(item) ? .deferred : item.initialRow
            }
            if let reason = current.accountBlocker { return self.finish(reason) }
            guard !current.sessions.contains(where: { $0.state == "paused" && $0.managedID != nil }) else {
                return self.finish("有已停对话，请刷新后恢复。")
            }
            self.needsRefresh = true
            let ready = current.readyManagedSessions
            guard !ready.isEmpty else { return self.switchNow(targetAccountId, ready: []) }
            self.progress(.stopping, "正在停止空闲受管对话…")
            self.client.stopVerified(ready) { [weak self] reply in
                guard let self else { return }
                guard self.apply(reply, items: ready, success: .stopped) else {
                    return self.finish("停止未全部成功，未切换账号。请检查已停止的对话。")
                }
                self.notifyChange()
                self.switchNow(targetAccountId, ready: ready)
            }
        }
    }

    private func switchNow(_ target: String, ready: [CodexSwitchSession]) {
        pendingBusy = sessions?.busyManagedSessions ?? []
        progress(.switching, "正在切换账号…")
        client.switchAccount(to: target, source: desktop == nil ? nil : quota?.activeAccountKey) { [weak self] result in
            guard let self else { return }
            guard case .success(let reply) = result, reply.ok, reply.activeId == target,
                  reply.toId == nil || reply.toId == target else {
                self.progress(.stopped, "切换结果未确认。")
                if case .failure(.cli(let code, _)) = result,
                   ["restart_pending", "daemon_restart_failed", "live_changed"].contains(code) {
                    self.pendingRecovery = true
                    self.pendingTarget = target
                    return self.finish("切换尚未提交，请核对账号并重试恢复。")
                }
                return self.finish("请核对实际登录账号和已停止的对话，未自动恢复。")
            }
            guard reply.committedDaemon, reply.daemonStatus != "recovered" else {
                self.pendingRecovery = true
                self.pendingTarget = target
                self.progress(.stopped, "后台服务重启失败。")
                return self.finish("后台服务重启失败，请重试后恢复对话。")
            }
            self.confirmSwitch(target)
            self.warning = reply.daemonRestarted == false && reply.daemonStatus == nil ? " 后台服务重启未确认。" : ""
            guard !ready.isEmpty else { return self.complete() }
            self.resume(ready, retry: false)
        }
    }

    private func confirmSwitch(_ target: String) {
        recentQuota = nil
        quota = nil
        previewAccounts = nil
        registeredAccounts = registeredAccounts.map { $0.awaitingQuota(activeID: target) }
        confirmedTarget = target
        currentID = target
        let label = registeredAccounts.first { $0.id == target }?.label ?? "当前账号"
        deferred.replace(pendingBusy, target: target, label: label)
        for item in pendingBusy { rows[item.herdrAddress] = .deferred }
        pendingBusy = []
        onSwitched?()
    }

    func retryPendingRecovery() {
        guard !busy, pendingRecovery else { return }
        busy = true
        message = "正在重试后台服务重启…"
        notifyChange()
        client.retryPending { [weak self] result in
            guard let self else { return }
            guard case .success(let reply) = result,
                  let active = reply.recoveredAccount(expected: self.pendingTarget) else {
                return self.finish("后台服务重启未确认，请刷新并核对当前账号。")
            }
            self.pendingRecovery = false
            self.pendingTarget = nil
            if reply.daemonStatus != "rolled_back" { self.confirmSwitch(active) }
            self.busy = false
            self.refreshState()
        }
    }

    func retryResumePaused() {
        guard !busy, !pendingRecovery, hasPaused else { return }
        busy = true
        message = "正在核对已停对话…"
        notifyChange()
        client.listSessions { [weak self] result in
            guard let self else { return }
            guard case .success(let reply) = result, reply.hcAvailable else {
                return self.finish("无法核对已停对话，请刷新。")
            }
            self.sessions = reply
            reply.reconcilePaused(&self.paused, rows: &self.rows)
            if !self.hasPaused {
                self.reportRecovery([])
                self.needsRefresh = true
                return self.finish("原对话已恢复或关闭，请刷新清单。")
            }
            let originals = reply.originalsToResume(self.paused)
            guard !originals.isEmpty else {
                return self.finish("未确认可恢复的原实例，请刷新终端清单。")
            }
            self.resume(originals, retry: true)
        }
    }

    private func resume(_ items: [CodexSwitchSession], retry: Bool, background: Bool = false) {
        let ids = items.compactMap(\.managedID)
        for item in items { rows[item.herdrAddress] = .resuming }
        message = "正在恢复原对话…"
        notifyChange()
        var partial: CodexInstancesReply?
        client.resumeSessions(instances: ids, partial: { partial = $0 }) { [weak self] result in
            guard let self else { return }
            let restored = self.apply((try? result.get()) ?? partial, items: items, success: .restored)
            if background { return self.finishDeferred(items) }
            if (!retry && !restored) || (retry && (restored || items.contains { self.rows[$0.herdrAddress] == .restored })) {
                self.reportRecovery(items)
            }
            guard restored else {
                return self.finish("部分对话未确认恢复，请核对后重试。" + self.warning)
            }
            if retry {
                self.needsRefresh = true
                self.finish(self.hasPaused ? "已恢复部分对话，请检查其余实例。" : "已恢复对话，请刷新清单。")
            } else {
                self.complete(items)
            }
        }
    }

    func processDeferred(_ snapshot: CodexSessionsReply, ready: [CodexSwitchSession],
                         closed: [String], failed: [CodexSwitchSession]) {
        sessions = snapshot
        for address in closed { rows.removeValue(forKey: address) }
        for item in failed { rows[item.herdrAddress] = .failed }
        guard !ready.isEmpty else { return finishDeferred([]) }
        busy = true
        message = "正在重启已空闲的对话…"
        for item in ready { rows[item.herdrAddress] = .stopping }
        notifyChange()
        client.stopVerified(ready) { [weak self] reply in
            guard let self else { return }
            let batch = CodexDeferredBatch(ready, reply: reply)
            for item in batch.waiting { self.rows[item.herdrAddress] = .deferred }
            for item in batch.finished { self.deferred.remove(item) }
            let stopped = self.applyBatch(batch.finished, reply: reply, success: .stopped)
            guard !stopped.isEmpty else { return self.finishDeferred([]) }
            self.resume(stopped, retry: false, background: true)
        }
    }

    func applyBatch(_ items: [CodexSwitchSession], reply: CodexInstancesReply?,
                            success: CodexRestoreRowState) -> [CodexSwitchSession] {
        CodexDeferredBatch.apply(items, reply: reply, success: success, rows: &rows, paused: &paused)
    }

    private func apply(_ reply: CodexInstancesReply?, items: [CodexSwitchSession],
                       success: CodexRestoreRowState) -> Bool {
        let applied = applyBatch(items, reply: reply, success: success)
        return reply?.ok == true && reply?.results.count == items.count && applied.count == items.count
    }

    private func finishDeferred(_ items: [CodexSwitchSession]) {
        reportRecovery(items)
        let failed = rows.values.contains(.failed)
        let text = failed ? "部分终端未能自动切换，请核对。" : "所有待切换对话均已自动切换并恢复。"
        let note = rows.values.contains(.manual) ? " 非受管终端需人工处理。" : ""
        finish((deferredCount == 0 || failed ? text : "") + note, switched: !failed)
    }

    private func progress(_ state: CodexRestoreRowState, _ text: String) {
        for item in sessions?.readyManagedSessions ?? [] {
            rows[item.herdrAddress] = state
        }
        message = text
        notifyChange()
    }

    private func reportRecovery(_ items: [CodexSwitchSession]) {
        guard let confirmedTarget else { return }
        let helpers = items.filter { $0.role == "helper" }
        let label = registeredAccounts.first { $0.id == confirmedTarget }?.label ?? "当前账号"
        let restored = helpers.filter { rows[$0.herdrAddress] == .restored }
        let failed = helpers.filter { rows[$0.herdrAddress] == .failed }
        onSwitchCycleFinished?(CodexSwitchCompletion(targetLabel: label,
            restoredHelpers: restored, failedHelpers: failed))
        if !hasPaused && deferredCount == 0 { self.confirmedTarget = nil }
    }

    private func complete(_ items: [CodexSwitchSession] = []) {
        reportRecovery(items)
        let manual = rows.values.filter { $0 == .manual }.count
        let note = manual > 0 ? " \(manual) 个终端需人工处理。" : ""
        quickFailure = nil
        finish("账号已切换。" + note + warning, switched: true)
    }

    func finishRestart(_ text: String) {
        client.listSessions { [weak self] result in
            guard let self else { return }
            guard case .success(let fresh) = result, fresh.switchBlocker == nil else {
                self.sessions = nil
                self.needsRefresh = true
                return self.finish(text + " 请刷新终端清单。")
            }
            self.sessions = fresh
            for item in fresh.sessions where item.state == "paused" {
                if let id = item.managedID, self.paused[id] == nil {
                    self.paused[id] = item
                    self.rows[item.herdrAddress] = .stopped
                }
            }
            self.finish(text)
        }
    }

    func finish(_ text: String, switched: Bool = false) {
        alertSource = nil
        if let desktop, desktop.needsLaunch {
            message = text + " 正在重启 Codex…"
            notifyChange()
            desktop.reopen { [weak self] note in
                self?.finish(text + " " + note, switched: switched)
            }
            return
        }
        let completion = managementCompletion
        managementCompletion = nil
        completion?(switched, text)
        switchCompleted = switched
        let failure = quickFailure
        quickTarget = nil
        quickFailure = nil
        busy = false
        message = text
        notifyChange()
        failure?()
        if modeRefreshPending { modeChanged() }
    }
}
