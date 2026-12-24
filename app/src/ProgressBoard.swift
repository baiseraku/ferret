import Cocoa

struct ProgressBoard: Decodable, Equatable {
    struct Choice: Decodable, Equatable {
        let id, title: String
    }
    struct Note: Decodable, Equatable {
        let sender, name, body: String
        let stamp: Double
    }
    let choices: [Choice]
    var selected: String?
    var notes: [Note]?
    var bytes, limit: Int?
    var error: String?
}

private final class BoardRow: GlassPlate {
    override var isFlipped: Bool { true }
    let note: ProgressBoard.Note
    private let name: NSTextField
    private let date: NSTextField
    private let body = NSTextField(wrappingLabelWithString: "")

    init(_ note: ProgressBoard.Note, formatter: DateFormatter) {
        self.note = note
        name = makeLabel(note.name, weight: .semibold, color: note.sender == "supervisor" ? Theme.accent : .labelColor)
        let time = formatter.string(from: Date(timeIntervalSince1970: note.stamp))
        date = makeLabel(time, size: 11, color: .secondaryLabelColor, monospaced: true)
        super.init(radius: 10, stroke: Theme.separator)
        translatesAutoresizingMaskIntoConstraints = true
        name.toolTip = note.sender == "supervisor" ? note.name : note.name + " · " + note.sender
        date.alignment = .right
        body.font = .systemFont(ofSize: 13)
        body.stringValue = note.body
        body.isSelectable = true
        body.maximumNumberOfLines = 0
        body.lineBreakMode = .byWordWrapping
        for view in [name, date, body] { addSubview(view) }
    }
    required init?(coder: NSCoder) { fatalError() }

    func place(y: CGFloat, width: CGFloat) -> CGFloat {
        let inner = width - 24
        name.frame = NSRect(x: 12, y: 8, width: inner - 122, height: 17)
        date.frame = NSRect(x: width - 130, y: 8, width: 118, height: 17)
        body.preferredMaxLayoutWidth = inner
        let height = body.cell?.cellSize(forBounds: NSRect(x: 0, y: 0, width: inner, height: 1000000)).height ?? 18
        body.frame = NSRect(x: 12, y: 29, width: inner, height: ceil(height) + 2)
        frame = NSRect(x: 0, y: y, width: width, height: body.frame.maxY + 8)
        return frame.maxY
    }
}

private final class BoardList: NSView {
    override var isFlipped: Bool { true }
    private var rows = [BoardRow]()
    private var viewport = NSSize.zero
    private var reset = true

    func update(_ notes: [ProgressBoard.Note], reset: Bool) {
        self.reset = reset
        let formatter = DateFormatter()
        formatter.dateFormat = "MM-dd HH:mm:ss"
        var old = rows
        rows = notes.reversed().map { note in
            if !reset, let i = old.firstIndex(where: { $0.note == note }) {
                return old.remove(at: i)
            }
            let row = BoardRow(note, formatter: formatter)
            addSubview(row)
            return row
        }
        old.forEach { $0.removeFromSuperview() }
        arrange(force: true)
    }

    func arrange(force: Bool = false) {
        guard let scroll = enclosingScrollView else { return }
        let size = scroll.contentSize
        guard size.width > 180, size.height > 0, force || viewport != size else { return }
        viewport = size
        let top = scroll.contentView.bounds.minY
        let anchor = rows.first { $0.frame.maxY > top }
        let offset = top - (anchor?.frame.minY ?? 0)
        var y: CGFloat = 0
        for row in rows { y = row.place(y: y, width: size.width - 10) + 6 }
        setFrameSize(NSSize(width: size.width, height: max(size.height, y - 6)))
        let target = reset || top < 2 ? 0 : (anchor?.frame.minY ?? 0) + offset
        scroll.contentView.scroll(to: NSPoint(x: 0, y: min(target, max(0, bounds.height - size.height))))
        scroll.reflectScrolledClipView(scroll.contentView)
        reset = false
    }
}

