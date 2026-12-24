import Cocoa

func runCollaborationViewTests() {
    runBoardViewTests()
    let teams = ["/Users/example/Ferret", "/srv/a/shared/data", "/srv/b/shared/data"].map {
        Collaboration.Team(key: $0, team: "2 个 Agent", project: $0, members: [])
    }
    precondition(Collaboration.workspaceTitles(teams) == [
        "Ferret  ·  2 个 Agent", "a/shared/data  ·  2 个 Agent", "b/shared/data  ·  2 个 Agent"
    ])
    let page = HelperDashboard()
    page.setFrameSize(NSSize(width: 534, height: 460))
    let mode = page.subviews.first { $0.identifier?.rawValue == "collaboration-mode" } as! CollaborationSlider
    for native in [true, false, true] {
        page.display(Collaboration(groups: [], notes: [], key: nil, launch: false, core: native ? "offline" : nil))
        page.layoutSubtreeIfNeeded()
        precondition(mode.isEnabled && mode.selection == (native ? .herdr : .desktop))
        precondition(!page.subviews.contains { $0 is NSPopUpButton && $0.frame.intersects(mode.frame) })
    }
    for (index, selection) in CollaborationMode.allCases.enumerated() {
        page.display(Collaboration(groups: [], notes: [], key: nil, launch: false, mode: selection))
        page.layoutSubtreeIfNeeded()
        precondition(mode.selection == selection && mode.integerValue == index)
        let center = mode.bounds.width * (CGFloat(index) + 0.5) / 4
        precondition(Int(mode.position(at: center).rounded()) == index)
        precondition(page.subviews.first { $0 is CollaborationPlaceholder }!.isHidden == selection.managed)
        precondition(page.subviews.first { $0 is NSPopUpButton }!.isHidden != selection.managed)
    }
    let timeline = TimelineScroll()
    let parent = Collaboration.Member(id: "a", name: "main", state: "idle", model: nil, effort: nil, createdAt: 10)
    timeline.update(rows: [parent], notes: [], now: 1810, reset: true)
    precondition(!timeline.hasHistory && timeline.start == 10)
    timeline.update(rows: [parent], notes: [], now: 4210, reset: false)
    precondition(timeline.hasHistory && timeline.start == 2410 && timeline.end == 4210)
    timeline.move(to: 2500)
    timeline.update(rows: [parent], notes: [], now: 4215, reset: false)
    precondition(timeline.start == 700 && timeline.end == 2500)
    timeline.move(to: -1)
    precondition(timeline.start == 10 && timeline.end == 1810)
    timeline.move(to: timeline.now)
    precondition(timeline.pinnedEnd == nil && timeline.start == 2415)
    timeline.move(to: 2200)
    timeline.update(rows: [parent], notes: [], now: 4215, reset: true)
    precondition(timeline.pinnedEnd == nil)

    let graph = HelperGraph(frame: NSRect(x: 0, y: 0, width: 520, height: 150))
    graph.leader = parent
    graph.members = [.init(id: "b", name: "second", state: "idle", model: nil, effort: nil)]
    graph.linkable = true
    graph.hits = [(NSRect(x: 0, y: 28, width: 520, height: 52), "a"),
                  (NSRect(x: 0, y: 80, width: 520, height: 52), "b")]
    var changes = 0
    graph.changeLink = { a, b, old in
        precondition(a == "a" && b == "b" && old == nil)
        changes += 1
    }
    for y: CGFloat in [8, 110, 180] {
        graph.drag = ("a", NSPoint(x: graph.portX, y: 50))
        graph.finishLink(NSPoint(x: graph.portX, y: y))
        precondition(graph.drag == nil)
    }
    precondition(changes == 1)
    precondition(!graph.mouseDownCanMoveWindow && !timeline.mouseDownCanMoveWindow)
    let window = FerretWindow(contentRect: NSRect(x: 100, y: 100, width: 520, height: 180),
                          styleMask: [.titled, .fullSizeContentView], backing: .buffered, defer: false)
    window.isMovableByWindowBackground = true
    let slider = CollaborationSlider()
    slider.frame = NSRect(x: 10, y: 50, width: 300, height: 30)
    window.contentView!.addSubview(slider)
    let receiver = ModeReceiver()
    slider.target = receiver
    slider.action = #selector(ModeReceiver.applyMode(_:))
    func slide(_ type: NSEvent.EventType, x: CGFloat) -> NSEvent {
        NSEvent.mouseEvent(with: type, location: slider.convert(NSPoint(x: x, y: 15), to: nil),
                           modifierFlags: [], timestamp: ProcessInfo.processInfo.systemUptime,
                           windowNumber: window.windowNumber, context: nil,
                           eventNumber: 1, clickCount: 1, pressure: 1)!
    }
    NSApp.postEvent(slide(.leftMouseUp, x: 290), atStart: true)
    NSApp.postEvent(slide(.leftMouseDragged, x: 120), atStart: true)
    slider.mouseDown(with: slide(.leftMouseDown, x: 20))
    precondition(receiver.choices == [.t3code] && window.isMovableByWindowBackground)
    slider.removeFromSuperview()
    let viewport = TimelineViewport(frame: graph.frame)
    viewport.documentView = graph
    window.contentView!.addSubview(viewport)
    let initialFrame = window.frame
    func dispatch(_ type: NSEvent.EventType, y: CGFloat) {
        let point = graph.convert(NSPoint(x: graph.portX, y: y), to: nil)
        let event = NSEvent.mouseEvent(with: type, location: point, modifierFlags: [],
                                       timestamp: ProcessInfo.processInfo.systemUptime,
                                       windowNumber: window.windowNumber, context: nil,
                                       eventNumber: 1, clickCount: 1, pressure: 1)!
        precondition(window.contentView?.hitTest(point) === graph)
        // Test window policy independently of foreground-only AppKit delivery.
        if type == .leftMouseDown {
            window.sendEvent(event)
            precondition(!window.isMovableByWindowBackground)
            if graph.drag == nil { graph.mouseDown(with: event) }
        } else if type == .leftMouseDragged {
            graph.mouseDragged(with: event)
            precondition(!window.isMovableByWindowBackground)
        } else {
            graph.mouseUp(with: event)
            window.sendEvent(event)
        }
        precondition(window.frame == initialFrame)
    }
    dispatch(.leftMouseDown, y: 54)
    dispatch(.leftMouseDragged, y: 106)
    precondition(graph.drag?.id == "a" && graph.drag?.point.y == 106)
    dispatch(.leftMouseUp, y: 106)
    precondition(graph.drag == nil && changes == 2 && window.isMovableByWindowBackground)
    print("PASS: link drag keeps window stationary")
    let link = PeerLink(id: "ab", a: "a", b: "b", first: "pending", second: "sent")
    precondition(link.joins("b", "a") && link.state == "等待空闲通知")
    let scroll = NSScrollView(frame: NSRect(x: 0, y: 0, width: 490, height: 132))
    let list = MessageCards()
    scroll.documentView = list
    let notes = (0..<10).map { i in
        Collaboration.Note(sender: "a", recipient: "user:ferret", body: String(repeating: "长消息\n", count: 14),
                           stamp: Double(i))
    }
    list.update(Array(notes.prefix(9)), members: [parent], reset: true)
    list.resize()
    precondition(list.cards.count == 9 && !list.cards.contains { $0.expanded })
    let card = list.cards[8]
    let height = card.frame.height
    card.header.performClick(nil)
    precondition(card.expanded && card.frame.height > height + 100)
    let position = list.visibleRect.minY
    list.update(Array(notes.dropFirst()), members: [parent], reset: false)
    precondition(list.cards[7] === card && card.expanded && list.visibleRect.minY < position)
    card.header.performClick(nil)
    precondition(!card.expanded && card.frame.height == height)
    list.update([], members: [], reset: true)
    precondition(list.cards.isEmpty)
    print("PASS: message disclosure, reading position and 30-minute timeline")
}

private final class ModeReceiver: NSObject {
    var choices = [CollaborationMode]()
    @objc func applyMode(_ slider: CollaborationSlider) { choices.append(slider.selection) }
}
