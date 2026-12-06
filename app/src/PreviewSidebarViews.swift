import AppKit

final class PreviewSessionBar: NSView {
    var onSelectSession: ((String?) -> Void)?
    var onRemoveSession: ((String) -> Void)?
    private let plate = GlassPlate(radius: GlassRadius.telemetry)
    private let scroll = NSScrollView()
    private let stack = NSStackView()
    private var sessionIds: [String] = []

    init() {
        super.init(frame: .zero)
        translatesAutoresizingMaskIntoConstraints = false
        plate.wantsLayer = true
        plate.layer?.masksToBounds = true
        pinView(plate, in: self, horizontal: 0, vertical: 0)

        let document = FlippedPreviewDocument()
        scroll.translatesAutoresizingMaskIntoConstraints = false
        scroll.drawsBackground = false
        scroll.hasHorizontalScroller = false
        scroll.hasVerticalScroller = false
        scroll.borderType = .noBorder
        scroll.documentView = document
        document.translatesAutoresizingMaskIntoConstraints = false

        stack.translatesAutoresizingMaskIntoConstraints = false
        stack.orientation = .horizontal
        stack.alignment = .centerY
        stack.spacing = 6
        document.addSubview(stack)
        pinView(scroll, in: plate, horizontal: 6, vertical: 4)

        NSLayoutConstraint.activate([
            heightAnchor.constraint(equalToConstant: 32),
            document.topAnchor.constraint(equalTo: scroll.contentView.topAnchor),
            document.leadingAnchor.constraint(equalTo: scroll.contentView.leadingAnchor),
            document.heightAnchor.constraint(equalTo: scroll.contentView.heightAnchor),
            stack.topAnchor.constraint(equalTo: document.topAnchor),
            stack.bottomAnchor.constraint(equalTo: document.bottomAnchor),
            stack.leadingAnchor.constraint(equalTo: document.leadingAnchor),
            stack.trailingAnchor.constraint(equalTo: document.trailingAnchor),
        ])
    }

    required init?(coder: NSCoder) { fatalError() }

    func render(sessions: [PreviewSession], selectedSessionId: String?) {
        for view in stack.arrangedSubviews {
            stack.removeArrangedSubview(view)
            view.removeFromSuperview()
        }
        sessionIds = sessions.map(\.id)
        let total = sessions.reduce(0) { $0 + $1.items.count }
        let allPill = makePill(title: "全部", count: total, selected: selectedSessionId == nil,
                               tag: -1, removable: false, tooltip: "查看所有对话的预览文件（共 \(total) 个）")
        stack.addArrangedSubview(allPill)

        var activeView: NSView = allPill
        for (index, session) in sessions.enumerated() {
            let selected = session.id == selectedSessionId
            let pill = makePill(title: session.label, count: session.items.count, selected: selected,
                                tag: index, removable: true,
                                tooltip: "\(session.label) · \(session.items.count) 个预览文件")
            stack.addArrangedSubview(pill)
            if selected { activeView = pill }
        }
        layoutSubtreeIfNeeded()
        activeView.scrollToVisible(activeView.bounds)
    }

