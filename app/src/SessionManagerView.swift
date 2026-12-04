import Cocoa

func sessionHorizontal(_ views: [NSView], spacing: CGFloat = 8) -> NSStackView {
    let stack = NSStackView(views: views)
    stack.orientation = .horizontal
    stack.alignment = .centerY
    stack.spacing = spacing
    return stack
}

func sessionLabel(_ text: String, size: CGFloat = 12, weight: NSFont.Weight = .regular,
                  color: NSColor = .labelColor) -> NSTextField {
    let label = NSTextField(labelWithString: text)
    label.font = .systemFont(ofSize: size, weight: weight)
    label.textColor = color
    label.lineBreakMode = .byTruncatingMiddle
    label.setContentCompressionResistancePriority(.defaultHigh, for: .horizontal)
    return label
}

private func sessionSourceLabel(_ source: String) -> NSTextField {
    sessionLabel(SessionFormat.source(source), size: 12, weight: .medium, color: .secondaryLabelColor)
}

final class SessionManagerView: NSView {
    private let sourcePopup = NSPopUpButton(frame: .zero, pullsDown: false)
    private let searchField = NSSearchField()
    private let summaryLabel = sessionLabel("正在读取本机会话…", size: 13, weight: .semibold)
    private let list = NSStackView()
    private var scroll: NSScrollView?
    private var rows: [String: SessionRowView] = [:]
    private var allItems: [SessionItem] = []
    private var visibleItems: [SessionItem] = []
    private var selected: Set<String> = []
    private let refreshButton: NSButton
    private let selectButton: NSButton
    private let clearButton: PillButton
    let includeArtifacts = NSButton(checkboxWithTitle: "同时清理关联产物", target: nil, action: nil)

