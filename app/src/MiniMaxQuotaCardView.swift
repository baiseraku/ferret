import Cocoa

final class MiniMaxQuotaCardView: QuotaCardView {
    init() { super.init(title: "MiniMax") }

    required init?(coder: NSCoder) { fatalError() }

    override func buildBody(card: QuotaCard?, now: Date) {
        guard let data = card?.minimax else {
            if !isLoading { addText("暂无额度数据") }
            addFooter(card, now: now)
            return
        }
        for label in MiniMaxPresentation.missingGroupLabels(data) {
            addText("\(label) · 当前套餐未包含", color: Theme.mutedText)
        }
        // 只展示周额度：5 小时 / 24 小时的短窗口不再显示。
        let rows = MiniMaxPresentation.rows(data).filter { $0.window.id == "weekly" }
        if rows.isEmpty { addText("暂无周额度") }
        for row in rows { addWeekly(row, now: now) }
        addFooter(card, now: now)
    }

    private func addWeekly(_ row: MiniMaxPresentation.WindowRow, now: Date) {
        let window = row.window
        let groupLabel = row.shared ? "共享周额度" : row.groupLabel
        let title = "\(groupLabel) · \(MiniMaxPresentation.windowTitle(window))"
        let titleLabel = textLabel(title, size: 12, weight: .medium)
        titleLabel.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        let statusLabel = textLabel(MiniMaxPresentation.statusText(window), size: 12, weight: .medium, monospaced: true)
        statusLabel.setContentCompressionResistancePriority(.required, for: .horizontal)
        var views: [NSView] = [horizontal([titleLabel, NSView(), statusLabel])]
        if window.limitState != .unlimited {
            views.append(makeBar(window.limitState == .exhausted ? 0 : (window.remainingPercent ?? 0)))
        }
        if let counts = MiniMaxCountLayout.lines(window) {
            for line in counts {
                let label = textLabel(line, color: Theme.mutedText)
                label.toolTip = MiniMaxCountLayout.tooltip(window)
                views.append(label)
            }
        }
        if let boost = MiniMaxPresentation.boostText(window) {
            views.append(textLabel(boost, color: Theme.mutedText))
        }
        if let reset = QuotaFormatting.resetText(window.resetsAt, now: now) {
            views.append(textLabel(reset, color: Theme.mutedText))
        }
        addGroup(views)
    }
}

enum MiniMaxCountLayout {
    static func compact(_ window: MiniMaxWindow) -> String? {
        guard let remaining = window.remainingCount, let total = window.totalCount else { return nil }
        return "剩余 \(remaining) / \(total) 额度单位"
    }

    static func tooltip(_ window: MiniMaxWindow) -> String? {
        guard let remaining = window.remainingCount, let total = window.totalCount else { return nil }
        return "剩余 \(remaining) / 总量 \(total) 额度单位"
    }

    static func lines(_ window: MiniMaxWindow, maxWidth: CGFloat = 290) -> [String]? {
        guard let compact = compact(window), let remaining = window.remainingCount, let total = window.totalCount else { return nil }
        let font = NSFont.systemFont(ofSize: 12)
        let width = (compact as NSString).size(withAttributes: [.font: font]).width
        if width <= maxWidth { return [compact] }
        return ["剩余 \(remaining) 额度单位", "总量 \(total) 额度单位"]
    }
}
