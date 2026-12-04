import Cocoa

// MARK: - 进度条

final class QuotaProgressBar: NSView {
    var percent: Double = 0 { didSet { needsDisplay = true } }
    var tint: NSColor = Theme.barGreen { didSet { needsDisplay = true } }
    var trackColor: NSColor = Theme.progressTrack { didSet { needsDisplay = true } }

    override var isFlipped: Bool { true }

    override func draw(_ dirtyRect: NSRect) {
        let radius = min(bounds.height / 2, 3)
        trackColor.setFill()
        NSBezierPath(roundedRect: bounds, xRadius: radius, yRadius: radius).fill()
        let value = min(max(percent, 0), 100)
        guard value > 0 else { return }
        var fillRect = bounds
        fillRect.size.width = max(4, bounds.width * CGFloat(value / 100))
        tint.setFill()
        NSBezierPath(roundedRect: fillRect, xRadius: radius, yRadius: radius).fill()
    }

    override func viewDidChangeEffectiveAppearance() {
        super.viewDidChangeEffectiveAppearance()
        needsDisplay = true
    }
}

// MARK: - 额度卡片基类

class QuotaCardView: AdaptiveView {
    let title: String
    private let titleLabel = NSTextField(labelWithString: "")
    private let planBadge = BadgeView("")
    private let statusDot = AdaptiveView()
    private let statusLabel = NSTextField(labelWithString: "")
    private let bodyStack = NSStackView()
    private(set) var currentCard: QuotaCard?
    private(set) var currentNow = Date()
    private(set) var isLoading = false