    init(target: AppDelegate) {
        refreshButton = target.pill("刷新", #selector(AppDelegate.refreshSessionTab))
        selectButton = target.pill("全选可清理", #selector(AppDelegate.onSessionSelectCleanable))
        clearButton = target.pill("清理所选", #selector(AppDelegate.onSessionDeleteSelected),
                                  primary: true)
        super.init(frame: .zero)
        sourcePopup.font = .systemFont(ofSize: 12)
        sourcePopup.addItems(withTitles: ["全部来源", "Codex", "AGY", "DSH"])
        sourcePopup.target = target
        sourcePopup.action = #selector(AppDelegate.onSessionFilterChanged)
        sourcePopup.setAccessibilityLabel("会话来源筛选")
        searchField.font = .systemFont(ofSize: 12)
        searchField.placeholderString = "搜索标题、目录、模型"
        searchField.sendsSearchStringImmediately = true
        searchField.target = target
        searchField.action = #selector(AppDelegate.onSessionFilterChanged)
        searchField.setAccessibilityLabel("搜索会话")
        searchField.translatesAutoresizingMaskIntoConstraints = false
        searchField.widthAnchor.constraint(greaterThanOrEqualToConstant: 160).isActive = true
        includeArtifacts.font = .systemFont(ofSize: 12)
        includeArtifacts.target = target
        includeArtifacts.action = #selector(AppDelegate.onSessionArtifactsChanged)
        includeArtifacts.state = .on
        includeArtifacts.toolTip = "勾选后清理 brain 用户产物等关联文件；取消后保留"
        includeArtifacts.setAccessibilityLabel("同时清理关联产物")
        summaryLabel.lineBreakMode = .byTruncatingTail
        summaryLabel.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)

        let toolbar = sessionHorizontal([sourcePopup, searchField, NSView(), refreshButton])
        let actions = sessionHorizontal([summaryLabel, NSView(), selectButton, clearButton])
        let options = sessionHorizontal([includeArtifacts, NSView()])
        for row in [toolbar, actions, options] {
            row.translatesAutoresizingMaskIntoConstraints = false
        }
        let scroll = makeList()
        self.scroll = scroll
        let sections = NSStackView(views: [toolbar, actions, options, scroll])
        sections.orientation = .vertical
        sections.alignment = .leading
        sections.spacing = 7
        sections.translatesAutoresizingMaskIntoConstraints = false
        addSubview(sections)
        NSLayoutConstraint.activate([
            sections.leadingAnchor.constraint(equalTo: leadingAnchor),
            sections.trailingAnchor.constraint(equalTo: trailingAnchor),
            sections.topAnchor.constraint(equalTo: topAnchor),
            sections.bottomAnchor.constraint(equalTo: bottomAnchor),
        ] + sections.arrangedSubviews.map { $0.widthAnchor.constraint(equalTo: sections.widthAnchor) })
        updateControls(target)
    }

    required init?(coder: NSCoder) { fatalError() }

    private func makeList() -> NSScrollView {
        let scroll = NSScrollView()
        scroll.borderType = .noBorder
        scroll.hasVerticalScroller = true
        scroll.drawsBackground = false
        let document = SessionListDocument()
        document.fillColor = .clear
        scroll.documentView = document
        document.translatesAutoresizingMaskIntoConstraints = false
        list.orientation = .vertical
        list.alignment = .leading
        list.spacing = 0
        list.translatesAutoresizingMaskIntoConstraints = false
        document.addSubview(list)
        NSLayoutConstraint.activate([
            document.leadingAnchor.constraint(equalTo: scroll.contentView.leadingAnchor),
            document.topAnchor.constraint(equalTo: scroll.contentView.topAnchor),
            document.widthAnchor.constraint(equalTo: scroll.contentView.widthAnchor),
            list.leadingAnchor.constraint(equalTo: document.leadingAnchor),
            list.trailingAnchor.constraint(equalTo: document.trailingAnchor),
            list.topAnchor.constraint(equalTo: document.topAnchor, constant: 4),
            list.bottomAnchor.constraint(equalTo: document.bottomAnchor, constant: -4),
        ])
        scroll.heightAnchor.constraint(greaterThanOrEqualToConstant: 120).isActive = true
        return scroll
    }

    var selectedSource: String {
        switch sourcePopup.indexOfSelectedItem {
        case 1: return "codex"
        case 2: return "agy"
        case 3: return "dsh"
        default: return "all"
        }
    }

    var query: String { searchField.stringValue }

    func reload(_ items: [SessionItem], error: String? = nil) {
        allItems = items
        let keys = Set(items.map(SessionFilter.key))
        selected = selected.intersection(keys)
        applyFilters(error: error)
    }

    func applyFilters(error: String? = nil) {
        visibleItems = SessionFilter.apply(allItems, source: selectedSource, query: query)
        selected = SessionSelection.resolve(visibleItems, selected: selected,
                                            includeArtifacts: artifactsIncluded)
        list.arrangedSubviews.forEach { $0.removeFromSuperview() }
        rows.removeAll()
        for (index, item) in visibleItems.enumerated() {
            if index > 0 {
                let separator = AdaptiveView()
                separator.fillColor = Theme.border
                separator.translatesAutoresizingMaskIntoConstraints = false
                list.addArrangedSubview(separator)
                separator.heightAnchor.constraint(equalToConstant: 1).isActive = true
                separator.widthAnchor.constraint(equalTo: list.widthAnchor).isActive = true
            }
            let row = SessionRowView(
                item: item, target: owner,
                selected: selected.contains(SessionFilter.key(item)),
                actionable: SessionDeletionPlan.isActionable(item,
                                                             includeArtifacts: artifactsIncluded))
            row.onToggle = { [weak self] isOn in
                guard let self else { return }
                if isOn { self.selected.insert(SessionFilter.key(item)) }
                else { self.selected.remove(SessionFilter.key(item)) }
                self.onSelectionChanged?()
                if let handler = self.owner { self.updateControls(handler) }
            }
            rows[SessionFilter.key(item)] = row
            list.addArrangedSubview(row)
            row.widthAnchor.constraint(equalTo: list.widthAnchor).isActive = true
        }
        if visibleItems.isEmpty {
            let label = sessionLabel(error ?? (allItems.isEmpty ? "没有可显示的本机会话" : "没有匹配的会话"),
                                     color: .secondaryLabelColor)
            label.translatesAutoresizingMaskIntoConstraints = false
            list.addArrangedSubview(label)
            label.heightAnchor.constraint(equalToConstant: 54).isActive = true
        }
        if let error {
            summaryLabel.stringValue = "会话读取失败"
            summaryLabel.toolTip = error
        } else {
            summaryLabel.stringValue = SessionFormat.summary(visibleItems)
            summaryLabel.toolTip = "共 \(allItems.count) 项，按来源与搜索词过滤后显示 \(visibleItems.count) 项"
        }
        if let owner { updateControls(owner) }
    }

    weak var owner: AppDelegate?
    var onSelectionChanged: (() -> Void)?

    func attach(owner: AppDelegate) {
        self.owner = owner
        updateControls(owner)
    }

    func selectedItems() -> [SessionItem] {
        SessionSelection.visible(visibleItems, selected: selected).filter {
            SessionDeletionPlan.isActionable($0, includeArtifacts: artifactsIncluded)
        }
    }

    func item(for key: String) -> SessionItem? {
        allItems.first { SessionFilter.key($0) == key }
    }

    func selectCleanable() {
        selected = Set(SessionSelection.actionable(
            visibleItems, includeArtifacts: artifactsIncluded).map(SessionFilter.key))
        refreshChecks()
    }

    func clearSelection() {
        selected.removeAll()
        refreshChecks()
    }

    func pruneSelection(_ results: [SessionDeleteItemResult]) {
        for result in results where result.status == "deleted" {
            selected.remove(result.source + "|" + result.id)
        }
        refreshChecks()
    }

    private func refreshChecks() {
        for (key, row) in rows {
            row.setSelected(selected.contains(key))
        }
        if let owner { updateControls(owner) }
        onSelectionChanged?()
    }

    func updateControls(_ target: AppDelegate) {
        let idle = !target.sessionBusy
        sourcePopup.isEnabled = idle
        searchField.isEnabled = idle
        includeArtifacts.isEnabled = idle
        refreshButton.isEnabled = idle
        let actionable = SessionSelection.actionable(
            visibleItems, includeArtifacts: artifactsIncluded)
        selectButton.isEnabled = idle && !actionable.isEmpty
        let count = SessionSelection.visible(actionable, selected: selected).count
        clearButton.isEnabled = idle && count > 0
        updateClearButton(count)
        for row in rows.values { row.setBusy(!idle) }
    }

    private func updateClearButton(_ count: Int) {
        let title = count > 0 ? "清理所选 (\(count))" : "清理所选"
        clearButton.title = title
        let width = ceil((title as NSString).size(
            withAttributes: [.font: clearButton.fontForTitle]).width) + 24
        clearButton.constraints.first { $0.firstAttribute == .width }?.constant = width
        clearButton.fill = Theme.hover
        clearButton.labelColor = .labelColor
        clearButton.applyStyle()
    }

    var artifactsIncluded: Bool { includeArtifacts.state == .on }
}

private final class SessionListDocument: AdaptiveView {
    override var isFlipped: Bool { true }
}

final class SessionRowView: NSView {
    let item: SessionItem
    let checkbox = NSButton(checkboxWithTitle: "", target: nil, action: nil)
    var onToggle: ((Bool) -> Void)?
    private let detailButton: NSButton
    private let revealButton: NSButton
    private let deleteButton: NSButton

