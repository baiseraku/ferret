import Cocoa

extension AppDelegate {
    @objc func onOpenAgentManagement() {
        guard !workspaceBusy, window.attachedSheet == nil else { return }
        let controller = AgentManagementController()
        guard let sheet = controller.window else { return }
        controller.content.onApply = { [weak self] id, feature, enabled, scope in
            self?.applyWorkspaceAgent(id: id, feature: feature, enabled: enabled, scope: scope)
        }
        controller.content.onRefresh = { [weak self] in self?.refreshWorkspaceAgentStatus() }
        controller.content.onSync = { [weak self] in self?.syncWorkspaceAgents() }
        controller.content.onLegacyCleanup = { [weak self] in self?.confirmLegacyAgentCleanup() }
        agentManagementController = controller
        window.beginSheet(sheet) { [weak self] _ in self?.agentManagementController = nil }
        refreshWorkspaceAgentStatus()
    }

    func refreshWorkspaceAgentStatus() {
        guard !workspaceBusy else { return }
        let request = UUID()
        workspaceAgentRequest = request
        workspaceAgentLoading = true
        workspaceAgentError = nil
        updateAgentManagement()
        workspaceClient.request(AgentStatusReply.self, ["agent-status", "--config", CONFIG_FILE]) { [weak self] result in
            guard let self, self.workspaceAgentRequest == request else { return }
            self.workspaceAgentLoading = false
            switch result {
            case .success(let reply):
                self.workspaceAgentStatus = reply
                self.workspaceAgentError = reply.ok ? nil : (reply.issues.first ?? "Agent 状态读取失败")
            case .failure(let error):
                self.workspaceAgentStatus = nil
                self.workspaceAgentError = error.localizedDescription
            }
            self.updateAgentManagement()
        }
    }

    private func updateAgentManagement(message: String? = nil) {
        workspaceView?.showAgents(workspaceAgentStatus, error: workspaceAgentError)
        agentManagementController?.content.render(
            status: workspaceAgentStatus,
            integrations: config.agentIntegrations,
            features: config.agentFeatures,
            busy: workspaceBusy || workspaceAgentLoading,
            message: message ?? workspaceAgentError
                ?? (workspaceAgentLoading ? "正在读取状态…" : workspaceAgentStatus?.detail?.message)
                ?? workspaceAgentStatus?.mirrorWarnings.first,
            allowChanges: configLoadError == nil && workspaceAgentError == nil
        )
    }

    private func applyWorkspaceAgent(id: String, feature: String, enabled: Bool, scope: AgentScope?) {
        guard let agent = workspaceAgentStatus?.agents.first(where: { $0.id == id }),
              let component = agent.managedFeatures[feature],
              !enabled || (agent.installed && scope.map(component.supportedScopes.contains) == true),
              beginAgentOperation(enabled ? "正在应用 \(agent.name) 集成…" : "正在关闭 \(agent.name) 集成…")
        else { return }

        var arguments = ["agent-apply", enabled ? "--enable" : "--disable", "--agent", id,
                         "--feature", feature, "--config", CONFIG_FILE]
        if enabled, let scope { arguments += ["--scope", scope.rawValue] }
        workspaceClient.request(AgentStatusReply.self, arguments, timeout: 150) { [weak self] result in
            guard let self else { return }
            self.agentManagementController?.content.clearScopeSelection(for: id, feature: feature)
            let message = enabled ? "已更新 \(agent.name) 集成" : "已关闭 \(agent.name) 集成"
            self.finishAgentOperation(result, success: message, failure: "更新 \(agent.name) 集成失败")
        }
    }