    private func makePill(title: String, count: Int, selected: Bool, tag: Int,
                          removable: Bool, tooltip: String) -> NSView {
        let pill = GlassPlate(radius: GlassRadius.badge,
                              fill: selected ? Theme.accentSoft : .clear,
                              stroke: selected ? Theme.rowSelectedBorder : .clear)
        let button = TintButton(title: "\(title) (\(count))", target: self, action: #selector(selectPill(_:)))
        button.tag = tag
        button.inset = 0
        button.fill = .clear
        button.fontForTitle = .systemFont(ofSize: 11, weight: selected ? .semibold : .medium)
        button.labelColor = selected ? Theme.accent : .labelColor
        button.toolTip = tooltip
        button.setAccessibilityValue(selected ? 1 : 0)
        button.setContentHuggingPriority(.required, for: .horizontal)
        button.setContentCompressionResistancePriority(.required, for: .horizontal)

        if removable {
            let close = makeIconButton("xmark", tooltip: "清空「\(title)」预览", target: self,
                                       action: #selector(removePill(_:)), tint: Theme.mutedText, size: 16)
            close.tag = tag
            let row = workspaceHorizontal([button, close], spacing: 3)
            pinView(row, in: pill, horizontal: 8, vertical: 2)
        } else {
            pinView(button, in: pill, horizontal: 8, vertical: 2)
        }
        return pill
    }

    @objc private func selectPill(_ sender: NSButton) {
        if sender.tag < 0 {
            onSelectSession?(nil)
        } else if sessionIds.indices.contains(sender.tag) {
            onSelectSession?(sessionIds[sender.tag])
        }
    }

    @objc private func removePill(_ sender: NSButton) {
        guard sessionIds.indices.contains(sender.tag) else { return }
        onRemoveSession?(sessionIds[sender.tag])
    }
}

final class PreviewFileList: NSScrollView {
    var onSelect: ((Int) -> Void)?
    var onRemove: ((Int) -> Void)?
    private let stack = NSStackView()

    init() {
        super.init(frame: .zero)
        let document = FlippedPreviewDocument()
        drawsBackground = false
        hasVerticalScroller = true
        autohidesScrollers = true
        scrollerStyle = .overlay
        borderType = .noBorder
        documentView = document
        document.translatesAutoresizingMaskIntoConstraints = false
        stack.translatesAutoresizingMaskIntoConstraints = false
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.spacing = 4
        document.addSubview(stack)
        NSLayoutConstraint.activate([
            widthAnchor.constraint(equalToConstant: 176),
            document.topAnchor.constraint(equalTo: contentView.topAnchor),
            document.leadingAnchor.constraint(equalTo: contentView.leadingAnchor),
            document.widthAnchor.constraint(equalTo: contentView.widthAnchor),
            stack.topAnchor.constraint(equalTo: document.topAnchor),
            stack.leadingAnchor.constraint(equalTo: document.leadingAnchor),
            stack.trailingAnchor.constraint(equalTo: document.trailingAnchor, constant: -2),
            stack.bottomAnchor.constraint(equalTo: document.bottomAnchor),
        ])
    }

    required init?(coder: NSCoder) { fatalError() }

    func render(items: [PreviewItem], selected: Int?, showSessionSubtitle: Bool) {
        for row in stack.arrangedSubviews {
            stack.removeArrangedSubview(row)
            row.removeFromSuperview()
        }
        for (index, item) in items.enumerated() {
            let selection = index == selected
            let row = GlassPlate(radius: GlassRadius.badge,
                                 fill: selection ? Theme.accentSoft : .clear,
                                 stroke: selection ? Theme.rowSelectedBorder : .clear)
            let name = TintButton(title: item.title, target: self, action: #selector(selectFile(_:)))
            name.tag = index
            name.inset = 0
            name.fill = .clear
            name.fontForTitle = .systemFont(ofSize: 12, weight: selection ? .semibold : .medium)
            name.lineBreakMode = .byTruncatingTail
            name.toolTip = item.localPath
            name.setAccessibilityValue(selection ? 1 : 0)
            name.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
            let subtitleText: String
            if showSessionSubtitle, let label = item.sessionLabel, !label.isEmpty {
                subtitleText = "\(item.source.label) · \(label)"
            } else {
                subtitleText = item.source.label
            }
            let source = makeLabel(subtitleText, size: 10, color: Theme.mutedText)
            source.lineBreakMode = .byTruncatingTail
            source.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
            let labels = NSStackView(views: [name, source])
            labels.orientation = .vertical
            labels.alignment = .leading
            labels.spacing = 1
            let remove = makeIconButton("xmark", tooltip: "移除 \(item.title)", target: self,
                                        action: #selector(removeFile(_:)), tint: Theme.mutedText, size: 22)
            remove.tag = index
            let line = workspaceHorizontal([labels, NSView(), remove], spacing: 0)
            pinView(line, in: row, horizontal: 8, vertical: 5)
            stack.addArrangedSubview(row)
            row.widthAnchor.constraint(equalTo: stack.widthAnchor).isActive = true
        }
        if let selected, stack.arrangedSubviews.indices.contains(selected) {
            layoutSubtreeIfNeeded()
            let row = stack.arrangedSubviews[selected]
            row.scrollToVisible(row.bounds)
        }
    }

    @objc private func selectFile(_ sender: NSButton) { onSelect?(sender.tag) }
    @objc private func removeFile(_ sender: NSButton) { onRemove?(sender.tag) }
}

private final class FlippedPreviewDocument: NSView {
    override var isFlipped: Bool { true }
}
