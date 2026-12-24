import Cocoa

final class MessageCard: GlassPlate {
    override var isFlipped: Bool { true }
    let note: Collaboration.Note
    private let sender = makeLabel("", size: 12, weight: .semibold)
    private let direction = makeLabel("→", size: 12, color: .secondaryLabelColor)
    private let recipient = makeLabel("", size: 12, weight: .semibold)
    private let preview = makeLabel("", size: 12, color: Theme.mutedText)
    private let stamp = makeLabel("", size: 11, color: .secondaryLabelColor, monospaced: true)
    private let arrow = NSImageView()
    private let body = NSTextField(wrappingLabelWithString: "")
    let header = NSButton()
    var onToggle: (() -> Void)?
    private(set) var expanded = false

    init(_ item: Collaboration.Note, date: String) {
        note = item
        super.init(radius: 11, fill: Theme.cardBG, stroke: Theme.separator)
        translatesAutoresizingMaskIntoConstraints = true
        preview.stringValue = item.body.split(whereSeparator: { $0.isWhitespace }).joined(separator: " ")
        stamp.stringValue = date
        body.stringValue = item.body
        body.font = .systemFont(ofSize: 13)
        body.isSelectable = true
        body.maximumNumberOfLines = 0
        body.lineBreakMode = .byWordWrapping
        arrow.contentTintColor = .secondaryLabelColor
        header.title = ""
        header.isBordered = false
        header.isTransparent = true
        header.target = self
        header.action = #selector(toggle)
        for part in [sender, direction, recipient, preview, stamp, arrow, body, header] { addSubview(part) }
    }
    required init?(coder: NSCoder) { fatalError() }

    @objc private func toggle() {
        expanded.toggle()
        onToggle?()
    }

    func setRoute(_ from: String, _ to: String) {
        sender.stringValue = from
        recipient.stringValue = to
        header.toolTip = from + " → " + to + "  " + stamp.stringValue
    }

    func measure(width: CGFloat) -> CGFloat {
        let inner = max(1, width - 24)
        let meta = max(1, width - 143)
        let room = max(1, (expanded ? meta : floor(meta * 0.56)) - 20)
        let from = ceil(sender.intrinsicContentSize.width) + 6
        let to = ceil(recipient.intrinsicContentSize.width) + 6
        let first = min(from, max(room / 2, room - to))
        let second = min(to, room - first)
        let nameWidth = first + second + 20
        sender.frame = NSRect(x: 12, y: 11, width: first, height: 18)
        direction.frame = NSRect(x: first + 12, y: 11, width: 20, height: 18)
        recipient.frame = NSRect(x: first + 32, y: 11, width: second, height: 18)
        preview.frame = NSRect(x: nameWidth + 25, y: 11, width: max(1, meta - nameWidth - 13), height: 18)
        stamp.frame = NSRect(x: width - 119, y: 12, width: 89, height: 17)
        stamp.alignment = .right
        arrow.image = NSImage(systemSymbolName: expanded ? "chevron.down" : "chevron.right",
                              accessibilityDescription: nil)?.withSymbolConfiguration(.init(pointSize: 10, weight: .semibold))
        arrow.frame = NSRect(x: width - 23, y: 12, width: 12, height: 14)
        header.frame = NSRect(x: 0, y: 0, width: width, height: 38)
        header.setAccessibilityLabel((expanded ? "收起 " : "展开 ") + (header.toolTip ?? "") + " " + preview.stringValue)
        body.isHidden = !expanded
        preview.isHidden = expanded
        strokeColor = expanded ? Theme.accent.withAlphaComponent(0.5) : Theme.separator
        guard expanded else { return 38 }
        body.preferredMaxLayoutWidth = inner
        let height = ceil(body.cell?.cellSize(forBounds: NSRect(x: 0, y: 0, width: inner, height: 1000000)).height ?? 18)
        body.frame = NSRect(x: 12, y: 35, width: inner, height: height + 2)
        return height + 49
    }
}

final class MessageCards: NSView {
    override var isFlipped: Bool { true }
    private let empty = makeLabel("暂无消息", color: .secondaryLabelColor)
    private(set) var cards = [MessageCard]()
    private var followEnd = true
    private var viewport = NSSize.zero

    override init(frame: NSRect) {
        super.init(frame: frame)
        addSubview(empty)
    }
    required init?(coder: NSCoder) { fatalError() }

    func update(_ notes: [Collaboration.Note], members: [Collaboration.Member], reset: Bool) {
        func name(_ id: String) -> String {
            if id.hasPrefix("user:") { return "我" }
            return members.first { $0.id == id }?.label ?? String(id.prefix(while: { $0 != "@" }))
        }
        let formatter = DateFormatter()
        formatter.dateFormat = "MM-dd HH:mm"
        let top = visibleRect.minY
        let anchor = cards.first { $0.frame.maxY > top }
        let offset = top - (anchor?.frame.minY ?? 0)
        let atEnd = visibleRect.maxY >= bounds.maxY - 2
        followEnd = reset || cards.isEmpty || (atEnd && !cards.contains { $0.expanded })
        var old = cards
        cards = notes.map { item in
            let card: MessageCard
            if !reset, let index = old.firstIndex(where: { $0.note == item }) {
                card = old.remove(at: index)
            } else {
                card = MessageCard(item, date: formatter.string(from: Date(timeIntervalSince1970: item.stamp)))
                addSubview(card)
                card.onToggle = { [weak self, weak card] in
                    guard let self, let card else { return }
                    self.followEnd = false
                    self.arrange()
                    let area = self.visibleRect
                    let bottom = min(card.frame.height, area.height)
                    let target = min(card.frame.minY, max(area.minY, card.frame.minY + bottom - area.height))
                    self.move(to: target)
                }
            }
            card.setRoute(name(item.sender), name(item.recipient))
            return card
        }
        old.forEach { $0.removeFromSuperview() }
        empty.isHidden = !notes.isEmpty
        arrange()
        if !followEnd, let anchor, anchor.superview === self { move(to: anchor.frame.minY + offset) }
    }

    func resize() {
        guard let size = enclosingScrollView?.contentSize, size != viewport else { return }
        followEnd = viewport == .zero || (visibleRect.minY + viewport.height >= bounds.maxY - 2 && !cards.contains { $0.expanded })
        arrange()
    }

    private func arrange() {
        guard let size = enclosingScrollView?.contentSize, size.width > 150, size.height > 0 else { return }
        viewport = size
        let width = size.width - 10
        var y: CGFloat = 2
        for card in cards {
            let h = card.measure(width: width)
            card.frame = NSRect(x: 0, y: y, width: width, height: h)
            y += h + 6
        }
        empty.frame = NSRect(x: 2, y: 5, width: width, height: 20)
        setFrameSize(NSSize(width: size.width, height: max(size.height, y - 4)))
        if followEnd { move(to: bounds.height) }
    }

    private func move(to y: CGFloat) {
        guard let scroll = enclosingScrollView else { return }
        let clip = scroll.contentView
        clip.scroll(to: NSPoint(x: 0, y: max(0, min(y, bounds.height - clip.bounds.height))))
        scroll.reflectScrolledClipView(clip)
    }
}
