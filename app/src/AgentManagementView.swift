import Cocoa

private final class AgentListDocument: NSView {
    override var isFlipped: Bool { true }
}

final class AgentManagementView: NSView {
    var onApply: ((String, String, Bool, AgentScope?) -> Void)?
    var onPreview: ((Bool) -> Void)?
    private weak var previewSwitch: NSSwitch?
    var onRefresh: (() -> Void)?
    var onSync: (() -> Void)?
    var onLegacyCleanup: (() -> Void)?
    var onClose: (() -> Void)?

    private let tabs = NSSegmentedControl(labels: ["Agent 集成", "技能库", "余额弹窗", "Herdr"], trackingMode: .selectOne,
                                          target: nil, action: nil)
    private let library = SkillLibraryView()
    private let herdrIDs = HerdrIDPreferences()
    private let list = NSStackView()
    private let scroll = NSScrollView()
    private let feedback = makeLabel("", color: Theme.mutedText, truncating: .byTruncatingTail)
    private lazy var refresh = makeTintButton("刷新", target: self, action: #selector(refreshTapped), fill: .clear)
    private lazy var sync = makeTintButton("同步镜像", target: self, action: #selector(syncTapped))
    private lazy var cleanup = makeTintButton("解绑旧 Magpie", target: self, action: #selector(cleanupTapped), fill: .clear)
    private lazy var close = makeTintButton("返回", target: self, action: #selector(closeTapped), fill: .clear)
    private var activeControls: [AgentFeatureControls] = []
    private var pendingScopes: [String: [String: AgentScope]] = [:]

    init() {
        super.init(frame: .zero)
        close.keyEquivalent = "\u{1b}"
        cleanup.isHidden = true
        feedback.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        feedback.setContentHuggingPriority(.defaultLow, for: .horizontal)

        tabs.selectedSegment = 0
        tabs.target = self
        tabs.action = #selector(switchTab)
        tabs.segmentStyle = .rounded
        tabs.setWidth(98, forSegment: 0)
        tabs.setWidth(76, forSegment: 1)
        tabs.setWidth(84, forSegment: 2)
        tabs.setWidth(68, forSegment: 3)
        let title = makeLabel("设置", size: 22, weight: .semibold)
        let header = workspaceHorizontal([title, tabs, NSView(), refresh], spacing: 16)
        let footer = workspaceHorizontal([feedback, NSView(), cleanup, sync, close])
        let stack = NSStackView(views: [header, scroll, footer])
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.spacing = 12
        stack.translatesAutoresizingMaskIntoConstraints = false
        addSubview(stack)

        configureList()
        NSLayoutConstraint.activate([
            stack.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 18),
            stack.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -18),
            stack.topAnchor.constraint(equalTo: topAnchor, constant: 16),
            stack.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -16),
            header.widthAnchor.constraint(equalTo: stack.widthAnchor),
            scroll.widthAnchor.constraint(equalTo: stack.widthAnchor),
            footer.widthAnchor.constraint(equalTo: stack.widthAnchor),
        ])
    }

    required init?(coder: NSCoder) { fatalError() }

    private func configureList() {
        let document = AgentListDocument()
        scroll.borderType = .noBorder
        scroll.drawsBackground = false
        scroll.hasVerticalScroller = true
        scroll.autohidesScrollers = true
        scroll.scrollerStyle = .overlay
        scroll.documentView = document
        document.translatesAutoresizingMaskIntoConstraints = false
        list.orientation = .vertical
        list.alignment = .leading
        list.spacing = 9
        list.translatesAutoresizingMaskIntoConstraints = false
        document.addSubview(list)
        NSLayoutConstraint.activate([
            document.topAnchor.constraint(equalTo: scroll.contentView.topAnchor),
            document.leadingAnchor.constraint(equalTo: scroll.contentView.leadingAnchor),
            document.widthAnchor.constraint(equalTo: scroll.contentView.widthAnchor),
            list.topAnchor.constraint(equalTo: document.topAnchor),
            list.leadingAnchor.constraint(equalTo: document.leadingAnchor),
            list.trailingAnchor.constraint(equalTo: document.trailingAnchor, constant: -2),
            list.bottomAnchor.constraint(equalTo: document.bottomAnchor),
        ])
    }

    func render(status: AgentStatusReply?, integrations: [String: AgentIntegration],
                features: [String: [String: AgentIntegration]] = [:], busy: Bool,
                message: String? = nil, allowChanges: Bool = true) {
        guard tabs.selectedSegment == 0 else { return }
        // Keep the pressed switch in place while its native tracking animation runs.
        if busy && !activeControls.isEmpty {
            activeControls.forEach { $0.suspendEditing() }
            previewSwitch?.isEnabled = false
            refresh.isEnabled = false
            sync.isEnabled = false
            cleanup.isEnabled = false
            feedback.stringValue = message ?? ""
            feedback.toolTip = message
            return
        }
        activeControls.removeAll()
        let origin = scroll.contentView.bounds.origin
        let agents = (status?.agents ?? []).filter(\.showsInSettings)
        list.arrangedSubviews.forEach { $0.removeFromSuperview() }
        if !agents.isEmpty {
            let supported = agents.filter { $0.managedFeatures["preview"] != nil }
            let enabled = supported.filter { $0.managedFeatures["preview"]?.enabled == true }
            if !supported.isEmpty {
                let toggle = NSSwitch()
                previewSwitch = toggle
                toggle.identifier = NSUserInterfaceItemIdentifier("agent-feature-preview")
                toggle.setAccessibilityLabel("文件预览 MCP 和技能")
                toggle.state = enabled.isEmpty ? .off : .on
                toggle.isEnabled = allowChanges && !busy
                toggle.target = self
                toggle.action = #selector(togglePreview)
                let partial = !enabled.isEmpty && supported.contains {
                    $0.installed && $0.managedFeatures["preview"]?.enabled != true
                }
                let hint = partial ? "部分已开启，关闭后再开启可统一配置" : "所有已安装的 Agent 共用预览 MCP 和技能"
                append(workspaceHorizontal([makeLabel("文件预览", size: 14, weight: .semibold),
                                            makeLabel(hint, size: 12, color: Theme.mutedText), NSView(), toggle]))
            }
            append(makeLabel("本机管理仅向可信 Agent 开放。协作 MCP 在「Agent 协作」中切换。",
                             size: 12, color: Theme.mutedText))
        }
        for agent in agents {
            let managed = agent.managedFeatures
            let keys = ["remote"] + managed.keys.filter { $0 != "remote" && $0 != "preview" }.sorted()
            let preferred = pendingScopes[agent.id]?["remote"]
                ?? agent.preferredScope(integration: integrations[agent.id])
            let controls = keys.compactMap { feature -> AgentFeatureControls? in
                guard let status = managed[feature] else { return nil }
                let scope = feature == "remote" ? preferred : (
                    pendingScopes[agent.id]?[feature] ?? status.preferredScope(integration: features[feature]?[agent.id]))
                let control = AgentFeatureControls(agent: agent, feature: feature, status: status, preferred: scope,
                                                   editable: allowChanges && !busy)
                control.onSelect = { [weak self] scope in
                    self?.pendingScopes[agent.id, default: [:]][feature] = scope
                    if status.enabled { self?.onApply?(agent.id, feature, true, scope) }
                }
                control.onToggle = { [weak self] enabled, scope in
                    self?.onApply?(agent.id, feature, enabled, scope)
                }
                return control
            }
            activeControls.append(contentsOf: controls)
            let row = AgentManagementRow(agent: agent, preferred: preferred, controls: controls)
            append(row)
        }
        if agents.isEmpty {
            let text = status == nil && message == nil ? "正在读取 Agent 状态…"
                : (status != nil ? "未检测到已安装的 Agent" : "暂无 Agent 状态")
            append(makeLabel(text, color: Theme.mutedText))
        }
        cleanup.isHidden = status?.legacyMagpieDetected != true
        cleanup.isEnabled = allowChanges && !busy
        refresh.isEnabled = !busy
        sync.isEnabled = allowChanges && !busy && agents.contains { agent in
            agent.enabled && agent.totalMirrors > 0
                && (integrations[agent.id]?.scope ?? agent.mcpScope ?? agent.defaultScope) == .project
        }
        feedback.stringValue = message ?? ""
        feedback.toolTip = message
        layoutSubtreeIfNeeded()
        scroll.contentView.scroll(to: origin)
        scroll.reflectScrolledClipView(scroll.contentView)
    }

    @objc private func togglePreview(_ sender: NSSwitch) { onPreview?(sender.state == .on) }

    func clearScopeSelection(for id: String, feature: String) {
        pendingScopes[id]?.removeValue(forKey: feature)
    }

    private func append(_ row: NSView) {
        list.addArrangedSubview(row)
        row.widthAnchor.constraint(equalTo: list.widthAnchor).isActive = true
    }

    override func viewDidUnhide() {
        super.viewDidUnhide()
        if tabs.selectedSegment == 1 { library.refresh() }
        if tabs.selectedSegment == 3 { herdrIDs.refresh() }
    }

    @objc private func switchTab() {
        activeControls.removeAll()
        let skills = tabs.selectedSegment == 1
        list.arrangedSubviews.forEach { $0.removeFromSuperview() }
        feedback.isHidden = tabs.selectedSegment != 0
        sync.isHidden = tabs.selectedSegment != 0
        refresh.isHidden = tabs.selectedSegment == 2
        cleanup.isHidden = true
        refresh.isEnabled = true
        scroll.contentView.scroll(to: .zero)
        if tabs.selectedSegment == 2 {
            append(BalancePreferences())
        } else if tabs.selectedSegment == 3 {
            herdrIDs.refresh()
            append(herdrIDs)
        } else if skills {
            library.refresh()
            append(library)
        } else {
            onRefresh?()
        }
    }

    @objc private func refreshTapped() {
        if tabs.selectedSegment == 1 { library.refresh() }
        else if tabs.selectedSegment == 3 { herdrIDs.refresh() }
        else { onRefresh?() }
    }
    @objc private func syncTapped() { onSync?() }
    @objc private func cleanupTapped() { onLegacyCleanup?() }
    @objc private func closeTapped() { onClose?() }
}

private final class AgentManagementRow: GlassPlate {
    init(agent: AgentStatus, preferred: AgentScope?, controls: [NSView]) {
        super.init(radius: 12, fill: Theme.sheetRowBG, stroke: Theme.sheetRowBorder)
        identifier = NSUserInterfaceItemIdentifier("agent-" + agent.id)

        let name = makeLabel(agent.name, size: 14, weight: .semibold, truncating: .byTruncatingTail)
        name.toolTip = agent.name
        let summary = Self.summary(for: agent, scope: preferred)
        let needsLabel = agent.installed && controls.count <= 2
        let subtitle = [needsLabel ? "远程工作区" : "", summary].filter { !$0.isEmpty }.joined(separator: " · ")
        let info = makeLabel(subtitle, color: Theme.mutedText, truncating: .byTruncatingTail)
        let detailMessage = agent.detail.code == "TRUST_REQUIRED" ? "" : agent.detail.message
        info.toolTip = [subtitle, detailMessage].filter { !$0.isEmpty }.joined(separator: "\n")
        for label in [name, info] {
            label.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        }
        let connected = agent.managedFeatures.values.contains { $0.enabled }
        let symbol = connected ? "checkmark.circle.fill" : "circle.dashed"
        let icon = NSImageView(image: NSImage(systemSymbolName: symbol,
            accessibilityDescription: connected ? "已启用集成" : "尚未启用") ?? NSImage())
        icon.contentTintColor = connected ? Theme.accent : .secondaryLabelColor
        icon.imageScaling = .scaleProportionallyDown
        icon.widthAnchor.constraint(equalToConstant: 16).isActive = true
        info.setContentCompressionResistancePriority(.init(200), for: .horizontal)
        name.setContentCompressionResistancePriority(.defaultHigh, for: .horizontal)
        let labels = workspaceHorizontal([icon, name, info], spacing: 8)
        let visible = controls.filter { !$0.isHidden }
        let row: NSStackView
        if controls.count > 1, let remote = visible.first {
            let top = workspaceHorizontal([labels, NSView(), remote])
            row = NSStackView(views: [top])
            row.orientation = .vertical
            row.alignment = .leading
            top.widthAnchor.constraint(equalTo: row.widthAnchor).isActive = true
            if visible.count > 1 {
                let extra = workspaceHorizontal(Array(visible.dropFirst()), spacing: 16)
                // Fixed slots keep switches aligned as status text changes.
                for control in extra.arrangedSubviews {
                    control.widthAnchor.constraint(equalToConstant: 123).isActive = true
                }
                row.addArrangedSubview(extra)
            }
            row.spacing = 10
        } else {
            row = workspaceHorizontal([labels, NSView()] + controls, spacing: 12)
        }
        pinView(row, in: self, horizontal: 15, vertical: 11)
    }

