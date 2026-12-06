import Cocoa

/// 工作区概览双列 Bento 卡：左卡镜像根目录与总占用，右卡 Agent 集成。
/// 两卡等高，宽度按 45% / 55% 分配。
final class WorkspaceBentoView: NSView {
    private let rootLabel = makeLabel("", color: Theme.mutedText, truncating: .byTruncatingMiddle,
                                      font: .monospacedSystemFont(ofSize: 12, weight: .regular))
    private let totalLabel = makeLabel("正在读取镜像大小…", size: 17, weight: .semibold, monospaced: true)
    private let countLabel = makeLabel("", color: Theme.mutedText)
    private let agentLabel = NSTextField(wrappingLabelWithString: "正在读取 Agent 状态…")
    private let agentScopeLabel = makeLabel("默认仅镜像项目", color: Theme.mutedText)
    private let chooseRoot: NSButton
    private let openRoot: NSButton
    private let refreshSizes: NSButton
    private let manageAgents: NSButton

    init(target: AppDelegate) {
        chooseRoot = makeIconButton("folder.badge.gearshape", tooltip: "更改镜像根目录",
                                    target: target, action: #selector(AppDelegate.onChooseMirrorRoot))
        openRoot = makeIconButton("folder", tooltip: "在 Finder 打开镜像根目录",
                                  target: target, action: #selector(AppDelegate.onOpenMirrorRoot))
        refreshSizes = makeIconButton("arrow.clockwise", tooltip: "刷新镜像大小",
                                     target: target, action: #selector(AppDelegate.refreshWorkspaceSizes))
        manageAgents = makeTintButton("管理", target: target, action: #selector(AppDelegate.onOpenAgentManagement),
                                      fill: .clear, label: .labelColor, height: 26, tooltip: "打开 Agent 集成管理")
        super.init(frame: .zero)

        rootLabel.toolTip = nil
        totalLabel.setContentCompressionResistancePriority(.defaultHigh, for: .horizontal)
        agentLabel.font = .systemFont(ofSize: 14, weight: .medium)
        agentLabel.textColor = .labelColor
        agentLabel.maximumNumberOfLines = 0
        agentLabel.lineBreakMode = .byWordWrapping
        agentLabel.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)

        let leftHead = headerRow("镜像根目录", [openRoot, chooseRoot, refreshSizes])
        let rightHead = headerRow("Agent 集成管理", [manageAgents])
        let totalRow = NSStackView(views: [totalLabel, countLabel])
        totalRow.orientation = .horizontal
        totalRow.alignment = .firstBaseline
        totalRow.spacing = 8
        let left = card([leftHead, rootLabel, totalRow], stretch: true)
        let right = card([rightHead, agentLabel, agentScopeLabel], stretch: true)
        let row = NSStackView(views: [left, right])
        row.orientation = .horizontal
        row.alignment = .top
        row.distribution = .fill
        row.spacing = 10
        row.translatesAutoresizingMaskIntoConstraints = false
        addSubview(row)
        NSLayoutConstraint.activate([
            row.leadingAnchor.constraint(equalTo: leadingAnchor),
            row.trailingAnchor.constraint(equalTo: trailingAnchor),
            row.topAnchor.constraint(equalTo: topAnchor),
            row.bottomAnchor.constraint(equalTo: bottomAnchor),
            left.heightAnchor.constraint(equalTo: right.heightAnchor),
            left.widthAnchor.constraint(equalTo: row.widthAnchor, multiplier: 0.45, constant: -4.5),
            right.widthAnchor.constraint(equalTo: row.widthAnchor, multiplier: 0.55, constant: -5.5),
        ])
    }

    required init?(coder: NSCoder) { fatalError() }

    private func headerRow(_ title: String, _ buttons: [NSButton]) -> NSStackView {
        let row = NSStackView(views: [captionLabel(title), NSView()] + buttons.map { $0 as NSView })
        row.orientation = .horizontal
        row.alignment = .centerY
        row.spacing = 2
        row.setCustomSpacing(8, after: row.arrangedSubviews[0])
        return row
    }

    private func captionLabel(_ text: String) -> NSTextField {
        let label = makeLabel(text, weight: .medium, color: Theme.mutedText)
        label.setContentCompressionResistancePriority(.defaultHigh, for: .horizontal)
        return label
    }

    private func card(_ rows: [NSView], stretch: Bool) -> GlassPlate {
        let view = GlassPlate()
        var views = rows
        if stretch {
            let filler = NSView()
            filler.setContentHuggingPriority(.defaultLow, for: .vertical)
            views.append(filler)
        }
        let stack = NSStackView(views: views)
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.spacing = 6
        stack.distribution = .fill
        stack.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(stack)
        NSLayoutConstraint.activate([
            stack.leadingAnchor.constraint(equalTo: view.leadingAnchor, constant: 12),
            stack.trailingAnchor.constraint(equalTo: view.trailingAnchor, constant: -12),
            // 12 pt：右上角图标按钮离卡片边线留足余量，不贴在卡片内边线上。
            stack.topAnchor.constraint(equalTo: view.topAnchor, constant: 12),
            stack.bottomAnchor.constraint(equalTo: view.bottomAnchor, constant: -12),
        ])
        for row in rows { row.widthAnchor.constraint(equalTo: stack.widthAnchor).isActive = true }
        return view
    }

    func showRoot(_ path: String) {
        rootLabel.stringValue = (path as NSString).abbreviatingWithTildeInPath
        rootLabel.toolTip = path
    }

    func showTotal(_ stats: [MirrorStats]?, error: String?) {
        if let stats {
            // 大号等宽数字只放总占用，镜像个数退成次级文字，窄窗下两者都不会被截断。
            let mirrors = stats.filter(\.exists)
            let size = mirrors.reduce(Int64(0)) { $0 + $1.logicalBytes }
            let allocated = mirrors.reduce(Int64(0)) { $0 + $1.allocatedBytes }
            totalLabel.stringValue = WorkspaceSizeFormatting.bytes(size)
            countLabel.stringValue = "共 \(mirrors.count) 个镜像"
            totalLabel.toolTip = WorkspaceSizeFormatting.total(stats)
                + "\n实际分配空间 \(WorkspaceSizeFormatting.bytes(allocated))"
        } else {
            totalLabel.stringValue = error == nil ? "正在读取镜像大小…" : "镜像大小读取失败"
            countLabel.stringValue = ""
            totalLabel.toolTip = error
        }
    }

    func showAgents(_ status: AgentStatusReply?, error: String? = nil) {
        agentScopeLabel.stringValue = "默认\((status?.defaultScope ?? .project).label)"
        if let error {
            agentLabel.stringValue = "Agent 状态读取失败"
            agentLabel.toolTip = error
        } else if let status {
            let installed = status.agents.filter(\.installed).count
            let enabled = status.agents.filter(\.enabled).count
            agentLabel.stringValue = "已启用 \(enabled) / 已安装 \(installed)"
            agentLabel.toolTip = status.legacyMagpieDetected ? "发现旧集成，可打开管理面板解绑" : nil
        } else {
            agentLabel.stringValue = "正在读取 Agent 状态…"
            agentLabel.toolTip = nil
        }
    }

    func updateControls(_ target: AppDelegate) {
        let idle = !target.workspaceBusy
        chooseRoot.isEnabled = idle
        refreshSizes.isEnabled = idle
        manageAgents.isEnabled = idle
    }
}
