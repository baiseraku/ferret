import Cocoa

/// 远端镜像卡片行：顶部名称 + 权限微标 + 占用，中间等宽远端路径，底部分组轻按钮。
/// 主常用操作带底色与文字，次级操作收成纯图标按钮，破坏性删除独立靠右。
final class MainWorkspaceRowView: AdaptiveView {
    private let size = makeLabel("—", size: 13, weight: .semibold, monospaced: true)
    private let cache = makeLabel("", color: Theme.mutedText, monospaced: true)
    private let open: NSButton
    private let refresh: NSButton
    private let clear: NSButton
    private let delete: NSButton
    private var exists: Bool?
    private var busy = false

    init(_ workspace: RemoteWorkspace, target: AppDelegate) {
        // 主操作是带图标与文字的胶囊；次级操作收成纯图标按钮，靠 tooltip 与无障碍标签说明。
        // 五个带文字的胶囊在 780 pt 窄窗下放不下合规内边距，图标化之后行内留白才宽裕。
        func pill(_ title: String, _ symbol: String, _ action: Selector, tooltip: String) -> NSButton {
            let button = makeTintButton(title, symbol: symbol, target: target, action: action,
                                        fill: Theme.hover, height: 24, tooltip: tooltip)
            button.identifier = NSUserInterfaceItemIdentifier(workspace.localPath)
            return button
        }
        func icon(_ symbol: String, _ action: Selector, tooltip: String,
                  tint: NSColor = Theme.mutedText) -> NSButton {
            let button = makeIconButton(symbol, tooltip: tooltip, target: target, action: action, tint: tint)
            button.identifier = NSUserInterfaceItemIdentifier(workspace.localPath)
            return button
        }
        let terminal = pill("远端终端", "terminal", #selector(AppDelegate.onOpenRemoteTerminal(_:)),
                            tooltip: "在这台服务器上打开远端终端")
        open = pill("打开目录", "folder", #selector(AppDelegate.onOpenWorkspaceFolder(_:)),
                    tooltip: "在 Finder 打开本机镜像目录")
        let copyPath = icon("doc.on.doc", #selector(AppDelegate.onCopyWorkspacePath(_:)),
                            tooltip: "复制本机镜像的绝对路径")
        refresh = icon("arrow.clockwise", #selector(AppDelegate.onRefreshWorkspaceDocs(_:)),
                       tooltip: "从远端重新同步规则文件")
        clear = icon("eraser", #selector(AppDelegate.onClearWorkspaceCache(_:)),
                     tooltip: "清理这个镜像的本机缓存")
        delete = icon("trash", #selector(AppDelegate.onDeleteWorkspace(_:)),
                      tooltip: "彻底删除本机镜像（不动远端文件）", tint: Theme.menuRed)
        super.init(frame: .zero)

        fillColor = Theme.cardBG
        strokeColor = Theme.border
        radius = 10
        applyColors()
        translatesAutoresizingMaskIntoConstraints = false

        let name = makeLabel(workspace.name, size: 13, weight: .semibold)
        name.toolTip = workspace.localPath
        let mode = WorkspaceSandbox(rawValue: workspace.sandbox)?.label ?? workspace.sandbox
        let badge = BadgeView(mode)
        let path = makeLabel("\(workspace.probeHost):\(workspace.remotePath)", color: Theme.mutedText,
                             truncating: .byTruncatingMiddle,
                             font: .monospacedSystemFont(ofSize: 12, weight: .regular))
        path.toolTip = path.stringValue
        size.setContentCompressionResistancePriority(.defaultHigh, for: .horizontal)
        cache.setContentCompressionResistancePriority(.defaultHigh, for: .horizontal)

        let head = NSStackView(views: [name, badge, NSView(), size])
        head.orientation = .horizontal
        head.alignment = .centerY
        head.spacing = 8
        let middle = NSStackView(views: [path, NSView(), cache])
        middle.orientation = .horizontal
        middle.alignment = .centerY
        middle.spacing = 10
        let actions = NSStackView(views: [terminal, open, NSView(), copyPath, refresh, clear, NSView(), delete])
        actions.orientation = .horizontal
        actions.alignment = .centerY
        actions.spacing = 4
        actions.setCustomSpacing(10, after: open)
        actions.setCustomSpacing(10, after: clear)

        let body = NSStackView(views: [head, middle, actions])
        body.orientation = .vertical
        body.alignment = .leading
        body.spacing = 6
        body.setCustomSpacing(10, after: middle)
        body.translatesAutoresizingMaskIntoConstraints = false
        addSubview(body)
        NSLayoutConstraint.activate([
            body.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 12),
            body.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -12),
            body.topAnchor.constraint(equalTo: topAnchor, constant: 10),
            body.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -10),
            head.widthAnchor.constraint(equalTo: body.widthAnchor),
            middle.widthAnchor.constraint(equalTo: body.widthAnchor),
            actions.widthAnchor.constraint(equalTo: body.widthAnchor),
        ])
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
