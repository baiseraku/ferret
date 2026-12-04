import Cocoa

extension AppDelegate {
    @objc func reloadWorkspaceList() {
        guard let view = workspaceView else { return }
        let all = config.workspaces ?? []
        if config.servers.isEmpty { view.showAll.state = .on }
        let visible = view.showAll.state == .on ? all : all.filter { $0.probeHost == current?.probeHost }
        view.reload(visible, target: self)
        view.updateSizes(workspaceStats, error: workspaceStatsError)
    }

    @objc func refreshWorkspaceSizes() {
        let paths = (config.workspaces ?? []).map(\.localPath)
        let request = UUID()
        workspaceSizeRequest = request
        workspaceStats = paths.isEmpty ? [] : nil
        workspaceStatsError = nil
        workspaceView?.updateSizes(workspaceStats)
        guard !paths.isEmpty else { return }
        let client = workspaceClient
        client.perform({ try client.stats(paths) }) { [weak self] result in
            guard let self, self.workspaceSizeRequest == request else { return }
            switch result {
            case .success(let stats):
                self.workspaceStats = stats
            case .failure(let error):
                self.workspaceStatsError = error.localizedDescription
            }
            self.workspaceView?.updateSizes(self.workspaceStats, error: self.workspaceStatsError)
        }
    }

    @objc func onChooseMirrorRoot() {
        guard !workspaceBusy, window.attachedSheet == nil else { return }
        let panel = NSOpenPanel()
        panel.title = "选择镜像根目录"
        panel.message = "此目录用于创建新的镜像。"
        panel.prompt = "选择目录"
        panel.canChooseFiles = false
        panel.canChooseDirectories = true
        panel.canCreateDirectories = true
        panel.directoryURL = URL(fileURLWithPath: config.workspaceMirrorRoot, isDirectory: true)
        panel.beginSheetModal(for: window) { [weak self] response in
            guard let self, response == .OK, let url = panel.url else { return }
            var candidate = self.config
            candidate.mirrorRoot = url.path
            if let error = self.persistConfig(candidate) {
                self.reportWorkspaceFeedback("无法保存镜像根目录", notes: [error])
                return
            }
            self.reloadWorkspaceList()
            self.reportWorkspaceFeedback("已设置镜像根目录 \(url.path)")
        }
    }

    @objc func onOpenMirrorRoot() {
        let path = config.workspaceMirrorRoot
        workspaceClient.perform({
            try FileManager.default.createDirectory(atPath: path, withIntermediateDirectories: true)
            return path
        }) { [weak self] result in
            switch result {
            case .success(let path): self?.openWorkspaceDirectory(path)
            case .failure(let error): self?.reportWorkspaceFeedback("无法打开镜像根目录", notes: [error.localizedDescription])
            }
        }
    }

    @objc func onNewRemoteWorkspace() {
        guard !workspaceBusy, window.attachedSheet == nil, let server = current, !server.probeHost.isEmpty else { return }
        let root = config.workspaceMirrorRoot
        let controller = RemoteDirPickerController(server: server, mirrorRoot: root, client: workspaceClient) { [weak self] path, mode in
            self?.createWorkspace(server, root: root, path: path, sandbox: mode)
        }
        guard let sheet = controller.window else { return }
        remoteDirPicker = controller
        window.beginSheet(sheet) { [weak self] _ in self?.remoteDirPicker = nil }
        controller.loadHome()
    }