    private let actionable: Bool

    init(item: SessionItem, target: AppDelegate?, selected: Bool, actionable: Bool) {
        self.item = item
        self.actionable = actionable
        let key = SessionFilter.key(item)
        detailButton = target?.pill("详情", #selector(AppDelegate.onSessionInspect(_:)), height: 24)
            ?? NSButton(title: "详情", target: nil, action: nil)
        revealButton = target?.pill("在 Finder 中显示", #selector(AppDelegate.onSessionReveal(_:)), height: 24)
            ?? NSButton(title: "在 Finder 中显示", target: nil, action: nil)
        deleteButton = target?.pill("彻底清理", #selector(AppDelegate.onSessionDelete(_:)), height: 24)
            ?? NSButton(title: "清理", target: nil, action: nil)
        super.init(frame: .zero)
        for button in [detailButton, revealButton, deleteButton] {
            button.identifier = NSUserInterfaceItemIdentifier(key)
        }
        checkbox.state = selected ? .on : .off
        checkbox.target = self
        checkbox.action = #selector(toggle)
        checkbox.setAccessibilityLabel("选择会话 \(item.title)")
        let title = sessionLabel(item.title, size: 13, weight: .semibold)
        title.lineBreakMode = .byTruncatingTail
        title.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        title.toolTip = item.title
        let size = sessionLabel(SessionFormat.bytes(item.bytes), weight: .semibold)
        let sourceTag = sessionSourceLabel(item.source)
        var firstViews: [NSView] = [checkbox, sourceTag]
        if item.isActive {
            let active = sessionLabel("运行中", size: 12, weight: .medium, color: Theme.menuOrange)
            active.toolTip = item.activeReason
            firstViews.append(active)
        }
        firstViews += [title, NSView(), size]
        let meta = sessionLabel(metaText(), color: .secondaryLabelColor)
        meta.lineBreakMode = .byTruncatingMiddle
        meta.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        meta.toolTip = [item.cwd, item.activeReason].compactMap { $0 }.filter { !$0.isEmpty }
            .joined(separator: "\n")
        let extra = sessionLabel(extraText(), color: .secondaryLabelColor)
        extra.lineBreakMode = .byTruncatingTail
        extra.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        let first = sessionHorizontal(firstViews)
        let second = sessionHorizontal([meta, extra])
        let third = sessionHorizontal([detailButton, revealButton, NSView(), deleteButton], spacing: 6)
        for row in [first, second, third] { row.translatesAutoresizingMaskIntoConstraints = false }
        let body = NSStackView(views: [first, second, third])
        body.orientation = .vertical
        body.alignment = .leading
        body.spacing = 3
        body.translatesAutoresizingMaskIntoConstraints = false
        addSubview(body)
        NSLayoutConstraint.activate([
            body.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 2),
            body.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -2),
            body.topAnchor.constraint(equalTo: topAnchor, constant: 7),
            body.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -7),
        ])
        first.widthAnchor.constraint(equalTo: body.widthAnchor).isActive = true
        second.widthAnchor.constraint(equalTo: body.widthAnchor).isActive = true
        third.widthAnchor.constraint(equalTo: body.widthAnchor).isActive = true
    }

