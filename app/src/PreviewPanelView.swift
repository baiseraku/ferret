import AppKit

final class PreviewPanelView: NSView {
    private let title = makeLabel("", size: 15, weight: .semibold)
    private let source = makeLabel("", size: 11, weight: .semibold, color: Theme.accent)
    private let sourceBadge = GlassPlate(radius: GlassRadius.badge, fill: Theme.accentSoft, stroke: .clear)
    private let sessionLabel = makeLabel("", size: 11, weight: .medium, color: Theme.mutedText)
    private let sessionBadge = GlassPlate(radius: GlassRadius.badge)
    private let sessionBar = PreviewSessionBar()
    private let caption = NSTextField(wrappingLabelWithString: "")
    private let metadata = makeLabel("", size: 11, color: Theme.mutedText, monospaced: true)
    private let message = makeLabel("", size: 11, color: Theme.mutedText)
    private let infoBar = GlassPlate(radius: GlassRadius.telemetry)
    private let canvas = GlassPlate(radius: GlassRadius.card)
    private let filesCard = GlassPlate(radius: GlassRadius.card)
    private let files = PreviewFileList()
    let annotations = PreviewAnnotationSidebar()
    let annotationToolbar = PreviewAnnotationToolbar()
    private var controls: [Action: TintButton] = [:]
    private var zoomControls: NSView!
    private var normalControls: NSStackView!
    private var content: NSView?
    var onAction: ((Action) -> Void)?
    var onSelect: ((Int) -> Void)? { didSet { files.onSelect = onSelect } }
    var onRemove: ((Int) -> Void)? { didSet { files.onRemove = onRemove } }
    var onSelectSession: ((String?) -> Void)? { didSet { sessionBar.onSelectSession = onSelectSession } }
    var onRemoveSession: ((String) -> Void)? { didSet { sessionBar.onRemoveSession = onRemoveSession } }

    enum Action: CaseIterable {
        case zoomOut, zoomIn, zoomFit, zoomActual, annotate, refresh, reveal, open, copy, pin, clear

        var presentation: (symbol: String, label: String) {
            switch self {
            case .zoomOut: ("minus.magnifyingglass", "缩小 ⌘−")
            case .zoomIn: ("plus.magnifyingglass", "放大 ⌘+")
            case .zoomFit: ("arrow.up.left.and.arrow.down.right", "适配窗口 ⌘0")
            case .zoomActual: ("1.magnifyingglass", "实际大小")
            case .annotate: ("pencil.tip.crop.circle", "标注 ⌘E")
            case .refresh: ("arrow.clockwise", "刷新 ⌘R")
            case .reveal: ("folder", "在 Finder 显示")
            case .open: ("arrow.up.forward.app", "用默认应用打开")
            case .copy: ("doc.on.doc", "复制本机路径")
            case .pin: ("pin", "始终置顶")
            case .clear: ("trash", "清空列表")
            }
        }
    }

    init() {
        super.init(frame: .zero)
        let brand = NSImageView()
        brand.image = FerretIcon.statusBarImage()
        brand.contentTintColor = .labelColor
        brand.translatesAutoresizingMaskIntoConstraints = false
        NSLayoutConstraint.activate([
            brand.widthAnchor.constraint(equalToConstant: 18),
            brand.heightAnchor.constraint(equalToConstant: 18),
        ])

        for (index, action) in Action.allCases.enumerated() {
            let info = action.presentation
            let tint = action == .clear ? Theme.menuRed : NSColor.labelColor
            let button = makeIconButton(info.symbol, tooltip: info.label, target: self, action: #selector(clicked(_:)),
                                        tint: tint)
            button.tag = index
            if action == .pin { button.setButtonType(.pushOnPushOff) }
            controls[action] = button
        }
        func group(_ actions: [Action]) -> NSView {
            glassGroup(actions.compactMap { controls[$0] }.map { glassControl($0) }, spacing: 4)
        }
        zoomControls = group([.zoomOut, .zoomIn, .zoomFit, .zoomActual])
        let fileControls = group([.annotate, .refresh, .reveal, .open, .copy])
        let windowControls = group([.pin, .clear])
        pinView(source, in: sourceBadge, horizontal: 7, vertical: 2)
        source.setContentCompressionResistancePriority(.required, for: .horizontal)
        pinView(sessionLabel, in: sessionBadge, horizontal: 7, vertical: 2)
        sessionLabel.lineBreakMode = .byTruncatingTail
        sessionLabel.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        sessionBadge.isHidden = true
        sessionBar.isHidden = true
        title.lineBreakMode = .byTruncatingTail
        title.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)

