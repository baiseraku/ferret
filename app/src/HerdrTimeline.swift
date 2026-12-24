import Cocoa

struct HerdrTimeScale {
    let start: Double
    let end: Double
    let left: CGFloat
    let right: CGFloat
    let live: Bool

    static func leading(_ width: CGFloat) -> CGFloat { min(218, floor(width * 0.33)) + 13 }

    init(window: TimelineScroll, width: CGFloat) {
        start = window.start
        end = window.end
        live = window.pinnedEnd == nil
        left = Self.leading(width)
        right = max(left + 1, width - 73)
    }

    func position(_ stamp: Double) -> CGFloat {
        let fraction = min(1, max(0, (stamp - start) / (end - start)))
        return left + CGFloat(fraction) * (right - left)
    }
}

extension HelperGraph {
    private func stroke(_ from: NSPoint, _ to: NSPoint, color: NSColor,
                        width: CGFloat = 1, dashed: Bool = false) {
        let path = NSBezierPath()
        path.move(to: from)
        path.line(to: to)
        path.lineWidth = width
        path.lineCapStyle = .round
        if dashed { path.setLineDash([2, 4], count: 2, phase: 0) }
        color.setStroke()
        path.stroke()
    }

    private func dot(_ point: NSPoint, radius: CGFloat, color: NSColor, open: Bool = false) {
        let box = NSRect(x: point.x - radius, y: point.y - radius, width: 2 * radius, height: 2 * radius)
        let path = NSBezierPath(ovalIn: box)
        (open ? NSColor.controlBackgroundColor : color).setFill()
        path.fill()
        color.setStroke()
        path.lineWidth = 1.5
        path.stroke()
    }

    private func axis(_ scale: HerdrTimeScale) {
        let span = scale.end - scale.start
        let formatter = DateFormatter()
        formatter.dateFormat = span < 300 ? "HH:mm:ss" : "HH:mm"
        let tickWidth: CGFloat = 65
        let count = max(2, min(5, Int((scale.right - scale.left) / tickWidth)))
        for i in 0...count {
            let time = scale.start + span * Double(i) / Double(count)
            let x = scale.position(time)
            stroke(NSPoint(x: x, y: headerHeight), NSPoint(x: x, y: bounds.maxY - 4),
                   color: Theme.separator, dashed: i != count)
            let title = i == count && scale.live ? "现在" : formatter.string(from: Date(timeIntervalSince1970: time))
            let shift: CGFloat = i == count && !scale.live ? 10 : 0
            label(title, NSRect(x: x - tickWidth / 2 - shift, y: 1, width: tickWidth, height: 22), 11, .secondaryLabelColor)
        }
        formatter.dateFormat = "MM-dd"
        let day = formatter.string(from: Date(timeIntervalSince1970: scale.start))
        let lastDay = formatter.string(from: Date(timeIntervalSince1970: scale.end))
        let heading = scale.live ? (linkable ? "拖动圆点连线" : "Agent") : (day == lastDay ? "Agent  ·  " + day : day + " → " + lastDay)
        label(heading, NSRect(x: 10, y: 1, width: scale.left - 44, height: 22), 12, .secondaryLabelColor, alignment: .left)
        label(scale.live ? "状态" : "当前状态", NSRect(x: scale.right + 10, y: 1, width: 52, height: 22), 12, .secondaryLabelColor)
    }

    private func branch(at x: CGFloat, from: CGFloat, to: CGFloat, color: NSColor) {
        let path = NSBezierPath()
        let radius = min(9, max(0, bounds.width - 73 - x))
        path.move(to: NSPoint(x: x, y: from))
        path.line(to: NSPoint(x: x, y: to - radius))
        path.curve(to: NSPoint(x: x + radius, y: to), controlPoint1: NSPoint(x: x, y: to - radius / 3),
                   controlPoint2: NSPoint(x: x + radius / 3, y: to))
        path.lineWidth = 1.6
        color.setStroke()
        path.stroke()
        dot(NSPoint(x: x, y: from), radius: 2.6, color: color, open: true)
    }