    required init?(coder: NSCoder) { fatalError() }

    private func metaText() -> String {
        var parts: [String] = []
        if !item.cwd.isEmpty { parts.append((item.cwd as NSString).abbreviatingWithTildeInPath) }
        if !item.model.isEmpty { parts.append(item.model) }
        parts.append(SessionFormat.date(item.updatedAt))
        return parts.joined(separator: "  ·  ")
    }

    private func extraText() -> String {
        var parts: [String] = []
        if item.kind == "orphan_brain" { parts.append("孤立产物") }
        if let note = item.crossRootNote, !note.isEmpty { parts.append(note) }
        if item.fileCount > 0 { parts.append("\(item.fileCount) 个文件") }
        return parts.joined(separator: "  ·  ")
    }

    @objc private func toggle() {
        onToggle?(checkbox.state == .on)
    }

    func setSelected(_ selected: Bool) {
        checkbox.state = selected ? .on : .off
    }

    func setBusy(_ busy: Bool) {
        checkbox.isEnabled = !busy && actionable
        detailButton.isEnabled = !busy
        revealButton.isEnabled = !busy
        deleteButton.isEnabled = !busy && actionable
    }
}

extension AppDelegate {
    func makeSessionTab() -> NSView {
        let view = SessionManagerView(target: self)
        sessionView = view
        view.attach(owner: self)
        return view
    }
}