        normalControls = workspaceHorizontal([zoomControls, fileControls, windowControls], spacing: 8)
        normalControls.detachesHiddenViews = true
        annotationToolbar.isHidden = true
        let header = workspaceHorizontal([brand, title, sourceBadge, sessionBadge, NSView(),
                                          normalControls, annotationToolbar], spacing: 8)
        header.setCustomSpacing(7, after: brand)
        header.detachesHiddenViews = true

        filesCard.wantsLayer = true
        filesCard.layer?.masksToBounds = true
        pinView(files, in: filesCard, horizontal: 6, vertical: 6)

        canvas.wantsLayer = true
        canvas.layer?.masksToBounds = true

        let body = workspaceHorizontal([filesCard, canvas, annotations], spacing: 10)
        body.alignment = .top
        body.detachesHiddenViews = true

        caption.font = .systemFont(ofSize: 12)
        caption.textColor = .labelColor
        caption.maximumNumberOfLines = 3
        caption.lineBreakMode = .byTruncatingTail
        caption.isSelectable = true
        caption.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        metadata.setContentHuggingPriority(.required, for: .horizontal)
        metadata.setContentCompressionResistancePriority(.required, for: .horizontal)

        let leftInfo = NSStackView(views: [caption, message])
        leftInfo.orientation = .vertical
        leftInfo.alignment = .leading
        leftInfo.spacing = 3
        leftInfo.detachesHiddenViews = true
        let infoRow = workspaceHorizontal([leftInfo, NSView(), metadata], spacing: 10)
        pinView(infoRow, in: infoBar, horizontal: 12, vertical: 7)