    required init?(coder: NSCoder) { fatalError() }

    private static func summary(for agent: AgentStatus, scope: AgentScope?) -> String {
        if !agent.installed { return "未安装" }
        if agent.detail.code == "CONFLICT" { return "配置冲突" }
        if agent.legacyMagpieDetected { return "发现旧集成" }
        guard agent.enabled else {
            if agent.supportedScopes.isEmpty { return "暂无可用范围" }
            return agent.supportedScopes == [.global] ? "仅全局" : ""
        }
        let mcp = agent.mcpScope.map { $0 == .project ? "项目" : "全局" } ?? "待同步"
        let hook = agent.hookScope.map { $0 == .project ? "项目" : "全局" } ?? "无配置"
        var values = agent.mcpScope != nil && agent.mcpScope == agent.hookScope && agent.mcpScope == scope
            ? [] : ["MCP \(mcp)", "Hook \(hook)"]
        if scope == .project { values.append("已同步 \(agent.syncedMirrors)/\(agent.totalMirrors)") }
        return values.joined(separator: " · ")
    }

}

private final class AgentFeatureControls: NSStackView {
    var onSelect: ((AgentScope) -> Void)?
    var onToggle: ((Bool, AgentScope?) -> Void)?

    private let scope = NSPopUpButton(frame: .zero, pullsDown: false)
    private let toggle = NSSwitch()
    private let status: AgentFeatureStatus
    private let fixedScope: AgentScope?
    private let editable: Bool
    private let installed: Bool

