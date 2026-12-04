import Cocoa

extension AppDelegate {
    @objc func onWorkspaceScopeChanged() {
        guard let scope = workspaceView?.scope, !workspaceBusy else { return }
        var candidate = config
        candidate.magpieScope = scope.indexOfSelectedItem == 1 ? "project" : "global"
        if let error = persistConfig(candidate) {
            scope.selectItem(at: config.workspaceMagpieScope == "project" ? 1 : 0)
            reportWorkspaceFeedback(error)
        }
    }

    @objc func onRefreshMagpieStatus() {
        guard !workspaceBusy else { return }
        let request = UUID()
        workspaceMagpieRequest = request
        workspaceView?.showMagpie(nil)
        workspaceClient.request(MagpieStatus.self, ["magpie-status"], timeout: 100) { [weak self] result in
            guard let self, self.workspaceMagpieRequest == request else { return }
            switch result {
            case .success(let status):
                self.workspaceMagpieStatus = status
                self.workspaceView?.showMagpie(status)
            case .failure(let error):
                self.workspaceMagpieStatus = nil
                self.workspaceView?.showMagpie(nil, error: error.localizedDescription)
            }
            self.workspaceView?.updateControls(self)
        }
    }

    @objc func onRegisterMagpie() {
        guard beginWorkspaceOperation("正在添加 Magpie 集成…") else { return }
        workspaceMagpieRequest = UUID()
        let scope = config.workspaceMagpieScope
        let client = workspaceClient
        let mirrors = config.workspaces ?? []
        client.perform({
            let args = ["magpie-register", "--scope", scope,
                        "--mcp-script", mcpServerScriptPath(), "--plugin-dir", magpiePluginDirPath()]
            _ = try client.run(MagpieOperationResult.self, args, timeout: 210)
            guard scope == "project" else { return [String]() }
            var issues: [String] = []
            for mirror in mirrors {
                do {
                    guard try client.mirrorPathExists(mirror.localPath) else { continue }
                    let result = try client.updateMagpieProject(mirror.localPath, attach: true)
                    if let note = Self.magpieProjectNote(result) {
                        issues.append("\(mirror.name)：\(note)")
                    }
                } catch {
                    issues.append("\(mirror.name)：\(error.localizedDescription)")
                }
            }
            return issues
        }) { [weak self] result in
            guard let self else { return }
            switch result {
            case .success(let issues):
                let message = issues.isEmpty ? "已添加 Magpie 集成" : "已添加 Magpie 集成 · \(issues.count) 个镜像登记失败"
                self.endWorkspaceOperation(message, notes: issues)
            case .failure(let error):
                self.endWorkspaceOperation("添加 Magpie 集成失败", notes: [error.localizedDescription])
            }
            self.onRefreshMagpieStatus()
        }
    }

    @objc func onUnregisterMagpie() {
        guard beginWorkspaceOperation("正在移除 Magpie 集成…") else { return }
        workspaceMagpieRequest = UUID()
        workspaceClient.request(MagpieOperationResult.self, ["magpie-unregister"]) { [weak self] result in
            guard let self else { return }
            switch result {
            case .success(let removal):
                let pluginRemains = removal.pluginRemoved == nil && self.workspaceMagpieStatus?.pluginRegistered == true
                self.endWorkspaceOperation(pluginRemains ? "已移除 Magpie MCP · Hook 插件仍已导入" : "已移除 Magpie 集成",
                                           notes: [pluginRemains ? removal.detail.message : nil])
            case .failure(let error):
                self.endWorkspaceOperation("移除 Magpie 集成失败", notes: [error.localizedDescription])
            }
            self.onRefreshMagpieStatus()
        }
    }
}
