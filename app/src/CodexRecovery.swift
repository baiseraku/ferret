import Foundation

extension CodexAccountSwitchReply {
    // A missing daemon is a committed switch. A cancelled pre-swap transaction
    // returns the original account and must not send a switch notification.
    var committedDaemon: Bool {
        guard let daemonStatus else { return true }
        return ["restarted", "not_running", "skipped", "recovered"].contains(daemonStatus)
    }

    func recoveredAccount(expected: String?) -> String? {
        guard ok, let activeId, !activeId.isEmpty, toId == nil || toId == activeId else { return nil }
        if daemonStatus == "rolled_back" { return fromId == activeId ? activeId : nil }
        guard expected == nil || expected == activeId, committedDaemon,
              daemonRestarted != false || ["not_running", "skipped", "recovered"].contains(daemonStatus ?? "")
        else { return nil }
        return activeId
    }
}

extension CodexQuotaAccount {
    func awaitingQuota(activeID: String) -> Self {
        Self(id: id, label: label, accountKey: accountKey, isActive: id == activeID,
             status: "local", errorCode: errorCode, plan: plan, windows: [])
    }
}

extension CodexSessionsReply {
    /// Reconcile only a complete snapshot. Never resume a replacement terminal
    /// or discard the original helper's parent just because hc no longer lists it.
    func reconcilePaused(_ paused: inout [String: CodexSwitchSession],
                         rows: inout [String: CodexRestoreRowState]) {
        guard switchBlocker == nil else { return }
        for (id, old) in paused {
            guard let current = sessions.first(where: { $0.instanceId == id }) else {
                if !sessions.contains(where: { $0.herdrAddress == old.herdrAddress }) {
                    paused.removeValue(forKey: id)
                    rows.removeValue(forKey: old.herdrAddress)
                }
                continue
            }
            guard current.trackedID == id, current.sameLauncher(as: old),
                  (current.isIdle && current.canAutoRestore) || current.state == "working",
                  (current.childPid ?? 0) > 0 else { continue }
            paused.removeValue(forKey: id)
            rows[old.herdrAddress] = .restored
        }
    }

    func originalsToResume(_ paused: [String: CodexSwitchSession]) -> [CodexSwitchSession] {
        guard switchBlocker == nil else { return [] }
        return sessions.compactMap { item in
            guard let id = item.managedID, let old = paused[id], item.sameLauncher(as: old),
                  item.state == "paused" || (item.state == "idle" && (item.childPid ?? 0) == 0)
            else { return nil }
            return old
        }
    }
}

private extension CodexSwitchSession {
    func sameLauncher(as old: Self) -> Bool {
        herdrAddress == old.herdrAddress && sessionId == old.sessionId && launcherPid == old.launcherPid
    }
}
