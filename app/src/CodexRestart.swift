import Cocoa

extension CodexSwitchCoordinator {
    var canRestart: Bool {
        !busy && !hasPaused && !pendingRecovery && deferredCount == 0
    }

    // Never enter the switch transaction or signal a switch to parent agents.
    func restartCodex(only selected: CodexSwitchSession? = nil) {
        guard canRestart else { return }
        let originals = selected.map { [$0] } ?? sessions?.readyManagedSessions ?? []
        guard originals.allSatisfy({ $0.isIdle && $0.managedID != nil &&
            ($0.childPid ?? 0) > 0 && ($0.launcherPid ?? 0) > 0 }) else { return }
        busy = true
        message = "正在核对重启条件…"
        notifyChange()
        client.pendingStatus { [weak self] result in
            guard let self else { return }
            guard case .success(let check) = result, check.ok, !check.hasPending else {
                return self.finish("无法确认切换状态，请刷新后重试。")
            }
            guard selected == nil, let desktop = self.desktop else {
                return self.restartTerminals(originals)
            }
            self.message = "正在请求 Codex 桌面端正常退出…"
            self.notifyChange()
            desktop.prepare { [weak self] error in
                guard let self else { return }
                if let error { return self.finish(error) }
                self.restartTerminals(originals)
            }
        }
    }

    private func restartTerminals(_ originals: [CodexSwitchSession]) {
        guard !originals.isEmpty else {
            if sessions?.herdrEnabled == false {
                return finish(desktop?.needsLaunch == true ? "保留当前账号。" : "Codex 桌面端未运行。")
            }
            return finish(desktop?.needsLaunch == true ? "保留当前账号。" : "没有可重启的空闲受管终端或桌面端。")
        }
        client.listSessions { [weak self] result in
            guard let self else { return }
            guard case .success(let current) = result, current.switchBlocker == nil,
                  !current.sessions.contains(where: { $0.state == "paused" }),
                  originals.allSatisfy({ current.readyManagedSessions.contains($0) }) else {
                return self.finish("终端状态已变化，未停止 CLI。请刷新后重试。")
            }
            self.message = "正在重启空闲的 Codex 终端…"
            self.notifyChange()
            self.client.stopVerified(originals) { [weak self] reply in
                guard let self else { return }
                let stopped = self.applyBatch(originals, reply: reply, success: .stopped)
                guard !stopped.isEmpty else {
                    return self.finishRestart("未确认终端停止，请刷新并核对。")
                }
                let partialStop = stopped.count != originals.count || reply?.ok != true
                self.message = "正在恢复原对话…"
                self.notifyChange()
                var partial: CodexInstancesReply?
                self.client.resumeSessions(instances: stopped.compactMap(\.managedID), partial: { partial = $0 }) {
                    [weak self] response in
                    guard let self else { return }
                    let reply = (try? response.get()) ?? partial
                    let restored = self.applyBatch(stopped, reply: reply, success: .restored)
                    let success = !partialStop && restored.count == stopped.count && reply?.ok == true
                    self.finishRestart(success ? "已重启 \(restored.count) 个终端，账号未切换。"
                                        : "部分终端重启未确认，请核对并恢复已停对话。")
                }
            }
        }
    }
}

extension CodexAlertPanel {
    @objc func restartCodex() { coordinator.restartCodex() }

    @objc func restartTerminal(_ sender: NSButton) {
        guard let id = sender.identifier?.rawValue,
              let item = coordinator.sessions?.readyManagedSessions.first(where: { $0.managedID == id }) else { return }
        coordinator.restartCodex(only: item)
    }
}