    private func createWorkspace(_ server: SavedServer, root: String, path: String, sandbox: String) {
        guard beginWorkspaceOperation("正在创建远端镜像…") else { return }
        workspaceCreatingHost = server.probeHost
        let client = workspaceClient
        let existing = config.workspaces?.first { $0.probeHost == server.probeHost && $0.remotePath == path }
        var args = ["create", "--mirror-root", root, "--server-name=\(server.name)",
                    "--host=\(server.probeHost)", "--remote-path", path, "--sandbox", sandbox]
        if config.workspaceMagpieScope == "project",
           workspaceMagpieStatus?.mcpRegistered == true, workspaceMagpieStatus?.pluginRegistered == true {
            args.append("--magpie-attach")
        }
        let arguments = args
        client.perform({
            if let existing, try client.mirrorPathExists(existing.localPath) {
                throw WorkspaceFailure(message: "该远端目录已有镜像：\(existing.localPath)")
            }
            return try client.run(WorkspaceCreateResult.self, arguments, timeout: 200)
        }) { [weak self] result in
            guard let self else { return }
            defer { self.workspaceCreatingHost = nil }
            switch result {
            case .success(let created):
                let mirror = created.workspace
                var candidate = self.config
                var list = candidate.workspaces ?? []
                list.removeAll { $0.id == mirror.id || $0.localPath == mirror.localPath }
                list.append(mirror)
                candidate.workspaces = list
                if let error = self.persistConfig(candidate) {
                    self.endWorkspaceOperation("镜像已创建，但配置保存失败", notes: [error])
                    return
                }
                self.reloadWorkspaceList()
                self.refreshWorkspaceSizes()
                self.endWorkspaceOperation("已创建镜像 \(mirror.name)", notes: [
                    created.docsError.map { "首次刷新规则失败，可用「刷新规则」重试：\($0)" },
                    Self.magpieProjectNote(created.magpie),
                ])
            case .failure(let error):
                self.endWorkspaceOperation("创建镜像失败", notes: [error.localizedDescription])
            }
        }
    }

    @objc func onOpenWorkspaceFolder(_ sender: NSButton) {
        if let mirror = configuredWorkspace(sender) { openWorkspaceDirectory(mirror.localPath) }
    }

    @objc func onCopyWorkspacePath(_ sender: NSButton) {
        guard let mirror = configuredWorkspace(sender) else { return }
        let pasteboard = NSPasteboard.general
        pasteboard.clearContents()
        let copied = pasteboard.setString(mirror.localPath, forType: .string)
        actionLabel.stringValue = copied ? "已复制本机镜像路径" : "复制镜像路径失败"
        actionLabel.toolTip = nil
    }

    private func openWorkspaceDirectory(_ path: String) {
        if !NSWorkspace.shared.open(URL(fileURLWithPath: path, isDirectory: true)) {
            reportWorkspaceFeedback("Finder 无法打开 \(path)")
        }
    }

    @objc func onOpenRemoteTerminal(_ sender: NSButton) {
        guard let mirror = configuredWorkspace(sender) else { return }
        let client = workspaceClient
        client.perform({ try client.openRemoteTerminal(mirror) }) { [weak self] result in
            if case .failure(let error) = result {
                self?.reportWorkspaceFeedback("无法打开远端终端", notes: [error.localizedDescription])
            }
        }
    }

    @objc func onRefreshWorkspaceDocs(_ sender: NSButton) {
        guard let mirror = configuredWorkspace(sender), beginWorkspaceOperation("正在刷新镜像规则…") else { return }
        workspaceClient.request(WorkspaceOperationResult.self, ["refresh-docs", "--mirror", mirror.localPath]) { [weak self] result in
            switch result {
            case .success:
                self?.refreshWorkspaceSizes()
                self?.endWorkspaceOperation("已刷新 \(mirror.name) 的规则")
            case .failure(let error):
                self?.endWorkspaceOperation("刷新规则失败", notes: [error.localizedDescription])
            }
        }
    }

    @objc func onClearWorkspaceCache(_ sender: NSButton) {
        if let mirror = configuredWorkspace(sender) { confirmClearCaches([mirror], all: false) }
    }

    @objc func onClearAllWorkspaceCaches() {
        confirmClearCaches(config.workspaces ?? [], all: true)
    }

