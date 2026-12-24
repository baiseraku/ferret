import Cocoa

// MARK: - 额度卡片基类

final class UnifiedQuotaCardView: GlassPlate {
    private let components: [QuotaCardComponent]
    let id: String
    var title: String { titleLabel.stringValue }
    private let titleLabel = NSTextField(labelWithString: "")
    private let planBadge = BadgeView("")
    private let statusDot = AdaptiveView()
    private let statusLabel = NSTextField(labelWithString: "")
    private let bodyStack = NSStackView()
    private(set) var currentCard: QuotaCard?
    private(set) var currentNow = Date()
    private(set) var isLoading = false

    init(id: String, title: String = "", components: [QuotaCardComponent] = QuotaCardComponents.standard) {
        self.id = id
        self.components = components
        super.init()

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

    func update(_ card: QuotaCard?, now: Date, loading: Bool = false, metadata: QuotaCard? = nil) {
        currentCard = card
        currentNow = now
        isLoading = loading
        let configuration = metadata ?? card
        if let configuration { titleLabel.stringValue = configuration.title }
        let planText = card?.plan?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        planBadge.label.stringValue = planText
        planBadge.isHidden = planText.isEmpty
        statusLabel.stringValue = card == nil ? (loading ? "读取中…" : "不可用") : QuotaFormatting.statusText(card)
        let quiet = card == nil || card?.status == .unavailable || card?.status == .unknown
        statusLabel.textColor = quiet ? Theme.mutedText : .labelColor
        statusLabel.toolTip = card.flatMap { value in
            guard let message = value.errorMessage ?? value.errorCode.map(QuotaFormatting.errorText) else { return nil }
            return value.errorPrefix.map { "\($0)：\(message)" } ?? message
        }
        statusDot.fillColor = QuotaFormatting.statusColor(card)
        statusDot.applyColors()
        for view in bodyStack.arrangedSubviews {
            bodyStack.removeArrangedSubview(view)
            view.removeFromSuperview()
        }
        let payload = card?.payload ?? QuotaPayload()
        for component in components { component.render(payload, into: self, now: now) }
        if !loading, !components.contains(where: { $0.hasQuota(payload) }) {
            addText(configuration?.emptyMessage ?? "暂无额度数据")
        }
        if let card, card.status == .fresh, card.fromCache == false, card.sampleStyle != .previous,
           statusLabel.stringValue == "可用", let time = QuotaFormatting.timeText(card.sampledAt, now: now) {
            statusLabel.stringValue = "可用 · " + time
            statusLabel.toolTip = QuotaFormatting.sampleText(card, now: now)
        } else {
            addFooter(card, now: now)
        }
    }

    var displayedStatusText: String { statusLabel.stringValue }
    var displayedStatusToolTip: String? { statusLabel.toolTip }

    func addBody(_ view: NSView, width: Bool = true, spacingBefore: CGFloat? = nil) {
        if let spacingBefore, let previous = bodyStack.arrangedSubviews.last {
            bodyStack.setCustomSpacing(spacingBefore, after: previous)
        }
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


typealias QuotaCardView = UnifiedQuotaCardView
