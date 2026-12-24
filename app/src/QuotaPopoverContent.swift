import Cocoa

private final class QuotaCardsDocument: AdaptiveView {
    override var isFlipped: Bool { true }
}

final class QuotaPopoverViewController: NSViewController {
    /// 面板宽度：320–350 pt 区间内的 350 pt，四张卡的正文宽度 302 pt，
    /// Antigravity 双列每列 147 pt，最长跨年重置时间（实测 126 pt）完整不截断。
    static let popoverWidth: CGFloat = 350
    private enum Layout {
        static let outerInset: CGFloat = 8
        static let sectionSpacing: CGFloat = 7
        static let cardsTop: CGFloat = 5
    }

    private let header = PopoverHeaderView()
    private let connectionBar = ConnectionBarView()
    private var serverLabel: NSTextField { connectionBar.serverLabel }
    private var sshDot: AdaptiveView { connectionBar.sshDot }
    private var sshLabel: NSTextField { connectionBar.sshLabel }
    private var proxyDot: AdaptiveView { connectionBar.proxyDot }
    private var proxyModeLabel: NSTextField { connectionBar.proxyModeLabel }
    private var proxyStatusLabel: NSTextField { connectionBar.proxyStatusLabel }
    private let errorLabel = NSTextField(wrappingLabelWithString: "")
    private let viewport = QuotaScrollViewport()
    private var scroll: QuotaScrollView { viewport.scroll }
    private let document = QuotaCardsDocument()
    private let cardsStack = NSStackView()
    var switchStrip: CodexQuickSwitchStrip?
    let modelCard = QwenCardView()
    private(set) var cards: [QuotaCardView] = []
    private var errorHeight: NSLayoutConstraint!
    private var errorSpacing: NSLayoutConstraint!
    private var snapshot: QuotaSnapshot?
    private var isRefreshing = true
    private var fallbackSnapshot: QuotaSnapshot?
    private var hasLiveSnapshot = false
    private var verifiedCards = Set<String>()
    var screenHeight: CGFloat = NSScreen.main?.visibleFrame.height ?? 700
    private let now: () -> Date
    private var countdown: Timer?

    var isVisible = false

    func setPanelVisible(_ visible: Bool) {
        isVisible = visible
        modelCard.setVisible(visible && LocalModelPreference.enabled)
    }

    private func attachModelCard() {
        cardsStack.addArrangedSubview(modelCard)
        modelCard.widthAnchor.constraint(equalTo: cardsStack.widthAnchor).isActive = true
    }

    @objc private func updateModelPreference() {
        let enabled = LocalModelPreference.enabled
        guard enabled != (modelCard.superview != nil) else { return }
        if enabled {
            attachModelCard()
        } else {
            cardsStack.removeArrangedSubview(modelCard)
            modelCard.removeFromSuperview()
        }
        modelCard.setVisible(enabled && isVisible)
        refreshSize()
    }
    var isCountdownRunning: Bool { countdown != nil }
    func testStatus(_ id: String) -> String? { cards.first { $0.id == id }?.displayedStatusText }

    var onRefresh: (() -> Void)?
    var onShowWindow: (() -> Void)?
    var onQuit: (() -> Void)?
    var onSizeChange: ((NSSize) -> Void)?

    init(now: @escaping () -> Date = Date.init) {
        self.now = now
        super.init(nibName: nil, bundle: nil)
    }

    required init?(coder: NSCoder) { fatalError() }

