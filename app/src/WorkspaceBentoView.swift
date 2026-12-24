import Cocoa

final class WorkspaceBentoView: NSView {
    private let rootLabel = makeLabel("", color: Theme.mutedText, truncating: .byTruncatingMiddle,
                                      font: .monospacedSystemFont(ofSize: 12, weight: .regular))
    private let totalLabel = makeLabel("正在读取镜像大小…", size: 17, weight: .semibold, monospaced: true)
    private let countLabel = makeLabel("", color: Theme.mutedText)
    private let chooseRoot: NSButton
    private let openRoot: NSButton
    private let refreshSizes: NSButton
    init(target: AppDelegate) {
        chooseRoot = makeIconButton("folder.badge.gearshape", tooltip: "更改镜像根目录",
                                    target: target, action: #selector(AppDelegate.onChooseMirrorRoot))
        openRoot = makeIconButton("folder", tooltip: "在 Finder 打开镜像根目录",
                                  target: target, action: #selector(AppDelegate.onOpenMirrorRoot))
        refreshSizes = makeIconButton("arrow.clockwise", tooltip: "刷新镜像大小",
                                     target: target, action: #selector(AppDelegate.refreshWorkspaceSizes))
        super.init(frame: .zero)

        rootLabel.toolTip = nil
        totalLabel.setContentCompressionResistancePriority(.defaultHigh, for: .horizontal)
        let leftHead = headerRow("镜像根目录", [openRoot, chooseRoot, refreshSizes])
        let totalRow = NSStackView(views: [totalLabel, countLabel])
        totalRow.orientation = .horizontal
        totalRow.alignment = .firstBaseline
        totalRow.spacing = 8
        let plate = card([leftHead, rootLabel, totalRow])
        pinView(plate, in: self, horizontal: 0, vertical: 0)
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

    private func card(_ rows: [NSView]) -> GlassPlate {
        let view = GlassPlate()
        let stack = NSStackView(views: rows)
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

    func updateControls(_ target: AppDelegate) {
        let idle = !target.workspaceBusy
        chooseRoot.isEnabled = idle
        refreshSizes.isEnabled = idle
    }
}
