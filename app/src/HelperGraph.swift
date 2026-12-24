import Cocoa

struct Collaboration: Decodable {
    struct Member: Decodable, Equatable {
        let id, name, state: String
        let model, effort: String?
        var address: String?
        var canSend: Bool?
        var keep: Bool?
        var resume: Bool?
        var createdAt: Double?
        var parentID: String?
        var recovery: String {
            guard keep == true else { return "未开启恢复" }
            return resume == true ? "已记录续聊" : "仅保留终端"
        }
        var stateText: String {
            let labels = ["ready":"空闲", "starting":"启动中", "running":"运行中", "completed":"已完成",
                          "working":"运行中", "blocked":"待确认", "error":"错误", "done":"空闲", "idle":"空闲",
                          "failed":"失败", "interrupted":"已中断", "cancelled":"已取消", "unknown":"未知"]
            return labels[state] ?? state
        }
        var label: String { name.hasPrefix("agy · ") ? String(name.dropFirst(6)) : name }
    }
    struct Team: Decodable {
        let key, team, project: String
        let members: [Member]
        var leader: Member?
        var title: String { "\((project as NSString).lastPathComponent)  ·  \(team)" }
    }
    static func workspaceTitles(_ groups: [Team]) -> [String] {
        let paths = groups.map { ($0.project as NSString).pathComponents }
        return groups.indices.map { i in
            let parts = paths[i]
            var depth = 1
            while depth < parts.count && paths.indices.contains(where: {
                $0 != i && paths[$0].suffix(depth) == parts.suffix(depth)
            }) { depth += 1 }
            let suffix = parts.suffix(depth)
            let name = suffix.first == "/" ? groups[i].project : suffix.joined(separator: "/")
            return name + "  ·  " + groups[i].team
        }
    }

    struct Note: Decodable, Equatable {
        let sender, recipient, body: String
        let stamp: Double
    }
    let groups: [Team]
    let notes: [Note]
    let key: String?
    let launch: Bool
    var mode: CollaborationMode?
    var core: String?
    var autoKeep: Bool?
    var earlier: [Note]?
    var links: [PeerLink]?
    var board: ProgressBoard?
}

final class HelperGraph: NSView {
    override var mouseDownCanMoveWindow: Bool { false }
    override var isFlipped: Bool { true }
    var leader: Collaboration.Member?
    var emptyLabel = "暂无已连接的 helper"
    var members = [Collaboration.Member]()
    var selected = "agy" { didSet { needsDisplay = true } }
    var peers = [PeerLink]()
    var linkable = false
    var locked = false
    var changeLink: ((String, String, String?) -> Void)?
    var drag: (id: String, point: NSPoint)? { didSet { needsDisplay = true } }
    var choose: ((String) -> Void)?
    private var tooltipStrings = [NSString]()
    func hint(_ text: String, in box: NSRect) {
        let owner = text as NSString
        tooltipStrings.append(owner)
        addToolTip(box, owner: owner, userData: nil)
    }

    var timelineNotes = [Collaboration.Note]()
    var hits = [(NSRect, String)]()
    var spacing: CGFloat = 52
    var headerHeight: CGFloat { leader == nil ? 4 : 28 }
    var requiredHeight: CGFloat {
        let count = members.count + (leader == nil ? 0 : 1)
        return max(126, CGFloat(count) * spacing + headerHeight)
    }

    override func mouseDown(with event: NSEvent) {
        let point = convert(event.locationInWindow, from: nil)
        guard let hit = hits.first(where: { $0.0.contains(point) }) else { return }
        if linkable && !locked && abs(point.x - portX) <= 12 && abs(point.y - hit.0.midY) <= 12 {
            drag = (hit.1, point)
        } else { choose?(hit.1) }
    }

    override func mouseDragged(with event: NSEvent) {
        guard let start = drag else { return }
        autoscroll(with: event)
        drag = (start.id, convert(event.locationInWindow, from: nil))
    }

    override func mouseUp(with event: NSEvent) {
        finishLink(convert(event.locationInWindow, from: nil))
    }

    override func rightMouseDown(with event: NSEvent) {
        let point = convert(event.locationInWindow, from: nil)
        if let hit = hits.first(where: { $0.0.contains(point) }) { manage(hit.1, at: point) }
    }

