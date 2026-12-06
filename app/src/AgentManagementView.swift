import Cocoa

private final class AgentListDocument: NSView {
    override var isFlipped: Bool { true }
}

final class AgentManagementView: NSView {
    var onApply: ((String, String, Bool, AgentScope?) -> Void)?
    var onRefresh: (() -> Void)?
    var onSync: (() -> Void)?
    var onLegacyCleanup: (() -> Void)?
    var onClose: (() -> Void)?

    private let list = NSStackView()
    private let scroll = NSScrollView()
    private let feedback = makeLabel("", color: Theme.mutedText, truncating: .byTruncatingTail)
    private lazy var refresh = makeTintButton("刷新", target: self, action: #selector(refreshTapped), fill: .clear)
    private lazy var sync = makeTintButton("同步镜像", target: self, action: #selector(syncTapped))
    private lazy var cleanup = makeTintButton("解绑旧 Magpie", target: self, action: #selector(cleanupTapped), fill: .clear)
    private lazy var close = makeTintButton("关闭", target: self, action: #selector(closeTapped), fill: .clear)
    private var pendingScopes: [String: [String: AgentScope]] = [:]

    init() {
        super.init(frame: .zero)
        close.keyEquivalent = "\u{1b}"
        cleanup.isHidden = true
        feedback.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        feedback.setContentHuggingPriority(.defaultLow, for: .horizontal)

        let title = makeLabel("Agent 集成管理", size: 19, weight: .semibold)
        let header = workspaceHorizontal([title, NSView(), refresh])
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
        list.spacing = 5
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
        let origin = scroll.contentView.bounds.origin
        let agents = status?.agents ?? []
        list.arrangedSubviews.forEach { $0.removeFromSuperview() }
        for agent in agents {
            let managed = agent.managedFeatures
            let keys = ["remote"] + managed.keys.filter { $0 != "remote" }.sorted()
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
            let row = AgentManagementRow(agent: agent, preferred: preferred, controls: controls)
            append(row)
        }
        if agents.isEmpty {
            let text = status == nil && message == nil ? "正在读取 Agent 状态…" : "暂无 Agent 状态"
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

    func clearScopeSelection(for id: String, feature: String) {
        pendingScopes[id]?.removeValue(forKey: feature)
    }

    private func append(_ row: NSView) {
        list.addArrangedSubview(row)
        row.widthAnchor.constraint(equalTo: list.widthAnchor).isActive = true
    }

    @objc private func refreshTapped() { onRefresh?() }
    @objc private func syncTapped() { onSync?() }
    @objc private func cleanupTapped() { onLegacyCleanup?() }
    @objc private func closeTapped() { onClose?() }
}

private final class AgentManagementRow: GlassPlate {
    init(agent: AgentStatus, preferred: AgentScope?, controls: [NSView]) {
        super.init(radius: 10, fill: Theme.sheetRowBG, stroke: Theme.sheetRowBorder)
        identifier = NSUserInterfaceItemIdentifier("agent-" + agent.id)

        let name = makeLabel(agent.name, size: 13, weight: .semibold, truncating: .byTruncatingTail)
        name.toolTip = agent.name
        let subtitle = Self.summary(for: agent, scope: preferred)
        let info = makeLabel(subtitle, color: Theme.mutedText, truncating: .byTruncatingTail)
        let detailMessage = agent.detail.code == "TRUST_REQUIRED" ? "" : agent.detail.message
        info.toolTip = [subtitle, detailMessage].filter { !$0.isEmpty }.joined(separator: "\n")
        for label in [name, info] {
            label.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        }
        let labels = NSStackView(views: [name, info])
        labels.orientation = .vertical
        labels.alignment = .leading
        labels.spacing = 3

        let row = workspaceHorizontal([labels, NSView()] + controls, spacing: 12)
        pinView(row, in: self, horizontal: 12, vertical: 8)
    }

    required init?(coder: NSCoder) { fatalError() }

    private static func summary(for agent: AgentStatus, scope: AgentScope?) -> String {
        if !agent.installed { return "未安装" }
        if agent.detail.code == "CONFLICT" { return "配置冲突" }
        if agent.legacyMagpieDetected { return "发现旧集成" }
        guard agent.enabled else {
            if agent.supportedScopes.isEmpty { return "暂无可用范围" }
            if agent.supportedScopes == [.global] { return "已停用 · 仅支持全局" }
            return "已停用"
        }
        let mcp = agent.mcpScope.map { $0 == .project ? "项目" : "全局" } ?? "待同步"
        let hook = agent.hookScope.map { $0 == .project ? "项目" : "全局" } ?? "无配置"
        var values = agent.mcpScope != nil && agent.mcpScope == agent.hookScope
            ? ["\(mcp) MCP / Hook"] : ["MCP \(mcp)", "Hook \(hook)"]
        if scope == .project { values.append("\(agent.syncedMirrors)/\(agent.totalMirrors)") }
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
        if !primary && showFeature {
            let label = makeLabel(status.title, size: 11, color: Theme.mutedText)
            label.toolTip = status.detail.message.isEmpty ? status.name : status.detail.message
            label.setContentCompressionResistancePriority(.required, for: .horizontal)
            addArrangedSubview(label)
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
        if showScope { addArrangedSubview(scope) }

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

final class AgentManagementController: NSWindowController {
    let content = AgentManagementView()

    init() {
        let sheet = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 560, height: 380),
                             styleMask: [.titled], backing: .buffered, defer: false)
        sheet.title = "Agent 集成管理"
        super.init(window: sheet)
        let material = installWindowMaterial(in: sheet, material: .sheet)
        pinView(content, in: material, horizontal: 0, vertical: 0)
        content.onClose = { [weak sheet] in
            guard let sheet, let parent = sheet.sheetParent else { return }
            parent.endSheet(sheet)
        }
    }

    required init?(coder: NSCoder) { fatalError() }
}