    override func loadView() {
        let width = Self.popoverWidth
        let cardInset = QuotaScrollView.cardInset
        let root = AdaptiveView(frame: NSRect(x: 0, y: 0, width: width, height: 320))
        root.widthAnchor.constraint(equalToConstant: width).isActive = true
        view = root

        header.onRefresh = { [weak self] in
            if LocalModelPreference.enabled { self?.modelCard.refresh() }
            self?.onRefresh?()
        }
        header.onShowWindow = { [weak self] in self?.onShowWindow?() }
        header.onQuit = { [weak self] in self?.onQuit?() }
        root.addSubview(header)
        root.addSubview(connectionBar)

        errorLabel.font = .systemFont(ofSize: 12)
        errorLabel.textColor = Theme.menuOrange
        errorLabel.maximumNumberOfLines = 2
        errorLabel.lineBreakMode = .byTruncatingTail
        errorLabel.isHidden = true
        errorLabel.translatesAutoresizingMaskIntoConstraints = false
        root.addSubview(errorLabel)
        errorHeight = errorLabel.heightAnchor.constraint(equalToConstant: 0)
        errorSpacing = errorLabel.topAnchor.constraint(equalTo: connectionBar.bottomAnchor)

        scroll.drawsBackground = false
        scroll.hasVerticalScroller = true
        scroll.autohidesScrollers = true
        scroll.scrollerStyle = .overlay
        scroll.borderType = .noBorder
        scroll.documentView = document
        root.addSubview(viewport)
        document.translatesAutoresizingMaskIntoConstraints = false
        cardsStack.orientation = .vertical
        cardsStack.alignment = .leading
        cardsStack.spacing = 8
        cardsStack.translatesAutoresizingMaskIntoConstraints = false
        document.addSubview(cardsStack)
        if LocalModelPreference.enabled { attachModelCard() }
        NotificationCenter.default.addObserver(self, selector: #selector(updateModelPreference),
                                               name: LocalModelPreference.changed, object: nil)
        NSLayoutConstraint.activate([
            header.topAnchor.constraint(equalTo: root.topAnchor, constant: Layout.outerInset),
            // 13 pt：品牌剪影与右侧三个图标按钮离面板左右边缘都留出舒适边距。
            header.leadingAnchor.constraint(equalTo: root.leadingAnchor, constant: 13),
            header.trailingAnchor.constraint(equalTo: root.trailingAnchor, constant: -13),
            connectionBar.topAnchor.constraint(equalTo: header.bottomAnchor, constant: Layout.sectionSpacing),
            connectionBar.leadingAnchor.constraint(equalTo: root.leadingAnchor, constant: 12),
            connectionBar.trailingAnchor.constraint(equalTo: root.trailingAnchor, constant: -12),
            errorHeight,
            errorSpacing,
            errorLabel.leadingAnchor.constraint(equalTo: root.leadingAnchor, constant: 12),
            errorLabel.trailingAnchor.constraint(equalTo: root.trailingAnchor, constant: -12),
            viewport.topAnchor.constraint(equalTo: errorLabel.bottomAnchor, constant: Layout.sectionSpacing),
            viewport.leadingAnchor.constraint(equalTo: root.leadingAnchor),
            viewport.trailingAnchor.constraint(equalTo: root.trailingAnchor),
            viewport.bottomAnchor.constraint(equalTo: root.bottomAnchor, constant: -cardInset),
            document.leadingAnchor.constraint(equalTo: scroll.contentView.leadingAnchor),
            document.topAnchor.constraint(equalTo: scroll.contentView.topAnchor),
            document.widthAnchor.constraint(equalTo: scroll.contentView.widthAnchor),
            cardsStack.leadingAnchor.constraint(equalTo: document.leadingAnchor, constant: cardInset),
            cardsStack.trailingAnchor.constraint(equalTo: document.trailingAnchor, constant: -cardInset),
            cardsStack.topAnchor.constraint(equalTo: document.topAnchor, constant: Layout.cardsTop),
            cardsStack.bottomAnchor.constraint(equalTo: document.bottomAnchor),
        ])
        updateCards(now())
        updateConnection(serverName: nil, sshText: "未配置服务器", sshOK: nil, proxy: nil)
        refreshSize()
    }