/// The selected board is independent of the private-message recipient below.
final class ProgressBoardView: NSView {
    override var isFlipped: Bool { true }
    let picker = NSPopUpButton()
    let usage = makeLabel("", size: 11, color: .secondaryLabelColor, monospaced: true)
    let empty = makeLabel("", size: 13, color: .secondaryLabelColor)
    private let scroll = NSScrollView()
    private let list = BoardList()
    private let meter = NSProgressIndicator()
    private var current: ProgressBoard?
    private(set) var selected = ""
    var onChange: (() -> Void)?

    init() {
        super.init(frame: .zero)
        isHidden = true
        picker.target = self
        picker.action = #selector(pick)
        picker.controlSize = .small
        picker.setAccessibilityLabel("共享信息板所属主 Agent")
        picker.toolTip = "切换查看的主 Agent，不改变下方消息收件人"
        usage.alignment = .right
        meter.isIndeterminate = false
        meter.style = .bar
        meter.controlSize = .small
        meter.setAccessibilityLabel("共享信息板容量")
        scroll.drawsBackground = false
        scroll.borderType = .noBorder
        scroll.hasVerticalScroller = true
        scroll.autohidesScrollers = true
        scroll.documentView = list
        empty.alignment = .center
        for item in [picker, usage, meter, scroll, empty] { addSubview(item) }
        reset()
    }
    required init?(coder: NSCoder) { fatalError() }

    override func layout() {
        super.layout()
        let w = bounds.width
        let h = bounds.height
        guard w > 190 else { return }
        let labelWidth: CGFloat = 108
        let meterWidth = max(0, min(94, w - 320))
        picker.frame = NSRect(x: 0, y: 1, width: min(310, w - labelWidth - meterWidth - 18), height: 24)
        usage.frame = NSRect(x: w - labelWidth - 3, y: 5, width: labelWidth, height: 17)
        meter.frame = NSRect(x: w - labelWidth - meterWidth - 5, y: 10, width: meterWidth, height: 6)
        scroll.frame = NSRect(x: 0, y: 31, width: w, height: max(0, h - 31))
        empty.frame = NSRect(x: 0, y: scroll.frame.midY - 10, width: w, height: 20)
        list.arrange()
    }

    @objc private func pick() {
        guard let key = picker.selectedItem?.representedObject as? String, key != selected else { return }
        selected = key
        clear("读取中…")
        onChange?()
    }

    private func clear(_ message: String) {
        current = nil
        usage.isHidden = true
        usage.stringValue = ""
        meter.isHidden = true
        scroll.isHidden = true
        list.update([], reset: true)
        empty.stringValue = message
        empty.isHidden = false
    }

    func reset(_ message: String = "读取中…") {
        selected = ""
        picker.isHidden = true
        picker.removeAllItems()
        clear(message)
    }

    func display(_ board: ProgressBoard?) {
        guard let board else { return reset("暂无可查看的共享信息板") }
        guard board != current else { return }
        if board.choices != current?.choices {
            picker.removeAllItems()
            for entry in board.choices {
                let item = NSMenuItem(title: "主 Agent · " + entry.title, action: nil, keyEquivalent: "")
                item.representedObject = entry.id
                picker.menu?.addItem(item)
            }
        }
        picker.isHidden = board.choices.isEmpty
        picker.isEnabled = board.choices.count > 1
        selected = board.selected ?? ""
        picker.select(picker.itemArray.first { $0.representedObject as? String == selected })
        guard let notes = board.notes, let bytes = board.bytes, let limit = board.limit else {
            return clear(board.error ?? "共享信息板读取失败")
        }
        usage.isHidden = false
        meter.isHidden = false
        usage.stringValue = String(format: "%.2f / %d KB", Double(bytes) / 1000, limit / 1000)
        usage.toolTip = "已用 \(bytes) / \(limit) 字节，容量不足时移除最早的整条留言"
        meter.maxValue = Double(limit)
        meter.doubleValue = Double(bytes)
        empty.isHidden = !notes.isEmpty
        empty.stringValue = "暂无共享留言"
        scroll.isHidden = notes.isEmpty
        list.update(notes, reset: current?.selected != selected)
        current = board
    }
}