    func label(_ text: String, _ rect: NSRect, _ size: CGFloat, _ color: NSColor,
                       alignment: NSTextAlignment = .center, bold: Bool = false) {
        let style = NSMutableParagraphStyle()
        style.alignment = alignment
        style.lineBreakMode = .byTruncatingTail
        let font = NSFont.systemFont(ofSize: size, weight: bold ? .semibold : .regular)
        let y = rect.midY - ceil(font.ascender - font.descender) / 2
        (text as NSString).draw(in: NSRect(x: rect.minX, y: y, width: rect.width, height: 21),
                                 withAttributes: [.font: font, .foregroundColor: color, .paragraphStyle: style])
    }

    private func link(_ left: NSRect, _ right: NSRect, active: Bool) {
        let path = NSBezierPath()
        let x = (left.maxX + right.minX) / 2
        path.move(to: NSPoint(x: left.maxX, y: left.midY))
        path.curve(to: NSPoint(x: right.minX, y: right.midY),
                   controlPoint1: NSPoint(x: x, y: left.midY), controlPoint2: NSPoint(x: x, y: right.midY))
        if active { path.setLineDash([3, 4], count: 2, phase: 0) }
        (active ? NSColor.secondaryLabelColor : .separatorColor).setStroke()
        path.stroke()
    }

    private func card(_ rect: NSRect, active: Bool) {
        let path = NSBezierPath(roundedRect: rect, xRadius: 12, yRadius: 12)
        NSColor.controlBackgroundColor.withAlphaComponent(0.75).setFill()
        path.fill()
        (active ? NSColor.labelColor : .separatorColor).setStroke()
        path.stroke()
    }

    override func draw(_ dirtyRect: NSRect) {
        hits.removeAll()
        removeAllToolTips()
        tooltipStrings.removeAll()
        if let leader {
            drawTimeline([leader] + members)
            drawPeers()
            return
        }
        guard !members.isEmpty else {
            label(emptyLabel, bounds, 13, .secondaryLabelColor)
            return
        }
        let width = min(116, floor(bounds.width * 0.19))
        let gap = floor(bounds.width * 0.075)
        let main = NSRect(x: 6, y: bounds.midY - 43, width: width, height: 86)
        let hub = NSRect(x: main.maxX + gap, y: bounds.midY - 53, width: width, height: 106)
        let start = hub.maxX + gap * 1.4
        link(main, hub, active: true)
        for (index, member) in members.enumerated() {
            let y = bounds.midY + (CGFloat(index) - CGFloat(members.count - 1) / 2) * spacing
            let box = NSRect(x: start, y: y - 22, width: bounds.width - start - 10, height: 44)
            let active = member.id == selected
            link(hub, box, active: active)
            card(box, active: active)
            hits.append((box, member.id))
            let state = member.state
            let color: NSColor = ["failed", "blocked", "error"].contains(state) ? .systemOrange :
                (["running", "starting", "working"].contains(state) ? .systemGreen : .secondaryLabelColor)
            color.setFill()
            NSBezierPath(ovalIn: NSRect(x: start + 11, y: y - 3, width: 6, height: 6)).fill()
            var text = NSRect(x: start + 25, y: y - 17, width: box.width - 88, height: 16)
            label(member.label, text, 13, .labelColor, alignment: .left, bold: true)
            text.origin.y += 17
            text.size.width += 35
            let detail = [member.model, member.effort].compactMap { $0 }.joined(separator: " · ")
            label(detail, text, 11, .secondaryLabelColor, alignment: .left)
            label(member.stateText, NSRect(x: box.maxX - 64, y: y - 14, width: 53, height: 20),
                  12, color, alignment: .right)
        }
        hits.append((main, "agy"))
        for (box, symbol, title, subtitle) in [(main, "person.crop.circle", "主 Agent", "发起方"),
                                               (hub, "point.3.connected.trianglepath.dotted", "Ferret", "\(members.count) 个 helper")] {
            card(box, active: box == hub || selected == "agy")
            let image = NSImage(systemSymbolName: symbol, accessibilityDescription: title)?
                .withSymbolConfiguration(.init(paletteColors: [.labelColor]))
            let icon = NSRect(x: box.midX - 11, y: box.midY - 31, width: 22, height: 22)
            image?.draw(in: icon, from: .zero, operation: .sourceOver, fraction: 1, respectFlipped: true, hints: nil)
            label(title, NSRect(x: box.minX, y: box.midY - 6, width: width, height: 20), 14, .labelColor, bold: true)
            label(subtitle, NSRect(x: box.minX, y: box.midY + 14, width: width, height: 18), 12, .secondaryLabelColor)
        }
    }
}
