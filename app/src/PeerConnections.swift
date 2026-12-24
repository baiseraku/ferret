import Cocoa

struct PeerLink: Decodable, Equatable {
    let id, a, b, first, second: String
    var state: String {
        if [first, second].contains("unknown") { return "通知未确认" }
        if [first, second].contains("pending") { return "等待空闲通知" }
        return "已连接"
    }
    func joins(_ x: String, _ y: String) -> Bool {
        (a == x && b == y) || (a == y && b == x)
    }
}

extension HelperGraph {
    var portX: CGFloat { HerdrTimeScale.leading(bounds.width) - 39 }
    var agents: [Collaboration.Member] { [leader].compactMap { $0 } + members }

    func drawPeers() {
        guard linkable else { return }
        let centers = Dictionary(uniqueKeysWithValues: hits.map { ($0.1, NSPoint(x: portX, y: $0.0.midY)) })
        func curve(_ start: NSPoint, _ end: NSPoint, _ color: NSColor, _ dashed: Bool) {
            let path = NSBezierPath()
            path.move(to: start)
            let bend = min(42, 16 + abs(end.y - start.y) * 0.11)
            path.curve(to: end, controlPoint1: NSPoint(x: start.x + bend, y: start.y),
                       controlPoint2: NSPoint(x: end.x + bend, y: end.y))
            if dashed { path.setLineDash([4, 3], count: 2, phase: 0) }
            path.lineWidth = 1.8
            color.setStroke()
            path.stroke()
        }
        for link in peers {
            guard let a = centers[link.a], let b = centers[link.b] else { continue }
            let color = link.state == "已连接" ? Theme.accent : NSColor.systemOrange
            curve(a, b, [link.a, link.b].contains(selected) ? color : color.withAlphaComponent(0.65),
                  link.state != "已连接")
        }
        if let drag, let start = centers[drag.id] {
            let target = hits.first { $0.0.contains(drag.point) && $0.1 != drag.id }
            curve(start, target.flatMap { centers[$0.1] } ?? drag.point, Theme.accent, true)
        }
        for (rect, id) in hits {
            let box = NSRect(x: portX - 5, y: rect.midY - 5, width: 10, height: 10)
            let active = peers.filter { $0.a == id || $0.b == id }
            let hover = drag.map { rect.contains($0.point) || id == $0.id } ?? false
            let port = NSBezierPath(ovalIn: hover ? box.insetBy(dx: -2, dy: -2) : box)
            (active.isEmpty && !hover ? NSColor.controlBackgroundColor : Theme.accent).setFill()
            port.fill()
            Theme.accent.setStroke()
            port.lineWidth = 1.6
            port.stroke()
            let details = active.map { link in
                let name = agents.first { $0.id == (link.a == id ? link.b : link.a) }?.label ?? ""
                return name + " · " + link.state
            }
            hint((["拖到另一行建立自由通信，点按管理连接"] + details).joined(separator: "\n"),
                 in: box.insetBy(dx: -7, dy: -7))
        }
    }

    func finishLink(_ point: NSPoint) {
        guard let start = drag else { return }
        drag = nil
        guard linkable, !locked, agents.contains(where: { $0.id == start.id }),
              let to = hits.first(where: { $0.0.contains(point) })?.1 else { return }
        if to != start.id {
            if !peers.contains(where: { $0.joins(start.id, to) }) {
                changeLink?(start.id, to, nil)
            } else { manage(start.id, at: point) }
        } else if abs(point.x - portX) < 12 {
            manage(start.id, at: point)
        }
    }

    func manage(_ source: String, at point: NSPoint) {
        guard linkable, !locked else { return }
        let menu = NSMenu()
        menu.addItem(withTitle: "自由通信 · 双方各收到一次通知", action: nil, keyEquivalent: "")
        menu.addItem(.separator())
        for row in agents where row.id != source {
            let link = peers.first { $0.joins(source, row.id) }
            let action = link.map { "断开（" + $0.state + "）" } ?? "连接"
            let title = action + "  " + row.label + " · " + (row.address ?? "")
            let item = menu.addItem(withTitle: title, action: #selector(selectPeer(_:)), keyEquivalent: "")
            item.target = self
            item.representedObject = [source, row.id, link?.id ?? ""]
        }
        menu.popUp(positioning: nil, at: point, in: self)
    }

    @objc private func selectPeer(_ item: NSMenuItem) {
        guard let pair = item.representedObject as? [String], !locked, linkable else { return }
        changeLink?(pair[0], pair[1], pair[2].isEmpty ? nil : pair[2])
    }
}

/// Only start a bridge process while an introduction is pending, even if the page is closed.
enum PeerDelivery {
    private static var running = false
    static func drain() {
        guard !running, FileManager.default.fileExists(atPath: SUPPORT + "/peer-pending") else { return }
        running = true
        DispatchQueue.global(qos: .utility).async {
            let response = try? HelperBridge.run(Data(#"{"notifyPeers":true}"#.utf8), timeout: 80)
            let again = response.flatMap { try? JSONDecoder().decode([String: Bool].self, from: $0) }?["again"]
            DispatchQueue.main.async {
                running = false
                if again == true { drain() }
            }
        }
    }
}