    init(title: String) {
        self.title = title
        super.init(frame: .zero)
        fillColor = Theme.cardBG
        strokeColor = Theme.border
        radius = 10
        applyColors()
        translatesAutoresizingMaskIntoConstraints = false

        titleLabel.stringValue = title
        titleLabel.font = .systemFont(ofSize: 13, weight: .semibold)
        titleLabel.setContentCompressionResistancePriority(.required, for: .horizontal)
        planBadge.isHidden = true
        statusDot.radius = 3.5
        statusDot.translatesAutoresizingMaskIntoConstraints = false
        statusDot.applyColors()
        statusLabel.font = .systemFont(ofSize: 12, weight: .medium)
        statusLabel.lineBreakMode = .byTruncatingTail
        statusLabel.maximumNumberOfLines = 1
        statusLabel.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        let header = NSStackView(views: [titleLabel, planBadge, NSView(), statusDot, statusLabel])
        header.orientation = .horizontal
        header.alignment = .centerY
        header.spacing = 6
        header.translatesAutoresizingMaskIntoConstraints = false
        addSubview(header)

        bodyStack.orientation = .vertical
        bodyStack.alignment = .leading
        bodyStack.spacing = 5
        bodyStack.translatesAutoresizingMaskIntoConstraints = false
        addSubview(bodyStack)

        NSLayoutConstraint.activate([
            header.topAnchor.constraint(equalTo: topAnchor, constant: 11),
            header.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 12),
            header.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -12),
            statusDot.widthAnchor.constraint(equalToConstant: 7),
            statusDot.heightAnchor.constraint(equalToConstant: 7),
            bodyStack.topAnchor.constraint(equalTo: header.bottomAnchor, constant: 8),
            bodyStack.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 12),
            bodyStack.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -12),
            bodyStack.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -11),
        ])
    }

    required init?(coder: NSCoder) { fatalError() }

    func update(_ card: QuotaCard?, now: Date, loading: Bool = false) {
        currentCard = card
        currentNow = now
        isLoading = loading
        let planText = plan(for: card) ?? ""
        planBadge.label.stringValue = planText
        planBadge.isHidden = planText.isEmpty
        statusLabel.stringValue = card == nil ? (loading ? "读取中…" : "不可用") : QuotaFormatting.statusText(card)
        let quiet = card == nil || card?.status == .unavailable || card?.status == .unknown
        statusLabel.textColor = quiet ? Theme.mutedText : .labelColor
        statusLabel.toolTip = card.flatMap { value in
            value.errorCode.map { code in
                let message = QuotaFormatting.errorText(code, card: value.id)
                return value.source == .codexSession ? "实时查询失败：\(message)" : message
            }
        }
        statusDot.fillColor = QuotaFormatting.statusColor(card)
        statusDot.applyColors()
        for view in bodyStack.arrangedSubviews {
            bodyStack.removeArrangedSubview(view)
            view.removeFromSuperview()
        }
        buildBody(card: card, now: now)
    }

    func plan(for card: QuotaCard?) -> String? { nil }

    func buildBody(card: QuotaCard?, now: Date) {
        if card == nil, !isLoading { addText("暂无额度数据") }
    }

    var displayedStatusText: String { statusLabel.stringValue }
    var displayedStatusToolTip: String? { statusLabel.toolTip }

    func addBody(_ view: NSView, width: Bool = true) {
        view.translatesAutoresizingMaskIntoConstraints = false
        bodyStack.addArrangedSubview(view)
        if width { view.widthAnchor.constraint(equalTo: bodyStack.widthAnchor).isActive = true }
    }

    @discardableResult
    func addText(_ text: String, size: CGFloat = 12, color: NSColor = Theme.mutedText,
                 weight: NSFont.Weight = .regular) -> NSTextField {
        let label = textLabel(text, size: size, weight: weight, color: color)
        addBody(label)
        return label
    }

    func addFooter(_ card: QuotaCard?, now: Date) {
        guard let text = QuotaFormatting.sampleText(card, now: now) else { return }
        if let last = bodyStack.arrangedSubviews.last { bodyStack.setCustomSpacing(9, after: last) }
        addText(text, color: Theme.mutedText)
    }

    /// 一个额度窗口自成一组：组内紧凑，组与组之间留出呼吸。
    func addGroup(_ views: [NSView], spacing: CGFloat = 4) {
        let group = NSStackView(views: views)
        group.orientation = .vertical
        group.alignment = .leading
        group.spacing = spacing
        addBody(group)
        for view in views { view.widthAnchor.constraint(equalTo: group.widthAnchor).isActive = true }
        bodyStack.setCustomSpacing(10, after: group)
    }

    /// 在已加入的视图之后加大间距：组与组之间的呼吸。
    func addBreathingRoom(after view: NSView, _ spacing: CGFloat = 10) {
        bodyStack.setCustomSpacing(spacing, after: view)
    }

    /// 进度条：高度固定，填色按剩余比例语义化。
    func makeBar(_ percent: Double) -> QuotaProgressBar {
        let bar = QuotaProgressBar()
        bar.percent = percent
        bar.tint = Theme.barTint(for: percent)
        bar.translatesAutoresizingMaskIntoConstraints = false
        bar.heightAnchor.constraint(equalToConstant: 6).isActive = true
        return bar
    }

    func windowTitle(_ window: QuotaWindow, index: Int) -> String {
        let fallback = "窗口 \(index + 1)"
        let name = window.label?.trimmingCharacters(in: .whitespacesAndNewlines)
        return (name?.isEmpty == false ? name! : fallback)
    }

    /// 窗口标题行：名称 + 时长在左，剩余百分比在右。
    func windowHead(_ window: QuotaWindow, index: Int) -> NSStackView {
        let title = windowTitle(window, index: index)
        let duration = QuotaFormatting.duration(window.durationSeconds)
        var views: [NSView] = [textLabel(title, size: 12, weight: .medium)]
        if duration != "—" && duration != title {
            views.append(textLabel(duration, color: Theme.mutedText))
        }
        views.append(NSView())
        views.append(textLabel(QuotaFormatting.percent(window.remainingPercent), size: 12,
                               weight: .medium, monospaced: true))
        return horizontal(views, spacing: 4)
    }

    func addWindow(_ window: QuotaWindow, index: Int, now: Date) {
        var views: [NSView] = [windowHead(window, index: index), makeBar(window.remainingPercent ?? 0)]
        if let reset = QuotaFormatting.resetText(window.resetsAt, now: now) {
            views.append(textLabel(reset, color: Theme.mutedText))
        }
        addGroup(views)
    }

    /// 圆角内嵌块：套餐徽标行、充值赠金拆分条等。左右各留 10 pt，图标不贴框线。
    func makeStrip(_ content: NSView, horizontal inset: CGFloat = 10, vertical: CGFloat = 5) -> AdaptiveView {
        let strip = AdaptiveView()
        strip.fillColor = Theme.raisedBG
        strip.radius = 6
        strip.applyColors()
        content.translatesAutoresizingMaskIntoConstraints = false
        strip.addSubview(content)
        NSLayoutConstraint.activate([
            content.leadingAnchor.constraint(equalTo: strip.leadingAnchor, constant: inset),
            content.trailingAnchor.constraint(lessThanOrEqualTo: strip.trailingAnchor, constant: -inset),
            content.topAnchor.constraint(equalTo: strip.topAnchor, constant: vertical),
            content.bottomAnchor.constraint(equalTo: strip.bottomAnchor, constant: -vertical),
        ])
        return strip
    }

    func textLabel(_ text: String, size: CGFloat = 12, weight: NSFont.Weight = .regular,
                   color: NSColor = .labelColor, monospaced: Bool = false) -> NSTextField {
        let label = NSTextField(labelWithString: text)
        label.font = monospaced ? .monospacedDigitSystemFont(ofSize: size, weight: weight)
                                : .systemFont(ofSize: size, weight: weight)
        label.textColor = color
        label.lineBreakMode = .byTruncatingTail
        label.maximumNumberOfLines = 1
        label.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        return label
    }

    func horizontal(_ views: [NSView], spacing: CGFloat = 6) -> NSStackView {
        let row = NSStackView(views: views)
        row.orientation = .horizontal
        row.alignment = .centerY
        row.spacing = spacing
        return row
    }
}