    private func confirmClearCaches(_ mirrors: [RemoteWorkspace], all: Bool) {
        guard !mirrors.isEmpty, window.attachedSheet == nil, beginWorkspaceOperation("正在读取缓存大小…") else { return }
        let client = workspaceClient
        let paths = mirrors.map(\.localPath)
        client.perform({ try client.stats(paths) }) { [weak self] result in
            guard let self else { return }
            switch result {
            case .failure(let error):
                self.endWorkspaceOperation("读取缓存大小失败", notes: [error.localizedDescription])
            case .success(let stats):
                let targets = stats.filter(\.exists)
                guard !targets.isEmpty else {
                    self.refreshWorkspaceSizes()
                    self.endWorkspaceOperation("没有可清理的本地镜像")
                    return
                }
                let cacheBytes = targets.reduce(Int64(0)) { $0 + $1.cacheBytes }
                let cacheSize = WorkspaceSizeFormatting.bytes(cacheBytes)
                let name = all ? "全部 \(targets.count) 个本地镜像" : mirrors[0].name
                let title = all ? "清空全部缓存" : "清理镜像缓存"
                self.confirmWorkspaceAction(title,
                    message: "清理 \(name) 中的本机缓存，预计释放 \(cacheSize) 的缓存文件。\n远端文件保留。",
                    button: all ? "清空缓存" : "清缓存") {
                    self.clearWorkspaceCaches(targets.map(\.mirrorPath))
                }
            }
        }
    }

    private func clearWorkspaceCaches(_ paths: [String]) {
        actionLabel.stringValue = "正在清理镜像缓存…"
        let client = workspaceClient
        client.perform({
            var freed: Int64 = 0
            var errors: [String] = []
            for path in paths {
                do {
                    let result = try client.run(WorkspaceOperationResult.self, ["clear-cache", "--mirror", path])
                    freed += result.freedBytes ?? 0
                } catch {
                    errors.append("\(path)：\(error.localizedDescription)")
                }
            }
            return (freed, errors)
        }) { [weak self] result in
            guard let self else { return }
            self.refreshWorkspaceSizes()
            switch result {
            case .success(let (freed, errors)):
                let summary = "已释放 \(WorkspaceSizeFormatting.bytes(freed))"
                let message = errors.isEmpty ? "缓存已清理 · \(summary)" : "\(errors.count) 个镜像清理失败 · \(summary)"
                self.endWorkspaceOperation(message, notes: errors)
            case .failure(let error):
                self.endWorkspaceOperation("清理缓存失败", notes: [error.localizedDescription])
            }
        }
    }

    @objc func onDeleteWorkspace(_ sender: NSButton) {
        guard let mirror = configuredWorkspace(sender), window.attachedSheet == nil,
              beginWorkspaceOperation("正在检查镜像占用…") else { return }
        let client = workspaceClient
        client.perform {
            guard try client.mirrorPathExists(mirror.localPath) else { return nil as (WorkspaceBusyResult, MirrorStats)? }
            let use = try client.run(WorkspaceBusyResult.self, ["check-busy", "--mirror", mirror.localPath], timeout: 20)
            let stats = try client.run(MirrorStats.self, ["stats", "--mirror", mirror.localPath])
            return (use, stats)
        } completion: { [weak self] result in
            guard let self else { return }
            switch result {
            case .failure(let error):
                self.endWorkspaceOperation("检查镜像失败", notes: [error.localizedDescription])
            case .success(let snapshot):
                self.confirmWorkspaceDeletion(mirror, snapshot: snapshot)
            }
        }
    }

    private func confirmWorkspaceDeletion(_ mirror: RemoteWorkspace, snapshot: (WorkspaceBusyResult, MirrorStats)?) {
        let notice = "此操作仅彻底删除本机镜像文件夹及缓存，绝不会删除或修改远端服务器上的任何文件。"
        let size = WorkspaceSizeFormatting.bytes(snapshot?.1.logicalBytes ?? 0)
        var lines = [
            "本机路径 \(mirror.localPath)",
            "预计释放 \(size)（含 cache/ 和 .ferret/）",
        ]
        if let (busy, _) = snapshot {
            if !busy.processes.isEmpty {
                let processes = busy.processes.map { "\($0.command)（PID \($0.pid)）" }.joined(separator: "、")
                lines.append("正在使用镜像的进程：\(processes)。建议先关闭使用该镜像的 Agent 或终端。")
            }
            if let detail = busy.detail { lines.append("进程检查提示：\(detail)") }
        } else {
            lines.append("本机镜像目录已缺失，将清理配置和 Magpie 项目登记。")
        }
        lines.append(notice)
        confirmWorkspaceAction("彻底删除镜像", message: lines.joined(separator: "\n\n"), button: "彻底删除") {
            self.deleteWorkspace(mirror, wasPresent: snapshot != nil)
        }
    }

