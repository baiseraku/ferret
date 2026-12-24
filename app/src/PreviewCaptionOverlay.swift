import AppKit

/// Floating Liquid Glass caption HUD anchored to the bottom of the preview canvas.
final class PreviewCaptionOverlay: NSView {
    private let card = GlassSurface(radius: 16)
    private let captionIcon = NSImageView()
    private let meta = makeLabel("", size: 11, color: Theme.mutedText, monospaced: true, truncating: .byTruncatingMiddle)
    private let hideButton: TintButton
    private var topRow: NSStackView!
    private let scroll = NSScrollView()
    private let scrollDocument = CaptionScrollDocument()
    private let captionLabel = NSTextField(wrappingLabelWithString: "")
    private var cardWidth: NSLayoutConstraint!
    private var scrollHeight: NSLayoutConstraint!

    private let toggleChip = GlassSurface(radius: 13, interactive: true)
    private let showButton: TintButton

    private let metaPill = GlassSurface(radius: 12)
    private let metaPillLabel = makeLabel("", size: 11, color: Theme.mutedText, monospaced: true,
                                          truncating: .byTruncatingMiddle)

    private let toastPill = GlassSurface(radius: 12)
    private let toastLabel = makeLabel("", size: 11, weight: .medium, color: .labelColor,
                                       truncating: .byTruncatingTail)

    private var captionText = ""
    private var metadataText = ""
    private var feedbackText = ""
    private var isRefreshing = false
    private var feedbackClearWork: DispatchWorkItem?

    private(set) var isCaptionHiddenByUser = false
    private(set) var isEditingHidden = false

    var isExpandedCardVisible: Bool { !card.isHidden }
    var isCollapsedChipVisible: Bool { !toggleChip.isHidden }
    var isMetaPillVisible: Bool { !metaPill.isHidden }
    var isToastVisible: Bool { !toastPill.isHidden }
    var displayedCaption: String { captionText }
    var displayedMetadata: String { metadataText }
    var displayedFeedback: String { feedbackText }
    var hasCaption: Bool { !captionText.isEmpty }

    override var mouseDownCanMoveWindow: Bool { false }

    init() {
        hideButton = makeIconButton("chevron.down", tooltip: "隐藏图注 ⌘I", target: nil,
                                    action: #selector(hideClicked), tint: Theme.mutedText, size: 22)
        showButton = makeIconButton("text.bubble", tooltip: "显示图注 ⌘I", target: nil,
                                    action: #selector(showClicked), tint: .labelColor, size: 26)
        super.init(frame: .zero)
        translatesAutoresizingMaskIntoConstraints = false
        hideButton.target = self
        showButton.target = self
        showButton.setAccessibilityLabel("显示图注")
        hideButton.setAccessibilityLabel("隐藏图注")
        showButton.glassSurface = toggleChip

        setupExpandedCard()
        setupCollapsedChip()
        setupMetaPill()
        setupToastPill()
        updatePresentation()
    }

    required init?(coder: NSCoder) { fatalError() }

    private func setupExpandedCard() {
        applyFloatingStyle(card)
        captionIcon.image = NSImage(systemSymbolName: "text.bubble.fill", accessibilityDescription: nil)?
            .withSymbolConfiguration(.init(pointSize: 11, weight: .semibold))
        captionIcon.contentTintColor = Theme.accent
        captionIcon.translatesAutoresizingMaskIntoConstraints = false
        captionIcon.setContentHuggingPriority(.required, for: .horizontal)
        meta.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)

        topRow = workspaceHorizontal([captionIcon, meta, NSView(), hideButton], spacing: 6)

        captionLabel.font = .systemFont(ofSize: 12.5)
        captionLabel.textColor = .labelColor
        captionLabel.isSelectable = true
        captionLabel.lineBreakMode = .byWordWrapping
        captionLabel.translatesAutoresizingMaskIntoConstraints = false

        scroll.drawsBackground = false
        scroll.hasVerticalScroller = true
        scroll.autohidesScrollers = true
        scroll.scrollerStyle = .overlay
        scroll.documentView = scrollDocument
        scroll.translatesAutoresizingMaskIntoConstraints = false
        scrollDocument.translatesAutoresizingMaskIntoConstraints = false
        scrollDocument.addSubview(captionLabel)

        let stack = NSStackView(views: [topRow, scroll])
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.spacing = 6
        pinView(stack, in: card.body, horizontal: 14, vertical: 10)

        cardWidth = card.widthAnchor.constraint(equalToConstant: 360)
        cardWidth.priority = .defaultHigh
        scrollHeight = scroll.heightAnchor.constraint(equalToConstant: 18)
        scrollHeight.priority = .defaultHigh

        addSubview(card)
        let preferredMaxWidth = card.widthAnchor.constraint(lessThanOrEqualToConstant: 640)
        NSLayoutConstraint.activate([
            card.centerXAnchor.constraint(equalTo: centerXAnchor),
            card.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -12),
            card.leadingAnchor.constraint(greaterThanOrEqualTo: leadingAnchor, constant: 14),
            card.trailingAnchor.constraint(lessThanOrEqualTo: trailingAnchor, constant: -14),
            preferredMaxWidth,
            cardWidth,
            topRow.widthAnchor.constraint(equalTo: stack.widthAnchor),
            scroll.widthAnchor.constraint(equalTo: stack.widthAnchor),
            scrollHeight,
            scrollDocument.topAnchor.constraint(equalTo: scroll.contentView.topAnchor),
            scrollDocument.leadingAnchor.constraint(equalTo: scroll.contentView.leadingAnchor),
            scrollDocument.widthAnchor.constraint(equalTo: scroll.contentView.widthAnchor),
            captionLabel.topAnchor.constraint(equalTo: scrollDocument.topAnchor),
            captionLabel.bottomAnchor.constraint(equalTo: scrollDocument.bottomAnchor),
            captionLabel.leadingAnchor.constraint(equalTo: scrollDocument.leadingAnchor),
            captionLabel.trailingAnchor.constraint(equalTo: scrollDocument.trailingAnchor, constant: -2),
        ])
    }