// MARK: - DeepSeek

final class DeepSeekQuotaCardView: QuotaCardView {
    init() { super.init(title: "DeepSeek") }
    required init?(coder: NSCoder) { fatalError() }

    override func buildBody(card: QuotaCard?, now: Date) {
        guard let data = card?.deepSeek else {
            if !isLoading { addText("暂无余额数据") }
            addFooter(card, now: now)
            return
        }
        if data.balances.isEmpty { addText("暂无余额数据") }
        for balance in data.balances {
            // 醒目大号等宽金额：账户可用余额是这张卡唯一的主数字。
            let amount = textLabel(QuotaFormatting.amount(currency: balance.currency, raw: balance.total),
                                   size: 17, weight: .semibold)
            amount.font = .monospacedSystemFont(ofSize: 17, weight: .semibold)
            amount.setContentCompressionResistancePriority(.defaultHigh, for: .horizontal)
            addBody(amount)
            var metrics: [NSView] = []
            if !balance.toppedUp.isEmpty { metrics.append(metric("充值", balance.toppedUp)) }
            if !balance.granted.isEmpty { metrics.append(metric("赠金", balance.granted)) }
            if !metrics.isEmpty { addBody(makeStrip(metricRow(metrics), vertical: 4)) }
        }
        addFooter(card, now: now)
    }

    private func metric(_ name: String, _ value: String) -> NSView {
        horizontal([textLabel(name, color: Theme.mutedText),
                    textLabel(value, weight: .medium, monospaced: true)], spacing: 5)
    }

