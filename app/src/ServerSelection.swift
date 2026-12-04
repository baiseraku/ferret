import Cocoa

extension AppDelegate {
    func reloadServerUI() {
        for view in serverListStack.arrangedSubviews { view.removeFromSuperview() }
        for (index, server) in config.servers.enumerated() {
            let row = ServerRowView()
            row.configure(name: server.name, sub: server.probeHost,
                          selected: index == config.selected)
            row.toolTip = server.probeHost
            row.onSelect = { [weak self] in self?.selectServer(index) }
            serverListStack.addArrangedSubview(row)
            row.widthAnchor.constraint(equalTo: serverListStack.widthAnchor).isActive = true
        }
        if config.servers.isEmpty {
            let empty = NSTextField(wrappingLabelWithString: "还没有服务器。\n点下方按钮添加 SSH 登录目标。")
            empty.font = .systemFont(ofSize: 12)
            empty.textColor = Theme.mutedText
            serverListStack.addArrangedSubview(empty)
            empty.widthAnchor.constraint(equalTo: serverListStack.widthAnchor).isActive = true
        }
        updateServerDots()
        updateHeader()
        for button in serverActionButtons { button.isEnabled = current != nil }
        if config.servers.isEmpty, let view = workspaceView { view.showAll.state = .on }
        reloadWorkspaceList()
        workspaceView?.updateControls(self)
        updateStatusBar()
    }

    /// 只有当前服务器做过 SSH 探测；其余条目保持中性点，不假装知道连通性。
    func updateServerDots() {
        let rows = serverListStack.arrangedSubviews.compactMap { $0 as? ServerRowView }
        let selected = currentServerIndex
        for (index, row) in rows.enumerated() {
            row.setReachable(index == selected ? sshReachable : nil)
        }
    }

    func updateHeader() {
        let server = current
        headerName.stringValue = server?.name ?? "未配置服务器"
        headerHost.stringValue = server?.probeHost ?? ""
        headerHostChip.isHidden = server == nil
        guard server != nil else {
            headerSub.stringValue = "添加 SSH 服务器后即可管理远端工作区"
            headerSub.toolTip = configLoadError
            return
        }
        let target: String
        if let preview = sshPreview {
            target = preview.target
        } else if !sshPreviewError.isEmpty {
            target = "无法解析 SSH 配置"
        } else {
            target = "解析 SSH 配置…"
        }
        headerSub.stringValue = target
        headerSub.toolTip = sshPreview.map {
            "HostName \($0.hostName)\nUser \($0.user.isEmpty ? "（默认）" : $0.user)\nPort \($0.port)\nIdentityFile \($0.identityFile)"
        } ?? (sshPreviewError.isEmpty ? nil : sshPreviewError)
    }

    func selectServer(_ index: Int) {
        guard index >= 0, index < config.servers.count else { return }
        var candidate = config
        candidate.selected = index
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
    }

    func showAction(_ message: String, detail: String? = nil) {
        actionLabel.stringValue = message
        actionLabel.toolTip = detail
    }
}
