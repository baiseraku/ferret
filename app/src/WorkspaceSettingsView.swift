import Cocoa

func workspaceHorizontal(_ views: [NSView], spacing: CGFloat = 8) -> NSStackView {
    let stack = NSStackView(views: views)
    stack.orientation = .horizontal
    stack.alignment = .centerY
    stack.spacing = spacing
    return stack
}

final class WorkspaceSettingsView: NSView {
    private let rootLabel = workspaceLabel("", color: .secondaryLabelColor)
    private let totalLabel = workspaceLabel("正在读取镜像大小…", size: 14, weight: .semibold)
    private let magpieLabel = workspaceLabel("正在读取 Magpie 状态…", color: .secondaryLabelColor)
    let scope = NSPopUpButton(frame: .zero, pullsDown: false)
    let showAll = NSButton(checkboxWithTitle: "显示全部服务器镜像", target: nil, action: nil)
    private let list = NSStackView()
    private var rows: [String: WorkspaceRowView] = [:]
    private let chooseRoot: NSButton
    private let createMirror: NSButton
    private let clearAll: NSButton
    private let registerMagpie: NSButton
    private let unregisterMagpie: NSButton
    private let refreshMagpie: NSButton

    init(target: AppDelegate) {
        chooseRoot = target.pill("更改目录…", #selector(AppDelegate.onChooseMirrorRoot))
        createMirror = target.pill("＋ 新建远端镜像", #selector(AppDelegate.onNewRemoteWorkspace), primary: true)
        clearAll = target.pill("清空全部缓存", #selector(AppDelegate.onClearAllWorkspaceCaches))
        registerMagpie = target.pill("一键添加到 Magpie", #selector(AppDelegate.onRegisterMagpie), primary: true)
        unregisterMagpie = target.pill("移除", #selector(AppDelegate.onUnregisterMagpie))
        refreshMagpie = target.pill("刷新状态", #selector(AppDelegate.onRefreshMagpieStatus))
        super.init(frame: .zero)

        for button in [createMirror, registerMagpie].compactMap({ $0 as? PillButton }) {
            button.fill = Theme.accent.blended(withFraction: 0.26, of: .black) ?? Theme.accent
            button.applyStyle()
        }
        rootLabel.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        let overview = workspaceCard([
            workspaceHorizontal([workspaceLabel("镜像根目录", weight: .semibold), rootLabel, NSView(), totalLabel]),
            workspaceHorizontal([
                chooseRoot,
                target.pill("在 Finder 打开", #selector(AppDelegate.onOpenMirrorRoot)),
                NSView(),
                target.pill("刷新大小", #selector(AppDelegate.refreshWorkspaceSizes)),
            ]),
        ])
        scope.addItems(withTitles: ["全局（所有已接入 Agent）", "仅镜像项目"])
        scope.setAccessibilityLabel("Magpie 范围")
        scope.target = target
        scope.action = #selector(AppDelegate.onWorkspaceScopeChanged)
        let magpie = workspaceCard([
            workspaceLabel("Magpie 统一托管", weight: .semibold),
            magpieLabel,
            workspaceHorizontal([scope, registerMagpie, refreshMagpie, unregisterMagpie]),
        ])

        showAll.target = target
        showAll.action = #selector(AppDelegate.reloadWorkspaceList)
        let header = workspaceHorizontal([
            workspaceLabel("远端镜像列表", weight: .semibold), NSView(), showAll, createMirror, clearAll,
        ])
        let scroll = makeList()
        scroll.heightAnchor.constraint(greaterThanOrEqualToConstant: 80).isActive = true
        let sections = NSStackView(views: [overview, magpie, header, scroll])
        sections.orientation = .vertical
        sections.alignment = .leading
        sections.spacing = 9
        sections.translatesAutoresizingMaskIntoConstraints = false
        addSubview(sections)
        NSLayoutConstraint.activate([
            sections.leadingAnchor.constraint(equalTo: leadingAnchor),
            sections.trailingAnchor.constraint(equalTo: trailingAnchor),
            sections.topAnchor.constraint(equalTo: topAnchor),
            sections.bottomAnchor.constraint(equalTo: bottomAnchor),
        ] + sections.arrangedSubviews.map { $0.widthAnchor.constraint(equalTo: sections.widthAnchor) })
    }

    required init?(coder: NSCoder) { fatalError() }

    private func makeList() -> NSScrollView {
        let scroll = BorderedScrollView()
        scroll.hasVerticalScroller = true
        scroll.drawsBackground = false
        let document = WorkspaceListDocument()
        document.fillColor = Theme.windowBG
        scroll.documentView = document
        document.translatesAutoresizingMaskIntoConstraints = false
        list.orientation = .vertical
        list.alignment = .leading
        list.spacing = 0
        list.translatesAutoresizingMaskIntoConstraints = false
        document.addSubview(list)
        NSLayoutConstraint.activate([
            document.leadingAnchor.constraint(equalTo: scroll.contentView.leadingAnchor),
            document.topAnchor.constraint(equalTo: scroll.contentView.topAnchor),
            document.widthAnchor.constraint(equalTo: scroll.contentView.widthAnchor),
            list.leadingAnchor.constraint(equalTo: document.leadingAnchor, constant: 10),
            list.trailingAnchor.constraint(equalTo: document.trailingAnchor, constant: -10),
            list.topAnchor.constraint(equalTo: document.topAnchor, constant: 4),
            list.bottomAnchor.constraint(equalTo: document.bottomAnchor, constant: -4),
        ])
        return scroll
    }

    func reload(_ workspaces: [RemoteWorkspace], target: AppDelegate) {
        let root = target.config.workspaceMirrorRoot
        rootLabel.stringValue = (root as NSString).abbreviatingWithTildeInPath
        rootLabel.toolTip = root
        scope.selectItem(at: target.config.workspaceMagpieScope == "project" ? 1 : 0)
        list.arrangedSubviews.forEach { $0.removeFromSuperview() }
        rows.removeAll()
        for workspace in workspaces {
            if !rows.isEmpty {
                let separator = AdaptiveView()
                separator.fillColor = Theme.border
                list.addArrangedSubview(separator)
                separator.heightAnchor.constraint(equalToConstant: 1).isActive = true
                separator.widthAnchor.constraint(equalTo: list.widthAnchor).isActive = true
            }
            let row = WorkspaceRowView(workspace, target: target)
            rows[workspace.localPath] = row
            list.addArrangedSubview(row)
            row.widthAnchor.constraint(equalTo: list.widthAnchor).isActive = true
        }
        if workspaces.isEmpty {
            let label = workspaceLabel(showAll.state == .on ? "还没有远端镜像" : "这台服务器还没有远端镜像",
                                       color: .secondaryLabelColor)
            list.addArrangedSubview(label)
            label.heightAnchor.constraint(equalToConstant: 50).isActive = true
            label.widthAnchor.constraint(lessThanOrEqualTo: list.widthAnchor).isActive = true
        }
        updateControls(target)
    }

    func updateSizes(_ stats: [MirrorStats]?, error: String? = nil) {
        totalLabel.stringValue = stats.map(WorkspaceSizeFormatting.total)
            ?? (error == nil ? "正在读取镜像大小…" : "镜像大小读取失败")
        if let stats {
            let bytes = stats.filter(\.exists).reduce(Int64(0)) { $0 + $1.allocatedBytes }
            totalLabel.toolTip = "实际分配空间 \(WorkspaceSizeFormatting.bytes(bytes))"
        } else {
            totalLabel.toolTip = error
        }
        let byPath = Dictionary(stats?.map { ($0.mirrorPath, $0) } ?? [], uniquingKeysWith: { first, _ in first })
        for (path, row) in rows { row.showStats(byPath[path], failed: error != nil) }
    }

    func showMagpie(_ status: MagpieStatus?, error: String? = nil) {
        if let status {
            let hook = status.pluginRegistered ? "已导入" : "未导入"
            magpieLabel.stringValue = status.available
                ? "\(status.version ?? "Magpie") · ferret-remote \(status.mcpRegistrationLabel) · ferret-remote-guard \(hook)"
                : "未找到 Magpie CLI · MCP 与 Hook 状态不可用"
            let details = status.detail.keys.sorted().compactMap { key in status.detail[key].map { "\(key)  \($0)" } }
            magpieLabel.toolTip = ([magpieLabel.stringValue] + details).joined(separator: "\n")
        } else {
            magpieLabel.stringValue = error == nil ? "正在读取 Magpie 状态…" : "Magpie 状态读取失败"
            magpieLabel.toolTip = error
        }
    }

    func updateControls(_ target: AppDelegate) {
        let idle = !target.workspaceBusy
        chooseRoot.isEnabled = idle
        scope.isEnabled = idle
        createMirror.isEnabled = idle && !(target.current?.probeHost.isEmpty ?? true)
        clearAll.isEnabled = idle && !(target.config.workspaces ?? []).isEmpty
        refreshMagpie.isEnabled = idle
        registerMagpie.isEnabled = idle && target.workspaceMagpieStatus?.available == true
        unregisterMagpie.isEnabled = idle && (target.workspaceMagpieStatus?.mcpRegistered == true
                                              || target.workspaceMagpieStatus?.pluginRegistered == true)
        for row in rows.values { row.setBusy(!idle) }
    }
}

private final class WorkspaceListDocument: AdaptiveView {
    override var isFlipped: Bool { true }
}

final class WorkspaceRowView: NSView {
    private let size = workspaceLabel("—", weight: .semibold)
    private let cache = workspaceLabel("", color: .secondaryLabelColor)
    private let open: NSButton
    private let refresh: NSButton
    private let clear: NSButton
    private let delete: NSButton
    private var exists: Bool?
    private var busy = false

    init(_ workspace: RemoteWorkspace, target: AppDelegate) {
        func button(_ title: String, _ action: Selector) -> NSButton {
            let button = target.pill(title, action, height: 25)
            button.identifier = NSUserInterfaceItemIdentifier(workspace.localPath)
            return button
        }
        open = button("打开目录", #selector(AppDelegate.onOpenWorkspaceFolder(_:)))
        refresh = button("刷新规则", #selector(AppDelegate.onRefreshWorkspaceDocs(_:)))
        clear = button("清缓存", #selector(AppDelegate.onClearWorkspaceCache(_:)))
        delete = button("彻底删除", #selector(AppDelegate.onDeleteWorkspace(_:)))
        super.init(frame: .zero)
        if let warning = delete as? PillButton {
            warning.labelColor = Theme.menuOrange
            warning.applyStyle()
        }
        let name = workspaceLabel(workspace.name, size: 13, weight: .semibold)
        let path = workspaceLabel("\(workspace.probeHost):\(workspace.remotePath)", color: .secondaryLabelColor)
        name.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        path.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        name.toolTip = workspace.localPath
        path.toolTip = path.stringValue
        let mode = WorkspaceSandbox(rawValue: workspace.sandbox)?.label ?? workspace.sandbox
        let badge = workspaceLabel(mode, weight: .medium)
        badge.setContentCompressionResistancePriority(.defaultHigh, for: .horizontal)
        let badgeView = AdaptiveView()
        badgeView.fillColor = Theme.hover
        badgeView.radius = 5
        workspacePin(badge, in: badgeView, horizontal: 6, vertical: 2)
        let copyPath = button("复制路径", #selector(AppDelegate.onCopyWorkspacePath(_:)))
        copyPath.toolTip = "复制本机镜像的绝对路径"
        let actions = workspaceHorizontal([
            open, copyPath, button("远端终端", #selector(AppDelegate.onOpenRemoteTerminal(_:))), refresh, clear, delete,
        ], spacing: 6)
        let body = NSStackView(views: [
            workspaceHorizontal([name, badgeView, NSView(), size]),
            workspaceHorizontal([path, NSView(), cache]),
            actions,
        ])
        body.orientation = .vertical
        body.alignment = .leading
        body.spacing = 4
        workspacePin(body, in: self, horizontal: 2, vertical: 8)
        for row in body.arrangedSubviews.prefix(2) {
            row.widthAnchor.constraint(equalTo: body.widthAnchor).isActive = true
        }
    }

    required init?(coder: NSCoder) { fatalError() }

    func showStats(_ stats: MirrorStats?, failed: Bool) {
        exists = stats?.exists
        size.stringValue = stats.flatMap { $0.exists ? WorkspaceSizeFormatting.bytes($0.logicalBytes) : nil } ?? "—"
        size.toolTip = stats.flatMap { $0.exists ? "实际分配空间 \(WorkspaceSizeFormatting.bytes($0.allocatedBytes))" : nil }
        cache.stringValue = stats.map(WorkspaceSizeFormatting.cache) ?? (failed ? "大小读取失败" : "正在读取…")
        setBusy(busy)
    }

    func setBusy(_ busy: Bool) {
        self.busy = busy
        open.isEnabled = exists != false
        refresh.isEnabled = !busy && exists != false
        clear.isEnabled = !busy && exists != false
        delete.isEnabled = !busy
    }
}

private func workspaceLabel(_ text: String, size: CGFloat = 12, weight: NSFont.Weight = .regular,
                            color: NSColor = .labelColor) -> NSTextField {
    let label = NSTextField(labelWithString: text)
    label.font = .systemFont(ofSize: size, weight: weight)
    label.textColor = color
    label.lineBreakMode = .byTruncatingMiddle
    label.setContentCompressionResistancePriority(.defaultHigh, for: .horizontal)
    return label
}

private func workspaceCard(_ views: [NSView]) -> NSView {
    let view = CardView(fill: Theme.windowBG, radius: 8)
    let stack = NSStackView(views: views)
    stack.orientation = .vertical
    stack.alignment = .leading
    stack.spacing = 6
    workspacePin(stack, in: view, horizontal: 10, vertical: 8)
    for row in views {
        row.widthAnchor.constraint(lessThanOrEqualTo: stack.widthAnchor).isActive = true
    }
    for row in views where row is NSStackView {
        row.widthAnchor.constraint(equalTo: stack.widthAnchor).isActive = true
    }
    return view
}

private func workspacePin(_ view: NSView, in container: NSView, horizontal: CGFloat, vertical: CGFloat) {
    view.translatesAutoresizingMaskIntoConstraints = false
    container.addSubview(view)
    NSLayoutConstraint.activate([
        view.leadingAnchor.constraint(equalTo: container.leadingAnchor, constant: horizontal),
        view.trailingAnchor.constraint(equalTo: container.trailingAnchor, constant: -horizontal),
        view.topAnchor.constraint(equalTo: container.topAnchor, constant: vertical),
        view.bottomAnchor.constraint(equalTo: container.bottomAnchor, constant: -vertical),
    ])
}

extension AppDelegate {
    func makeWorkspaceTab() -> NSView {
        let view = WorkspaceSettingsView(target: self)
        workspaceView = view
        return view
    }
}