    private func confirmLegacyAgentCleanup() {
        guard workspaceAgentStatus?.legacyMagpieDetected == true, !workspaceBusy, !workspaceAgentLoading,
              configLoadError == nil, let sheet = agentManagementController?.window, sheet.attachedSheet == nil
        else { return }
        let alert = NSAlert()
        alert.alertStyle = .warning
        alert.messageText = "解绑旧 Magpie？"
        alert.informativeText = "将移除 Magpie 库中的旧 Ferret 记录，以及已确认归属的 Agent 配置。其他 Magpie 条目和 Agent 配置会保留。"
        let proceed = alert.addButton(withTitle: "解绑旧 Magpie")
        proceed.hasDestructiveAction = true
        proceed.keyEquivalent = ""
        alert.addButton(withTitle: "取消").keyEquivalent = "\u{1b}"
        alert.beginSheetModal(for: sheet) { [weak self] response in
            if response == .alertFirstButtonReturn { self?.cleanupLegacyAgentIntegration() }
        }
    }

    private func cleanupLegacyAgentIntegration() {
        guard workspaceAgentStatus?.legacyMagpieDetected == true,
              beginAgentOperation("正在解绑旧 Magpie…") else { return }
        workspaceClient.request(AgentStatusReply.self, ["legacy-magpie-cleanup", "--config", CONFIG_FILE], timeout: 150) {
            [weak self] result in
            self?.finishAgentOperation(result, success: "已解绑旧 Magpie", failure: "解绑旧 Magpie 未完成")
        }
    }

    private func syncWorkspaceAgents() {
        let mirrors = config.workspaces ?? []
        guard !mirrors.isEmpty, beginAgentOperation("正在同步镜像内的 Agent 配置…") else { return }
        let client = workspaceClient
        client.perform({
            var issues: [String] = []
            for mirror in mirrors {
                do {
                    let reply = try client.run(AgentStatusReply.self, [
                        "agent-sync-mirror", "--mirror", mirror.localPath, "--config", CONFIG_FILE,
                    ])
                    if !reply.ok || !reply.issues.isEmpty {
                        issues.append("\(mirror.name) · \(reply.issues.first ?? "配置同步失败")")
                    }
                } catch {
                    issues.append("\(mirror.name) · \(error.localizedDescription)")
                }
            }
            let reply = try client.run(AgentStatusReply.self, ["agent-status", "--config", CONFIG_FILE])
            return (reply, issues)
        }) { [weak self] result in
            guard let self else { return }
            switch result {
            case .success(let (reply, issues)):
                self.finishAgentOperation(.success(reply), success: "已同步镜像",
                                          failure: "镜像同步未完成", additionalIssues: issues)
            case .failure(let error):
                self.finishAgentOperation(.failure(error), success: "", failure: "镜像同步未完成")
            }
        }
    }

    private func beginAgentOperation(_ message: String) -> Bool {
        guard configLoadError == nil, !workspaceAgentLoading, beginWorkspaceOperation(message) else { return false }
        workspaceAgentRequest = UUID()
        updateAgentManagement(message: message)
        return true
    }

    private func finishAgentOperation(_ result: Result<AgentStatusReply, Error>, success: String,
                                      failure: String, additionalIssues: [String] = []) {
        // Python saves Agent preferences with the native configuration edits.
        // Keep the App's current server selection and reload only Agent preferences.
        let loaded = loadConfigResult()
        var issues = additionalIssues
        if let error = loaded.error {
            issues.append(error)
            configLoadError = error
        } else {
            config.agentScope = loaded.config.agentScope
            config.agentIntegrations = loaded.config.agentIntegrations
            config.agentFeatures = loaded.config.agentFeatures
        }

        let message: String
        var notices: [String] = []
        switch result {
        case .success(let reply):
            workspaceAgentStatus = reply
            workspaceAgentError = nil
            issues += reply.issues
            message = reply.ok && issues.isEmpty ? success : failure
            notices = reply.results.filter { $0.detail.code == "LEGACY_LIBRARY_ONLY" }.map {
                [$0.mirrorPath, $0.detail.message].compactMap { $0 }.joined(separator: " · ")
            } + reply.mirrorWarnings
        case .failure(let error):
            issues.append(error.localizedDescription)
            message = failure
        }
        let feedback = issues + notices
        endWorkspaceOperation(message, notes: feedback.map { Optional($0) })
        updateAgentManagement(message: feedback.first.map { "\(message) · \($0)" } ?? message)
    }
}