    private func deleteWorkspace(_ mirror: RemoteWorkspace, wasPresent: Bool) {
        actionLabel.stringValue = "正在删除镜像…"
        let client = workspaceClient
        client.perform({
            if try client.mirrorPathExists(mirror.localPath) {
                guard wasPresent else { throw WorkspaceFailure(message: "镜像目录已重新出现，请重新检查后删除。") }
                let result = try client.run(WorkspaceOperationResult.self,
                                            ["delete", "--mirror", mirror.localPath, "--magpie-detach"], timeout: 180)
                return (deleted: true, freed: result.freedBytes ?? 0, note: Self.magpieProjectNote(result.magpie))
            }
            do {
                let result = try client.updateMagpieProject(mirror.localPath, attach: false)
                return (false, 0, Self.magpieProjectNote(result))
            } catch {
                return (false, 0, "Magpie 项目清理失败：\(error.localizedDescription)")
            }
        }) { [weak self] result in
            guard let self else { return }
            switch result {
            case .failure(let error):
                self.refreshWorkspaceSizes()
                self.endWorkspaceOperation("删除镜像失败", notes: [error.localizedDescription])
            case .success(let (deleted, freed, note)):
                var candidate = self.config
                candidate.workspaces?.removeAll { $0.id == mirror.id || $0.localPath == mirror.localPath }
                if let error = self.persistConfig(candidate) {
                    self.refreshWorkspaceSizes()
                    self.endWorkspaceOperation("镜像已删除，但配置保存失败", notes: [error, note])
                    return
                }
                self.reloadWorkspaceList()
                self.refreshWorkspaceSizes()
                let message = deleted ? "已彻底删除镜像" : "已清理缺失镜像记录"
                self.endWorkspaceOperation("\(message) \(mirror.name) · 本机已释放 \(WorkspaceSizeFormatting.bytes(freed))",
                                           notes: [note])
            }
        }
    }

    private func configuredWorkspace(_ sender: NSButton) -> RemoteWorkspace? {
        config.workspaces?.first { $0.localPath == sender.identifier?.rawValue }
    }

    private func confirmWorkspaceAction(_ title: String, message: String, button: String, confirm: @escaping () -> Void) {
        guard window.attachedSheet == nil else {
            endWorkspaceOperation("请关闭当前对话框后重试")
            return
        }
        let alert = NSAlert()
        alert.alertStyle = .warning
        alert.messageText = title
        alert.informativeText = message
        let proceed = alert.addButton(withTitle: button)
        proceed.hasDestructiveAction = true
        proceed.keyEquivalent = ""
        let cancel = alert.addButton(withTitle: "取消")
        cancel.keyEquivalent = "\u{1b}"
        alert.beginSheetModal(for: window) { [weak self] result in
            if result == .alertFirstButtonReturn { confirm() }
            else { self?.endWorkspaceOperation("已取消") }
        }
    }

    func beginWorkspaceOperation(_ message: String) -> Bool {
        guard !workspaceBusy else { return false }
        workspaceBusy = true
        actionLabel.stringValue = message
        actionLabel.toolTip = nil
        workspaceView?.updateControls(self)
        return true
    }

    func endWorkspaceOperation(_ message: String, notes: [String?] = []) {
        workspaceBusy = false
        workspaceView?.updateControls(self)
        reportWorkspaceFeedback(message, notes: notes)
    }

    func reportWorkspaceFeedback(_ message: String, notes: [String?] = []) {
        let details = notes.compactMap { $0 }.filter { !$0.isEmpty }
        actionLabel.stringValue = ([message] + details).joined(separator: " · ")
        actionLabel.toolTip = details.isEmpty ? nil : actionLabel.stringValue
    }

    static func magpieProjectNote(_ result: MagpieOperationResult?) -> String? {
        guard let result, !result.ok else { return nil }
        return "Magpie 项目登记操作未完成：\(result.detail.message ?? "请检查 Magpie 状态")"
    }
}
