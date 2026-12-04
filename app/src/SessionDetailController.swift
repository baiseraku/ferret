import Cocoa

final class SessionDetailController: NSWindowController {
    private let itemPath: String
    private let onClean: () -> Void
    private let textView = NSTextView()

    init(inspect: SessionInspectResult, includeArtifacts: Bool,
         onClean: @escaping () -> Void) {
        self.itemPath = inspect.item.path
        self.onClean = onClean
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 760, height: 560),
                              styleMask: [.titled, .closable, .resizable],
                              backing: .buffered, defer: false)
        window.title = "会话详情 · \(SessionFormat.source(inspect.source))"
        window.isReleasedWhenClosed = false
        window.contentMinSize = NSSize(width: 620, height: 420)
        super.init(window: window)
        build(inspect, includeArtifacts: includeArtifacts)
    }

    required init?(coder: NSCoder) { fatalError() }

    private func build(_ inspect: SessionInspectResult, includeArtifacts: Bool) {
        guard let window else { return }
        let content = AdaptiveView()
        content.fillColor = Theme.windowBG
        content.applyColors()
        window.contentView = content

        let title = sessionLabel(inspect.item.title, size: 16, weight: .semibold)
        title.lineBreakMode = .byTruncatingTail
        title.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        title.toolTip = inspect.item.title
        let subtitle = sessionLabel(
            "\(SessionFormat.source(inspect.source))  ·  \(inspect.id)  ·  "
            + SessionFormat.bytes(inspect.totalBytes),
            color: .secondaryLabelColor)
        let header = NSStackView(views: [title, subtitle])
        header.orientation = .vertical
        header.alignment = .leading
        header.spacing = 2
        header.translatesAutoresizingMaskIntoConstraints = false
        content.addSubview(header)

        textView.isEditable = false
        textView.isSelectable = true
        textView.font = .monospacedSystemFont(ofSize: 11, weight: .regular)
        textView.textColor = .labelColor
        textView.backgroundColor = Theme.windowBG
        textView.textContainerInset = NSSize(width: 10, height: 10)
        textView.isVerticallyResizable = true
        textView.isHorizontallyResizable = false
        textView.textContainer?.widthTracksTextView = true
        textView.autoresizingMask = [.width]
        textView.string = SessionDetailText.render(inspect)
        let scroll = BorderedScrollView()
        scroll.documentView = textView
        scroll.hasVerticalScroller = true
        scroll.drawsBackground = false
        scroll.translatesAutoresizingMaskIntoConstraints = false
        content.addSubview(scroll)

        let reveal = detailButton("在 Finder 显示", #selector(reveal), target: self)
        let clean = detailButton("彻底清理", #selector(clean), target: self)
        if let pill = clean as? PillButton {
            pill.labelColor = Theme.menuOrange
            pill.applyStyle()
        }
        clean.isEnabled = SessionDeletionPlan.detailDeleteEnabled(
            inspect, includeArtifacts: includeArtifacts)
        clean.toolTip = SessionDeletionPlan.detailDeleteTooltip(
            inspect, includeArtifacts: includeArtifacts)
        let close = detailButton("关闭", #selector(closeDetail), target: self)
        let buttons = sessionHorizontal([reveal, NSView(), close, clean])
        buttons.translatesAutoresizingMaskIntoConstraints = false
        content.addSubview(buttons)

        NSLayoutConstraint.activate([
            header.topAnchor.constraint(equalTo: content.topAnchor, constant: 16),
            header.leadingAnchor.constraint(equalTo: content.leadingAnchor, constant: 18),
            header.trailingAnchor.constraint(equalTo: content.trailingAnchor, constant: -18),
            scroll.topAnchor.constraint(equalTo: header.bottomAnchor, constant: 10),
            scroll.leadingAnchor.constraint(equalTo: content.leadingAnchor, constant: 18),
            scroll.trailingAnchor.constraint(equalTo: content.trailingAnchor, constant: -18),
            scroll.bottomAnchor.constraint(equalTo: buttons.topAnchor, constant: -10),
            buttons.leadingAnchor.constraint(equalTo: content.leadingAnchor, constant: 18),
            buttons.trailingAnchor.constraint(equalTo: content.trailingAnchor, constant: -18),
            buttons.bottomAnchor.constraint(equalTo: content.bottomAnchor, constant: -14),
            buttons.heightAnchor.constraint(equalToConstant: 28),
        ])
    }

    private func detailButton(_ title: String, _ selector: Selector, target: AnyObject) -> NSButton {
        let button = PillButton(title: title, target: target, action: selector)
        button.isBordered = false
        button.focusRingType = .none
        button.fontForTitle = .systemFont(ofSize: 12, weight: .medium)
        button.fill = Theme.hover
        button.labelColor = .labelColor
        button.applyStyle()
        button.translatesAutoresizingMaskIntoConstraints = false
        let width = max(76, ceil((title as NSString).size(withAttributes: [.font: button.fontForTitle]).width) + 24)
        button.widthAnchor.constraint(equalToConstant: width).isActive = true
        button.heightAnchor.constraint(equalToConstant: 28).isActive = true
        return button
    }

    @objc private func reveal() {
        NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: itemPath)])
    }

    @objc private func clean() {
        dismiss()
        DispatchQueue.main.async { self.onClean() }
    }

    @objc private func closeDetail() {
        dismiss()
    }

    func dismiss() {
        if let window, let parent = window.sheetParent {
            parent.endSheet(window)
        } else {
            close()
        }
    }
}