    private func setupCollapsedChip() {
        applyFloatingStyle(toggleChip, shadowOpacity: 0.12, shadowRadius: 10)
        pinView(showButton, in: toggleChip.body, horizontal: 0, vertical: 0)
        addSubview(toggleChip)
        NSLayoutConstraint.activate([
            toggleChip.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -12),
            toggleChip.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -12),
        ])
    }

    private func setupMetaPill() {
        applyFloatingStyle(metaPill, shadowOpacity: 0.10, shadowRadius: 8)
        pinView(metaPillLabel, in: metaPill.body, horizontal: 10, vertical: 4)
        addSubview(metaPill)
        NSLayoutConstraint.activate([
            metaPill.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -12),
            metaPill.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -12),
            metaPill.leadingAnchor.constraint(greaterThanOrEqualTo: leadingAnchor, constant: 14),
        ])
    }

    private func setupToastPill() {
        applyFloatingStyle(toastPill, shadowOpacity: 0.12, shadowRadius: 10)
        pinView(toastLabel, in: toastPill.body, horizontal: 12, vertical: 5)
        addSubview(toastPill)
        NSLayoutConstraint.activate([
            toastPill.centerXAnchor.constraint(equalTo: centerXAnchor),
            toastPill.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -12),
            toastPill.leadingAnchor.constraint(greaterThanOrEqualTo: leadingAnchor, constant: 14),
            toastPill.trailingAnchor.constraint(lessThanOrEqualTo: trailingAnchor, constant: -14),
        ])
    }

    private func applyFloatingStyle(_ surface: GlassSurface, shadowOpacity: Float = 0.16, shadowRadius: CGFloat = 14) {
        surface.body.fillColor = Theme.floatingCaptionWash
        surface.body.strokeColor = Theme.floatingCaptionRim
        surface.wantsLayer = true
        surface.shadow = NSShadow()
        surface.layer?.shadowColor = NSColor.black.cgColor
        surface.layer?.shadowOpacity = shadowOpacity
        surface.layer?.shadowRadius = shadowRadius
        surface.layer?.shadowOffset = CGSize(width: 0, height: -3)
    }

    func setCaption(_ text: String?) {
        let trimmed = (text ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        let changed = trimmed != captionText
        captionText = trimmed
        captionLabel.stringValue = trimmed
        captionLabel.toolTip = trimmed.isEmpty ? nil : trimmed
        if changed { scroll.contentView.scroll(to: .zero); scroll.reflectScrolledClipView(scroll.contentView) }
        updatePresentation()
        needsLayout = true
    }

    func setMetadata(_ text: String) {
        metadataText = text
        meta.stringValue = text
        meta.isHidden = text.isEmpty
        metaPillLabel.stringValue = text
        updatePresentation()
    }

    func setFeedback(_ text: String, refreshing: Bool = false) {
        feedbackClearWork?.cancel()
        feedbackClearWork = nil
        feedbackText = text
        isRefreshing = refreshing
        toastLabel.stringValue = text
        updatePresentation()
        if !text.isEmpty && !refreshing {
            let work = DispatchWorkItem { [weak self] in
                guard let self, !self.isRefreshing else { return }
                self.feedbackText = ""
                self.toastLabel.stringValue = ""
                self.updatePresentation()
            }
            feedbackClearWork = work
            DispatchQueue.main.asyncAfter(deadline: .now() + 2.6, execute: work)
        }
    }

    func setEditingHidden(_ hidden: Bool) {
        isEditingHidden = hidden
        updatePresentation()
    }

    func setCaptionHiddenByUser(_ hidden: Bool) {
        isCaptionHiddenByUser = hidden
        updatePresentation()
    }

    func toggleCaptionVisibility() {
        guard hasCaption else { return }
        setCaptionHiddenByUser(!isCaptionHiddenByUser)
    }

    private func updatePresentation() {
        if isEditingHidden {
            card.isHidden = true
            toggleChip.isHidden = true
            metaPill.isHidden = true
            toastPill.isHidden = true
            return
        }
        let showCard = hasCaption && !isCaptionHiddenByUser
        let showChip = hasCaption && isCaptionHiddenByUser
        let showToast = !feedbackText.isEmpty && !showCard
        let showMetaPill = !hasCaption && !metadataText.isEmpty && !showToast

        card.isHidden = !showCard
        toggleChip.isHidden = !showChip
        metaPill.isHidden = !showMetaPill
        toastPill.isHidden = !showToast

        if showCard {
            if !feedbackText.isEmpty {
                meta.stringValue = feedbackText
                meta.textColor = Theme.accent
                meta.isHidden = false
            } else {
                meta.stringValue = metadataText
                meta.textColor = Theme.mutedText
                meta.isHidden = metadataText.isEmpty
            }
            updateCaptionHeight()
        }
    }

    override func layout() {
        super.layout()
        updateCaptionHeight()
    }

    private func updateCaptionHeight() {
        guard !card.isHidden, !captionText.isEmpty else { return }
        let maxCardWidth = max(220, min(640, bounds.width > 0 ? bounds.width - 28 : 560))
        let singleLine = ceil(captionLabel.cell?.cellSize(
            forBounds: NSRect(x: 0, y: 0, width: 10000, height: 100)
        ).width ?? 0)
        let headerWidth = ceil(topRow.fittingSize.width)
        let targetCardWidth = min(maxCardWidth, max(headerWidth + 28, singleLine + 34))
        cardWidth.constant = targetCardWidth
        let contentWidth = max(160, targetCardWidth - 30)
        captionLabel.preferredMaxLayoutWidth = contentWidth
        let measured = ceil(captionLabel.cell?.cellSize(
            forBounds: NSRect(x: 0, y: 0, width: contentWidth, height: 1000)
        ).height ?? 18)
        scrollHeight.constant = max(18, min(112, measured + 2))
    }

    override func hitTest(_ point: NSPoint) -> NSView? {
        let local = convert(point, from: superview)
        for view in [toastPill, card, toggleChip, metaPill] where !view.isHidden {
            if view.frame.contains(local) {
                return view.hitTest(local)
            }
        }
        return nil
    }

    @objc private func hideClicked() { setCaptionHiddenByUser(true) }
    @objc private func showClicked() { setCaptionHiddenByUser(false) }

    deinit { feedbackClearWork?.cancel() }
}

private final class CaptionScrollDocument: NSView {
    override var isFlipped: Bool { true }
}