    init(agent: AgentStatus, feature: String, status: AgentFeatureStatus, preferred: AgentScope?, editable: Bool) {
        self.status = status
        self.editable = editable
        installed = agent.installed
        let primary = feature == "remote"
        fixedScope = !primary && status.supportedScopes.count == 1 ? status.supportedScopes.first : nil
        super.init(frame: .zero)
        orientation = .horizontal
        alignment = .centerY
        spacing = 5
        let showFeature = primary || installed || status.enabled
        if showFeature && (!primary || agent.managedFeatures.count > 2) {
            let title = status.title
            let label = makeLabel(title, color: Theme.mutedText)
            label.toolTip = status.detail.message.isEmpty ? status.name : status.detail.message
            label.setContentCompressionResistancePriority(.required, for: .horizontal)
            addArrangedSubview(label)
            if !primary && fixedScope != nil { addArrangedSubview(NSView()) }
        }

        scope.font = .systemFont(ofSize: 12)
        scope.autoenablesItems = false
        scope.setAccessibilityLabel("\(agent.name) \(status.title) 生效范围")
        scope.target = self
        scope.action = #selector(scopeChanged)
        let selected = preferred.flatMap { status.supportedScopes.contains($0) ? $0 : nil }
        if selected == nil { scope.addItem(withTitle: "选择范围") }
        for value in status.supportedScopes {
            scope.addItem(withTitle: value.label)
            scope.lastItem?.representedObject = value.rawValue
        }
        if let selected { scope.selectItem(withTitle: selected.label) }
        scope.isEnabled = editable && agent.installed
        let showScope = fixedScope == nil && agent.installed && !status.supportedScopes.isEmpty
        if showScope {
            scope.widthAnchor.constraint(equalToConstant: 112).isActive = true
            addArrangedSubview(scope)
        }

        toggle.identifier = NSUserInterfaceItemIdentifier("agent-feature-" + feature)
        toggle.setAccessibilityLabel("启用 \(agent.name) \(status.title)")
        toggle.controlSize = .small
        toggle.state = status.enabled ? .on : .off
        toggle.target = self
        toggle.action = #selector(toggled)
        updateToggle()
        if (!primary && showFeature) || showScope || status.enabled { addArrangedSubview(toggle) }
        detachesHiddenViews = true
        isHidden = arrangedSubviews.isEmpty
    }

    required init(coder: NSCoder) { fatalError() }

    private var selectedScope: AgentScope? {
        fixedScope ?? (scope.selectedItem?.representedObject as? String).flatMap(AgentScope.init(rawValue:))
    }

    func suspendEditing() {
        scope.isEnabled = false
        toggle.isEnabled = false
    }

    private func updateToggle() {
        toggle.isEnabled = editable && (status.enabled || (installed && selectedScope != nil))
    }

    @objc private func scopeChanged() {
        updateToggle()
        if let selectedScope { onSelect?(selectedScope) }
    }

    @objc private func toggled() {
        onToggle?(toggle.state == .on, selectedScope)
    }
}