    private func metricRow(_ metrics: [NSView]) -> NSStackView {
        var views: [NSView] = []
        for (index, metric) in metrics.enumerated() {
            if index > 0 {
                let rule = AdaptiveView()
                rule.fillColor = Theme.border
                rule.applyColors()
                rule.translatesAutoresizingMaskIntoConstraints = false
                rule.widthAnchor.constraint(equalToConstant: 1).isActive = true
                rule.heightAnchor.constraint(equalToConstant: 12).isActive = true
                views.append(rule)
            }
            views.append(metric)
        }
        return horizontal(views, spacing: 10)
    }
}

// MARK: - Codex

final class CodexQuotaCardView: QuotaCardView {
    init() { super.init(title: "Codex") }
    required init?(coder: NSCoder) { fatalError() }

    override func plan(for card: QuotaCard?) -> String? {
        card?.codex?.plan?.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    override func buildBody(card: QuotaCard?, now: Date) {
        guard let data = card?.codex else {
            if !isLoading { addText("暂无额度数据") }
            addFooter(card, now: now)
            return
        }
        let subscription = QuotaFormatting.subscriptionLines(data, now: now)
        if !subscription.isEmpty {
            let lines = NSStackView(views: subscription.map { textLabel($0, color: Theme.mutedText) })
            lines.orientation = .vertical
            lines.alignment = .leading
            lines.spacing = 2
            let row = horizontal([makeSymbolView("calendar"), lines], spacing: 6)
            let strip = makeStrip(row)
            strip.toolTip = subscription.joined(separator: " · ")
            addBody(strip)
        }
        if data.sessionAccountVerified == false {
            addText("账号未核验", color: Theme.menuOrange, weight: .medium)
        }
        if let code = card?.errorCode, card?.source == .codexSession {
            addText("实时查询失败：\(QuotaFormatting.errorText(code, card: .codex))", color: .labelColor)
        }
        if data.windows.isEmpty { addText("暂无额度窗口") }
        for (index, window) in data.windows.enumerated() { addWindow(window, index: index, now: now) }
        addFooter(card, now: now)
    }
}

// MARK: - Antigravity

final class AntigravityQuotaCardView: QuotaCardView {
    init() { super.init(title: "Antigravity") }
    required init?(coder: NSCoder) { fatalError() }

    override func buildBody(card: QuotaCard?, now: Date) {
        guard let data = card?.antigravity else {
            if !isLoading { addText("暂无额度数据") }
            addFooter(card, now: now)
            return
        }
        if data.groups.isEmpty { addText("暂无额度数据") }
        for (groupIndex, group) in data.groups.enumerated() {
            let name = group.label.isEmpty ? "模型组 \(groupIndex + 1)" : group.label
            addText(name, color: Theme.mutedText, weight: .semibold)
            // 5 小时与周窗口并排成紧致双列，首屏信息密度更高、滚动更轻松。
            if group.buckets.count == 2 {
                let columns = NSStackView(views: group.buckets.enumerated()
                    .map { column($1, index: $0, now: now) })
                columns.orientation = .horizontal
                columns.alignment = .top
                columns.distribution = .fillEqually
                // 8 pt 列间距：350 pt 面板下每列 147 pt，跨年重置时间完整不截断。
                columns.spacing = 8
                addBody(columns)
                addBreathingRoom(after: columns)
            } else {
                for (index, bucket) in group.buckets.enumerated() { addWindow(bucket, index: index, now: now) }
            }
        }
        addFooter(card, now: now)
    }

    private func column(_ window: QuotaWindow, index: Int, now: Date) -> NSStackView {
        var views: [NSView] = [windowHead(window, index: index), makeBar(window.remainingPercent ?? 0)]
        if let reset = QuotaFormatting.resetText(window.resetsAt, now: now) {
            views.append(textLabel(reset, color: Theme.mutedText))
        }
        let stack = NSStackView(views: views)
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.spacing = 4
        for view in views { view.widthAnchor.constraint(equalTo: stack.widthAnchor).isActive = true }
        return stack
    }
}