    private func drawMessage(x: CGFloat, from: CGFloat, to: CGFloat, color: NSColor) {
        let sign: CGFloat = to > from ? 1 : -1
        let end = NSPoint(x: x, y: to)
        stroke(NSPoint(x: x, y: from), end, color: color, width: 1.5, dashed: abs(to - from) > 24)
        dot(NSPoint(x: x, y: from), radius: 1.8, color: color)
        for dx: CGFloat in [-3.5, 3.5] {
            stroke(NSPoint(x: x + dx, y: to - sign * 4), end, color: color, width: 1.7)
        }
    }

    func drawTimeline(_ rows: [Collaboration.Member]) {
        guard bounds.width > 280 else { return }
        guard let window = (enclosingScrollView as? TimelineViewport)?.timeline else { return }
        let scale = HerdrTimeScale(window: window, width: bounds.width)
        let clock = DateFormatter()
        clock.dateFormat = "MM-dd HH:mm:ss"
        func time(_ t: Double) -> String { clock.string(from: Date(timeIntervalSince1970: t)) }
        func y(_ index: Int) -> CGFloat { headerHeight + (CGFloat(index) + 0.5) * spacing }
        let positions = Dictionary(uniqueKeysWithValues: rows.enumerated().map { ($1.id, y($0)) })
        for (i, member) in rows.enumerated() {
            let rect = NSRect(x: 0, y: y(i) - spacing / 2, width: bounds.width, height: spacing)
            hits.append((rect, member.id))
            if selected == member.id {
                Theme.accentSoft.setFill()
                NSBezierPath(roundedRect: rect.insetBy(dx: 0, dy: 1), xRadius: 10, yRadius: 10).fill()
            }
            let detail = (member.address ?? "") + " · " + member.recovery
            let name = (member.parentID == nil ? "主 · " : "  ↳ ") + member.label
            let width = scale.left - (linkable ? 61 : 34)
            label(name, NSRect(x: 10, y: y(i) - 17, width: width, height: 17),
                  13, .labelColor, alignment: .left, bold: true)
            label(detail, NSRect(x: 10, y: y(i) + 1, width: width, height: 15),
                  11, .secondaryLabelColor, alignment: .left)
            let created = member.createdAt.map { time($0) } ?? "未知"
            let hint = [member.label, member.model, detail, "终端创建于 " + created].compactMap { $0 }.joined(separator: " · ")
            self.hint(hint, in: NSRect(x: 0, y: rect.minY, width: width, height: rect.height))
        }
        axis(scale)
        for (i, member) in rows.enumerated() {
            let isSelected = selected == member.id
            let color: NSColor = isSelected ? Theme.accent : .secondaryLabelColor
            let created = member.createdAt ?? scale.start
            let start = scale.position(created)
            let right = NSPoint(x: scale.right, y: y(i))
            let line = isSelected ? color : color.withAlphaComponent(0.6)
            if created <= scale.end {
                let parent = member.parentID.flatMap { positions[$0] }
                let fork = parent != nil && created >= scale.start
                if fork, let parent { branch(at: start, from: parent, to: y(i), color: line) }
                let origin = NSPoint(x: min(start + (fork ? 9 : 0), scale.right), y: y(i))
                stroke(origin, right, color: line, width: isSelected ? 2.5 : 1.6)
                if parent == nil && created >= scale.start { dot(origin, radius: 3, color: color, open: true) }
            }
            let state: NSColor
            switch member.state {
            case "working": state = Theme.accent
            case "blocked": state = .systemOrange
            case "error": state = Theme.bad
            default: state = .secondaryLabelColor
            }
            if scale.live { dot(right, radius: 3.5, color: state, open: member.state == "idle") }
            label(member.stateText, NSRect(x: scale.right + 10, y: y(i) - 10, width: 52, height: 20),
                  12, state)
        }

        for note in timelineNotes where note.stamp >= scale.start && note.stamp <= scale.end {
            let from = positions[note.sender]
            let to = positions[note.recipient]
            let x = scale.position(note.stamp)
            guard let anchor = from ?? to else { continue }
            let upper = anchor - 14
            let a = from ?? upper
            let b = to ?? upper
            guard a != b, from != nil || note.sender.hasPrefix("user:"),
                  to != nil || note.recipient.hasPrefix("user:") else { continue }
            drawMessage(x: x, from: a, to: b, color: Theme.accent)
            let hit = NSRect(x: x - 6, y: min(a, b) - 3, width: 12, height: abs(b - a) + 6)
            let hint = time(note.stamp) + "  " + String(note.body.prefix(160))
            self.hint(hint, in: hit)
        }
    }
}