        let column = NSStackView(views: [header, sessionBar, body, infoBar])
        column.orientation = .vertical
        column.alignment = .leading
        column.spacing = 8
        column.detachesHiddenViews = true
        column.translatesAutoresizingMaskIntoConstraints = false
        addSubview(column)
        NSLayoutConstraint.activate([
            column.topAnchor.constraint(equalTo: topAnchor, constant: 34),
            column.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -12),
            column.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 12),
            column.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -12),
            header.widthAnchor.constraint(equalTo: column.widthAnchor),
            sessionBar.widthAnchor.constraint(equalTo: column.widthAnchor),
            body.widthAnchor.constraint(equalTo: column.widthAnchor),
            canvas.heightAnchor.constraint(equalTo: body.heightAnchor),
            filesCard.heightAnchor.constraint(equalTo: body.heightAnchor),
            annotations.heightAnchor.constraint(equalTo: body.heightAnchor),
            infoBar.widthAnchor.constraint(equalTo: column.widthAnchor),
        ])
    }

    required init?(coder: NSCoder) { fatalError() }

    func render(items: [PreviewItem], index: Int?, sessions: [PreviewSession],
                selectedSessionId: String?, pinned: Bool, reviewing: PreviewAnnotationExport? = nil) {
        let item = index.map { items[$0] }
        title.stringValue = reviewing?.title ?? item?.title ?? "文件预览"
        title.toolTip = reviewing?.url.path ?? item?.localPath
        source.stringValue = reviewing == nil ? (item?.source.label ?? "") : "标注"
        sourceBadge.isHidden = item == nil && reviewing == nil

        let multiSession = sessions.count > 1
        sessionBar.isHidden = !multiSession
        if multiSession {
            sessionBar.render(sessions: sessions, selectedSessionId: selectedSessionId)
        }
        let singleLabel = sessions.count == 1 ? sessions[0].label : nil
        let showHeaderBadge = reviewing == nil && !multiSession && item != nil
            && singleLabel != nil && singleLabel != PreviewSession.defaultLabel
        sessionLabel.stringValue = singleLabel ?? ""
        sessionBadge.isHidden = !showHeaderBadge
        sessionBadge.toolTip = singleLabel.map { "来自对话：\($0)" }

        caption.stringValue = reviewing == nil ? (item?.caption ?? "") : ""
        caption.isHidden = caption.stringValue.isEmpty
        caption.toolTip = item?.caption
        filesCard.isHidden = items.isEmpty || (reviewing == nil && items.count == 1)
        files.render(items: filesCard.isHidden ? [] : items, selected: reviewing == nil ? index : nil,
                     showSessionSubtitle: multiSession && selectedSessionId == nil)
        for action in [Action.reveal, .open, .copy] {
            controls[action]?.isEnabled = item != nil || reviewing != nil
        }
        controls[.refresh]?.isEnabled = item != nil && reviewing == nil
        controls[.clear]?.isEnabled = item != nil || reviewing != nil
        controls[.refresh]?.toolTip = item?.remoteLocation == nil ? "重新加载文件 ⌘R" : "刷新远端副本 ⌘R"
        let clearLabel = (multiSession && selectedSessionId != nil) ? "清空当前对话预览" : "清空全部预览"
        controls[.clear]?.toolTip = clearLabel
        controls[.clear]?.setAccessibilityLabel(clearLabel)
        setPinned(pinned)
        updateInfoBarVisibility()
    }

    func setPinned(_ pinned: Bool) {
        let label = pinned ? "取消始终置顶" : "始终置顶"
        controls[.pin]?.symbol = pinned ? "pin.fill" : "pin"
        controls[.pin]?.labelColor = pinned ? Theme.accent : .labelColor
        controls[.pin]?.state = pinned ? .on : .off
        controls[.pin]?.toolTip = label
        controls[.pin]?.setAccessibilityLabel(label)
    }

    func display(_ renderer: PreviewRenderer?, item: PreviewItem?) {
        content?.removeFromSuperview()
        content = renderer?.view
        if let content { pinView(content, in: canvas, horizontal: 1, vertical: 1) }
        zoomControls.isHidden = renderer?.supportsZoom != true
        setMetadata(renderer?.detail, item: item)
    }

    func mountTemporaryCanvas(_ preview: NSView) {
        pinView(preview, in: canvas, horizontal: 1, vertical: 1)
    }

    func setAnnotationAvailable(_ available: Bool) { controls[.annotate]?.isEnabled = available }

    func setAnnotationMode(_ editing: Bool) {
        let shown = editing ? annotationToolbar : normalControls!
        let hidden = editing ? normalControls! : annotationToolbar
        hidden.isHidden = true
        shown.isHidden = false
        if window?.isVisible == true && !NSWorkspace.shared.accessibilityDisplayShouldReduceMotion {
            shown.alphaValue = 0
            NSAnimationContext.runAnimationGroup { animation in
                animation.duration = 0.15
                shown.animator().alphaValue = 1
            }
        } else {
            shown.alphaValue = 1
        }
        setNavigationEnabled(!editing, in: files)
        setNavigationEnabled(!editing, in: sessionBar)
    }

    private func setNavigationEnabled(_ enabled: Bool, in view: NSView) {
        (view as? NSButton)?.isEnabled = enabled
        for child in view.subviews { setNavigationEnabled(enabled, in: child) }
    }

    func setAnnotationMetadata(_ export: PreviewAnnotationExport, detail: String?) {
        let size = ByteCountFormatter.string(fromByteCount: Int64(export.bytes), countStyle: .file)
        metadata.stringValue = [detail, size].compactMap { $0 }.joined(separator: " · ")
        metadata.isHidden = false
        updateInfoBarVisibility()
    }

    func setMetadata(_ detail: String?, item: PreviewItem?) {
        let size = item?.bytes.map { ByteCountFormatter.string(fromByteCount: $0, countStyle: .file) }
        metadata.stringValue = [detail, size].compactMap { $0 }.joined(separator: " · ")
        metadata.isHidden = metadata.stringValue.isEmpty
        updateInfoBarVisibility()
    }

    func feedback(_ text: String, refreshing: Bool = false) {
        message.stringValue = text
        message.toolTip = text
        message.isHidden = text.isEmpty
        if refreshing { controls[.refresh]?.isEnabled = false }
        updateInfoBarVisibility()
    }

    private func updateInfoBarVisibility() {
        infoBar.isHidden = caption.isHidden && message.isHidden && metadata.isHidden
    }

    @objc private func clicked(_ sender: NSButton) { onAction?(Action.allCases[sender.tag]) }
}
