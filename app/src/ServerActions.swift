import Cocoa

final class ServerFormController: NSWindowController, NSTextFieldDelegate {
    private let existing: SavedServer?
    private let originalHost: String?
    private let lockedHost: Bool
    private let takenHosts: Set<String>
    private let onSave: (SavedServer) -> String?

    private let nameField = NSTextField(string: "")
    private let hostField = NSTextField(string: "")
    private let previewLabel = NSTextField(wrappingLabelWithString: "正在解析 SSH 配置…")
    private let feedback = NSTextField(wrappingLabelWithString: "")
    private let saveButton = NSButton(title: "保存", target: nil, action: nil)
    private var previewRequest = UUID()
    private var previewDebounce: Timer?

    init(existing: SavedServer?, lockedHost: Bool, takenHosts: Set<String>,
         onSave: @escaping (SavedServer) -> String?) {
        self.existing = existing
        originalHost = existing?.probeHost
        self.lockedHost = lockedHost
        self.takenHosts = takenHosts
        self.onSave = onSave
        let sheet = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 560, height: 300),
                             styleMask: [.titled], backing: .buffered, defer: false)
        sheet.title = existing == nil ? "添加服务器" : "编辑服务器"
        super.init(window: sheet)
        buildContent(in: sheet)
    }

    required init?(coder: NSCoder) { fatalError() }

    private func buildContent(in sheet: NSWindow) {
        nameField.stringValue = existing?.name ?? ""
        hostField.stringValue = existing?.probeHost ?? ""
        nameField.placeholderString = "如：实验室服务器"
        hostField.placeholderString = "如：lab-key 或 user@host"
        hostField.isEditable = !lockedHost
        hostField.isSelectable = true
        nameField.delegate = self
        hostField.delegate = self
        for field in [nameField, hostField] {
            field.font = .systemFont(ofSize: 13)
            field.heightAnchor.constraint(equalToConstant: 24).isActive = true
        }
        previewLabel.font = .monospacedSystemFont(ofSize: 12, weight: .regular)
        previewLabel.textColor = .secondaryLabelColor
        previewLabel.maximumNumberOfLines = 4
        previewLabel.lineBreakMode = .byWordWrapping
        previewLabel.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        feedback.font = .systemFont(ofSize: 12)
        feedback.textColor = Theme.bad
        feedback.maximumNumberOfLines = 2

        let lockNote = NSTextField(wrappingLabelWithString:
            lockedHost ? "已有镜像绑定或正在创建，只能修改显示名；新建服务器可换用别的别名。" : "")
        lockNote.font = .systemFont(ofSize: 12)
        lockNote.textColor = .secondaryLabelColor
        lockNote.isHidden = !lockedHost

        let openButton = NSButton(title: "打开 SSH 配置", target: self, action: #selector(openSSHConfig))
        let refreshButton = NSButton(title: "刷新预览", target: self, action: #selector(refreshPreviewAction))
        for button in [openButton, refreshButton] {
            button.bezelStyle = .rounded
            button.controlSize = .small
        }
        let cancel = NSButton(title: "取消", target: self, action: #selector(cancel))
        saveButton.target = self
        saveButton.action = #selector(save)
        saveButton.keyEquivalent = "\r"
        cancel.keyEquivalent = "\u{1b}"
        let buttons = NSStackView(views: [openButton, refreshButton, NSView(), cancel, saveButton])
        buttons.orientation = .horizontal
        buttons.alignment = .centerY
        buttons.spacing = 8

        func caption(_ text: String) -> NSTextField {
            let label = NSTextField(labelWithString: text)
            label.font = .systemFont(ofSize: 12, weight: .medium)
            label.textColor = .secondaryLabelColor
            return label
        }
        let stack = NSStackView(views: [
            caption("显示名"), nameField, caption("SSH 别名或登录目标"), hostField, lockNote,
            previewLabel, feedback, buttons,
        ])
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.spacing = 6
        stack.setCustomSpacing(12, after: lockNote)
        stack.setCustomSpacing(12, after: previewLabel)

        let content = AdaptiveView()
        content.fillColor = Theme.windowBG
        sheet.contentView = content
        stack.translatesAutoresizingMaskIntoConstraints = false
        content.addSubview(stack)
        NSLayoutConstraint.activate([
            stack.leadingAnchor.constraint(equalTo: content.leadingAnchor, constant: 20),
            stack.trailingAnchor.constraint(equalTo: content.trailingAnchor, constant: -20),
            stack.topAnchor.constraint(equalTo: content.topAnchor, constant: 18),
            stack.bottomAnchor.constraint(lessThanOrEqualTo: content.bottomAnchor, constant: -18),
            nameField.widthAnchor.constraint(equalTo: stack.widthAnchor),
            hostField.widthAnchor.constraint(equalTo: stack.widthAnchor),
            lockNote.widthAnchor.constraint(equalTo: stack.widthAnchor),
            previewLabel.widthAnchor.constraint(equalTo: stack.widthAnchor),
            feedback.widthAnchor.constraint(equalTo: stack.widthAnchor),
            buttons.widthAnchor.constraint(equalTo: stack.widthAnchor),
        ])
        sheet.initialFirstResponder = nameField
        if !currentHost().isEmpty { refreshPreview() }
    }

    func controlTextDidChange(_ notification: Notification) {
        previewRequest = UUID()
        previewDebounce?.invalidate()
        guard (notification.object as? NSTextField) === hostField else { return }
        let timer = Timer(timeInterval: 0.35, repeats: false) { [weak self] _ in
            self?.refreshPreview()
        }
        RunLoop.main.add(timer, forMode: .common)
        previewDebounce = timer
    }

    func controlTextDidEndEditing(_ notification: Notification) {
        guard (notification.object as? NSTextField) === hostField else { return }
        previewDebounce?.invalidate()
        refreshPreview()
    }

    deinit { previewDebounce?.invalidate() }

    private func currentHost() -> String {
        hostField.stringValue.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    private func validate() -> String? {
        if nameField.stringValue.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            return "请填写显示名"
        }
        let host = currentHost()
        if let error = validateSSHHost(host) { return error }
        if host != originalHost, takenHosts.contains(host) {
            return "已有服务器使用登录目标 \(host)"
        }
        return nil
    }

    @objc private func refreshPreviewAction() { refreshPreview() }

    private func refreshPreview() {
        previewDebounce?.invalidate()
        let request = UUID()
        previewRequest = request
        let host = currentHost()
        if let error = validateSSHHost(host) {
            previewLabel.stringValue = error
            return
        }
        previewLabel.stringValue = "正在读取 OpenSSH 解析结果…"
        let configMissing = !FileManager.default.fileExists(atPath: SSH_CONFIG)
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            let result: Result<SSHConfigPreview, Error>
            do {
                let output = try WorkspaceProcess.run(SSHCheck.executable, ["-G", host], timeout: 6)
                if output.status == 0,
                   let parsed = parseSSHConfigPreview(String(decoding: output.stdout, as: UTF8.self)) {
                    result = .success(parsed)
                } else {
                    result = .failure(WorkspaceFailure(message: output.failureMessage))
                }
            } catch {
                result = .failure(error)
            }
            DispatchQueue.main.async {
                guard let self, self.previewRequest == request else { return }
                switch result {
                case .success(let preview):
                    let user = preview.user.isEmpty ? "（默认用户）" : preview.user
                    var text = "HostName \(preview.hostName)\nUser \(user)    Port \(preview.port)\nIdentityFile \(preview.identityFile)"
                    if configMissing { text += "\n未找到 \(SSH_CONFIG)，当前按 OpenSSH 默认值解析。" }
                    self.previewLabel.stringValue = text
                case .failure(let error):
                    self.previewLabel.stringValue = "无法解析：\(error.localizedDescription)\n仍可保存，实际连接由 ssh 决定。"
                }
            }
        }
    }

    @objc private func openSSHConfig() {
        let url = URL(fileURLWithPath: SSH_CONFIG)
        if FileManager.default.fileExists(atPath: SSH_CONFIG) {
            NSWorkspace.shared.open(url)
            return
        }
        let alert = NSAlert()
        alert.messageText = "尚未创建 SSH 配置文件"
        alert.informativeText = "\(SSH_CONFIG) 不存在。请先创建并配置 Host 段，Ferret 不会改写这个文件。"
        alert.addButton(withTitle: "好")
        alert.runModal()
    }

    @objc private func save() {
        if let error = validate() {
            feedback.stringValue = error
            return
        }
        let host = currentHost()
        var server = existing ?? SavedServer(name: host, sshHost: host, probeHost: host)
        server.name = nameField.stringValue.trimmingCharacters(in: .whitespacesAndNewlines)
        if !lockedHost {
            server.probeHost = host
            server.sshHost = host
        }
        if let error = onSave(server) {
            feedback.stringValue = error
            return
        }
        dismiss()
    }

    @objc private func cancel() { dismiss() }

    private func dismiss() {
        guard let sheet = window else { return }
        sheet.sheetParent?.endSheet(sheet)
    }
}

extension AppDelegate {
    private func presentServerForm(existing: SavedServer?, index: Int?) {
        guard window.attachedSheet == nil else { return }
        if let index, !config.servers.indices.contains(index) { return }
        let creating = workspaceCreatingHost
        let locked = index.map { ServerConfigPlan.lockedHost(config: config, index: $0, creatingHost: creating) } ?? false
        let taken = Set(config.servers.enumerated()
            .filter { $0.offset != index }
            .map(\.element.probeHost))
        let form = ServerFormController(existing: existing, lockedHost: locked, takenHosts: taken) { [weak self] server in
            guard let self else { return "无法保存" }
            return ServerConfigPlan.submitting(server) {
                self.saveServer($0, editingIndex: index, original: existing)
            }
        }
        guard let sheet = form.window else { return }
        serverForm = form
        window.beginSheet(sheet) { [weak self] _ in self?.serverForm = nil }
    }

    @objc func onAddServer() { presentServerForm(existing: nil, index: nil) }

    @objc func onEditServer() {
        guard let index = currentServerIndex, let server = current else { return }
        presentServerForm(existing: server, index: index)
    }

    private func saveServer(_ server: SavedServer, editingIndex: Int?, original: SavedServer?) -> String? {
        switch ServerConfigPlan.saving(config: config, server: server, editingIndex: editingIndex,
                                       original: original, creatingHost: workspaceCreatingHost) {
        case .failure(let error):
            return error.message
        case .success(let candidate):
            if let error = persistConfig(candidate) { return error }
            reloadServerUI()
            refreshSSHPreview()
            refreshSSHStatus()
            refreshWorkspaceSizes()
            onRefreshMagpieStatus()
            showAction(server.name.isEmpty ? "服务器已保存" : "已保存服务器 \(server.name)")
            return nil
        }
    }

    @objc func onRemoveServer() {
        guard let index = currentServerIndex, let server = current, window.attachedSheet == nil else { return }
        let alert = NSAlert()
        alert.messageText = "从 Ferret 移除 \(server.name)？"
        alert.informativeText = "只删除 Ferret 配置中的这条服务器记录。\n不会修改 ~/.ssh/config，不会停止后台任务，也不会删除已有镜像或工作区。"
        alert.addButton(withTitle: "移除")
        alert.addButton(withTitle: "取消")
        guard alert.runModal() == .alertFirstButtonReturn else { return }
        switch ServerConfigPlan.removing(config: config, at: index, original: server) {
        case .failure(let error):
            showAction(error.message)
        case .success(let candidate):
            if let error = persistConfig(candidate) {
                showAction(error)
                return
            }
            sshReachable = nil
            sshDetail = ""
            sshPreview = nil
            sshPreviewError = ""
            reloadServerUI()
            refreshSSHPreview()
            refreshSSHStatus()
            refreshWorkspaceSizes()
            onRefreshMagpieStatus()
            showAction("已移除 \(server.name)；工作区、镜像和 SSH 配置保留")
        }
    }

    @objc func onRefreshSSH() {
        refreshSSHPreview()
        refreshSSHStatus()
    }
}
