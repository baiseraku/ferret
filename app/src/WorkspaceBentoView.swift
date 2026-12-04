import Cocoa

/// 工作区概览双列 Bento 卡：左卡镜像根目录与总占用，右卡 Magpie 托管状态与范围。
/// 两卡等宽等高，把上半区压到一行，把空间还给镜像列表。
final class WorkspaceBentoView: NSView {
    let scope = NSPopUpButton(frame: .zero, pullsDown: false)
    private let rootLabel = makeLabel("", color: Theme.mutedText, truncating: .byTruncatingMiddle)
    private let totalLabel = makeLabel("正在读取镜像大小…", size: 17, weight: .semibold, monospaced: true)
    private let countLabel = makeLabel("", color: Theme.mutedText)
    private let magpieDot = AdaptiveView()
    private let magpieLabel = NSTextField(wrappingLabelWithString: "正在读取 Magpie 状态…")
    private let chooseRoot: NSButton
    private let openRoot: NSButton
    private let refreshSizes: NSButton
    private let registerMagpie: NSButton
    private let refreshMagpie: NSButton
    private let unregisterMagpie: NSButton

    init(target: AppDelegate) {
        chooseRoot = makeIconButton("folder.badge.gearshape", tooltip: "更改镜像根目录",
                                    target: target, action: #selector(AppDelegate.onChooseMirrorRoot))
        openRoot = makeIconButton("folder", tooltip: "在 Finder 打开镜像根目录",
                                  target: target, action: #selector(AppDelegate.onOpenMirrorRoot))
        refreshSizes = makeIconButton("arrow.clockwise", tooltip: "刷新镜像大小",
                                     target: target, action: #selector(AppDelegate.refreshWorkspaceSizes))
        registerMagpie = makeIconButton("plus.circle", tooltip: "一键添加到 Magpie",
                                        target: target, action: #selector(AppDelegate.onRegisterMagpie))
        refreshMagpie = makeIconButton("arrow.clockwise", tooltip: "刷新 Magpie 状态",
                                       target: target, action: #selector(AppDelegate.onRefreshMagpieStatus))
        unregisterMagpie = makeIconButton("minus.circle", tooltip: "移除 Magpie 集成",
                                          target: target, action: #selector(AppDelegate.onUnregisterMagpie))
        super.init(frame: .zero)

        rootLabel.toolTip = nil
        totalLabel.setContentCompressionResistancePriority(.defaultHigh, for: .horizontal)
        magpieDot.radius = 3.5
        magpieDot.fillColor = .tertiaryLabelColor
        magpieDot.applyColors()
        magpieDot.translatesAutoresizingMaskIntoConstraints = false
        magpieLabel.font = .systemFont(ofSize: 12)
        magpieLabel.textColor = Theme.mutedText
        // 自然折行、不设行数上限：窄窗下宁可多一行，也不把「已导入」这类尾部状态裁掉。
        magpieLabel.maximumNumberOfLines = 0
        magpieLabel.lineBreakMode = .byWordWrapping
        magpieLabel.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)

        scope.addItems(withTitles: ["全局（所有 Agent）", "仅镜像项目"])
        scope.setAccessibilityLabel("Magpie 范围")
        scope.toolTip = "Magpie 范围：全局（所有已接入 Agent）或仅镜像项目"
        scope.font = .systemFont(ofSize: 12)
        scope.target = target
        scope.action = #selector(AppDelegate.onWorkspaceScopeChanged)
        scope.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        scope.translatesAutoresizingMaskIntoConstraints = false
        scope.heightAnchor.constraint(equalToConstant: 24).isActive = true

        let leftHead = headerRow("镜像根目录", [openRoot, chooseRoot, refreshSizes])
        let rightHead = headerRow("Magpie 统一托管", [registerMagpie, refreshMagpie, unregisterMagpie])
        let magpieRow = NSStackView(views: [magpieDot, magpieLabel])
        magpieRow.orientation = .horizontal
        magpieRow.alignment = .top
        magpieRow.spacing = 6

        let totalRow = NSStackView(views: [totalLabel, countLabel])
        totalRow.orientation = .horizontal
        totalRow.alignment = .firstBaseline
        totalRow.spacing = 8
        let left = card([leftHead, rootLabel, totalRow], stretch: true)
        let right = card([rightHead, magpieRow, scope], stretch: false)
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
            // 左 45% / 右 55%：右卡放 Magpie 长状态文案，左卡放路径与大号总占用。
            left.widthAnchor.constraint(equalTo: row.widthAnchor, multiplier: 0.45, constant: -5),
            right.widthAnchor.constraint(equalTo: row.widthAnchor, multiplier: 0.55, constant: -5),
            magpieDot.widthAnchor.constraint(equalToConstant: 7),
            magpieDot.heightAnchor.constraint(equalToConstant: 7),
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

    private func card(_ rows: [NSView], stretch: Bool) -> AdaptiveView {
        let view = AdaptiveView()
        view.fillColor = Theme.cardBG
        view.strokeColor = Theme.border
        view.radius = 10
        view.applyColors()
        view.translatesAutoresizingMaskIntoConstraints = false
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

    func selectScope(_ index: Int) { scope.selectItem(at: index) }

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

    func showMagpie(_ status: MagpieStatus?, error: String? = nil) {
        let dot: NSColor
        if let status {
            let hook = status.pluginRegistered ? "已导入" : "未导入"
            magpieLabel.stringValue = status.available
                ? "\(status.version ?? "Magpie") · ferret-remote \(status.mcpRegistrationLabel) · ferret-remote-guard \(hook)"
                : "未找到 Magpie CLI · MCP 与 Hook 状态不可用"
            let details = status.detail.keys.sorted().compactMap { key in status.detail[key].map { "\(key)  \($0)" } }
            magpieLabel.toolTip = ([magpieLabel.stringValue] + details).joined(separator: "\n")
            if !status.available {
                dot = Theme.bad
            } else if status.mcpRegistered || status.pluginRegistered {
                dot = Theme.accent
            } else {
                dot = Theme.menuOrange
            }
        } else {
            magpieLabel.stringValue = error == nil ? "正在读取 Magpie 状态…" : "Magpie 状态读取失败"
            magpieLabel.toolTip = error
            dot = .tertiaryLabelColor
        }
        magpieDot.fillColor = dot
        magpieDot.applyColors()
    }

    func updateControls(_ target: AppDelegate) {
        let idle = !target.workspaceBusy
        chooseRoot.isEnabled = idle
        refreshSizes.isEnabled = idle
        scope.isEnabled = idle
        refreshMagpie.isEnabled = idle
        registerMagpie.isEnabled = idle && target.workspaceMagpieStatus?.available == true
        unregisterMagpie.isEnabled = idle && (target.workspaceMagpieStatus?.mcpRegistered == true
                                              || target.workspaceMagpieStatus?.pluginRegistered == true)
    }
}