    func updateConnection(serverName: String?, sshText: String, sshOK: Bool?, proxy: ProxyHealthResult?) {
        let name = serverName ?? "未配置服务器"
        serverLabel.stringValue = name
        serverLabel.toolTip = name
        sshLabel.stringValue = serverName == nil ? "" : sshText
        sshDot.fillColor = sshOK == true ? Theme.accent : (sshOK == false ? Theme.bad : .tertiaryLabelColor)
        sshDot.applyColors()
        sshLabel.textColor = sshOK == nil ? Theme.mutedText : .labelColor

        var modeText = "代理"
        var statusText = "尚未检查"
        var detail = "代理尚未检查"
        if let proxy {
            var summary = proxy.compactSummary
            if let latency = proxy.latencyMs, !summary.contains("ms") { summary += " · \(latency) ms" }
            if proxy.kind == .none && proxy.summaryText == proxy.modeLabel {
                modeText = ""
                statusText = summary
            } else {
                modeText = proxy.modeLabel
                statusText = summary
            }
            detail = "\(proxy.modeLabel) · \(summary)\n\(proxy.detailText)"
            let color: NSColor
            switch proxy.kind {
            case .reachable: color = Theme.accent
            case .unreachable, .notRunning: color = Theme.bad
            case .checking, .none: color = .tertiaryLabelColor
            }
            proxyDot.fillColor = color
        } else {
            proxyDot.fillColor = .tertiaryLabelColor
        }
        proxyDot.applyColors()
        proxyModeLabel.stringValue = modeText
        proxyModeLabel.isHidden = modeText.isEmpty
        proxyModeLabel.toolTip = detail
        proxyStatusLabel.stringValue = statusText
        proxyStatusLabel.textColor = .labelColor
        proxyStatusLabel.toolTip = detail
        proxyStatusLabel.setAccessibilityLabel(detail)
    }

    func applyCache(_ snapshot: QuotaSnapshot?) {
        guard let snapshot, !hasLiveSnapshot else { return }
        if let current = self.snapshot {
            guard let old = current.generatedAt, let incoming = snapshot.generatedAt, incoming >= old else { return }
        }
        fallbackSnapshot = nil
        render(snapshot, live: false)
    }

    func apply(_ snapshot: QuotaSnapshot) {
        render(snapshot, live: true)
    }

    private func render(_ snapshot: QuotaSnapshot, live: Bool) {
        guard snapshot.isSupported else { return }
        if live {
            if snapshot.cards.contains(where: { !isPlaceholder($0) }) { hasLiveSnapshot = true }
            if fallbackSnapshot == nil { fallbackSnapshot = self.snapshot }
            verifiedCards = Set(snapshot.cards.filter { !isPlaceholder($0) }.map(\.id))
        } else {
            verifiedCards.removeAll()
            fallbackSnapshot = nil
        }
        self.snapshot = snapshot
        errorLabel.isHidden = true
        errorHeight.constant = 0
        updateCards(now())
        refreshSize()
        if isVisible { startCountdown() }
    }

    func setLoading() {
        isRefreshing = true
        if fallbackSnapshot == nil { fallbackSnapshot = snapshot }
        errorLabel.isHidden = true
        errorHeight.constant = 0
        updateCards(now())
        refreshSize()
    }

    func finishRefreshing() {
        guard isRefreshing else { return }
        isRefreshing = false
        fallbackSnapshot = nil
        updateCards(now())
        refreshSize()
    }

    func showError(_ message: String) {
        errorLabel.stringValue = snapshot == nil ? message : "刷新失败，显示上次读取"
        errorLabel.toolTip = message
        errorLabel.isHidden = false
        isRefreshing = false
        fallbackSnapshot = nil
        updateCards(now())
        refreshSize()
    }

    func startCountdown() {
        countdown?.invalidate()
        guard isVisible, snapshot != nil else { return }
        let timer = Timer(timeInterval: 60, repeats: true) { [weak self] _ in
            guard let self else { return }
            self.updateCards(self.now())
            self.refreshSize()
        }
        RunLoop.main.add(timer, forMode: .common)
        countdown = timer
    }

    func stopCountdown() {
        countdown?.invalidate()
        countdown = nil
    }

    private func isPlaceholder(_ card: QuotaCard) -> Bool {
        card.status == .unavailable && card.checkedAt == nil && card.errorCode == nil
    }

    private func cardFor(_ incoming: QuotaCard) -> (QuotaCard?, Bool) {
        if incoming.requireLiveVerification, !verifiedCards.contains(incoming.id) {
            return (nil, isRefreshing)
        }
        if isRefreshing, isPlaceholder(incoming) {
            if let old = fallbackSnapshot?.card(incoming.id), !isPlaceholder(old) { return (old, false) }
            return (nil, true)
        }
        return (incoming, false)
    }

    private func updateCards(_ now: Date) {
        let origin = scroll.contentView.bounds.origin
        let incoming = snapshot?.cards ?? []
        if cards.map(\.id) != incoming.map(\.id) {
            let previous = Dictionary(uniqueKeysWithValues: cards.map { ($0.id, $0) })
            for card in cards {
                cardsStack.removeArrangedSubview(card)
                card.removeFromSuperview()
            }
            cards = incoming.map { previous[$0.id] ?? QuotaCardView(id: $0.id, title: $0.title) }
            for card in cards {
                cardsStack.insertArrangedSubview(card, at: cardsStack.arrangedSubviews.count - (modelCard.superview == nil ? 0 : 1))
                card.widthAnchor.constraint(equalTo: cardsStack.widthAnchor).isActive = true
            }
        }
        for (view, metadata) in zip(cards, incoming) {
            let (value, loading) = cardFor(metadata)
            view.update(value, now: now, loading: loading, metadata: metadata)
            if view.id == "codex", let switchStrip { view.addBody(switchStrip, spacingBefore: 8) }
        }
        view.layoutSubtreeIfNeeded()
        let maxY = max(0, document.frame.height - scroll.contentView.bounds.height)
        scroll.contentView.scroll(to: NSPoint(x: 0, y: min(max(origin.y, 0), maxY)))
        scroll.reflectScrolledClipView(scroll.contentView)
    }

    func refreshSize() {
        guard isViewLoaded else { return }
        errorHeight.constant = measuredErrorHeight()
        errorSpacing.constant = errorHeight.constant > 0 ? Layout.sectionSpacing : 0
        view.layoutSubtreeIfNeeded()
        let chrome = header.fittingSize.height + connectionBar.fittingSize.height
            + Layout.outerInset + 2 * Layout.sectionSpacing + QuotaScrollView.cardInset
            + errorSpacing.constant + errorHeight.constant
        let documentHeight = cardsStack.fittingSize.height + Layout.cardsTop
        let maxHeight = min(520, max(200, screenHeight - 32))
        let target = min(maxHeight, max(200, chrome + documentHeight))
        preferredContentSize = NSSize(width: Self.popoverWidth, height: target)
        let viewport = max(0, target - chrome)
        let maxOffset = max(0, documentHeight - viewport)
        let current = scroll.contentView.bounds.origin
        if current.y > maxOffset {
            scroll.contentView.scroll(to: NSPoint(x: 0, y: maxOffset))
            scroll.reflectScrolledClipView(scroll.contentView)
        }
        onSizeChange?(preferredContentSize)
    }

    func scrollToTop() {
        view.layoutSubtreeIfNeeded()
        scroll.contentView.scroll(to: .zero)
        scroll.reflectScrolledClipView(scroll.contentView)
    }

    private func measuredErrorHeight() -> CGFloat {
        guard !errorLabel.isHidden, !errorLabel.stringValue.isEmpty else { return 0 }
        let width = max(80, view.bounds.width - 24)
        let font = errorLabel.font ?? .systemFont(ofSize: 12)
        let rect = (errorLabel.stringValue as NSString).boundingRect(
            with: NSSize(width: width, height: .greatestFiniteMagnitude),
            options: [.usesLineFragmentOrigin, .usesFontLeading],
            attributes: [.font: font])
        let lineHeight = ceil(font.ascender - font.descender + font.leading)
        return min(ceil(rect.height), lineHeight * 2)
    }

    var testContentHeight: CGFloat { preferredContentSize.height }
    var testConnectionHeight: CGFloat { connectionBar.fittingSize.height }
    var testViewportHeight: CGFloat { scroll.contentView.bounds.height }
    var testDocumentHeight: CGFloat { document.frame.height }
    var testScrollOffset: CGPoint { scroll.contentView.bounds.origin }
    var testProxyStatusFits: Bool {
        let needed = (proxyStatusLabel.stringValue as NSString).size(
            withAttributes: [.font: proxyStatusLabel.font ?? .systemFont(ofSize: 12)]).width
        return proxyStatusLabel.frame.width + 0.5 >= needed
    }

    func testLayout() {
        view.frame.size = NSSize(width: Self.popoverWidth, height: preferredContentSize.height)
        view.layoutSubtreeIfNeeded()
    }

    func testSetScrollOffset(_ y: CGFloat) {
        let maxY = max(0, document.frame.height - scroll.contentView.bounds.height)
        scroll.contentView.scroll(to: NSPoint(x: 0, y: min(max(y, 0), maxY)))
        scroll.reflectScrolledClipView(scroll.contentView)
    }
}
