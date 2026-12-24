import Cocoa

/// Store an absolute end time while reading history. A nil end follows the clock.
final class TimelineScroll: NSView {
    override var mouseDownCanMoveWindow: Bool { false }
    private(set) var earliest: Double = 0
    private(set) var now: Double = 0
    private(set) var pinnedEnd: Double?
    static let duration: Double = 30 * 60
    var onChange: (() -> Void)?
    var end: Double { pinnedEnd ?? now }
    var start: Double { max(earliest, end - Self.duration) }
    var hasHistory: Bool { now - earliest > Self.duration }

    private var dragOffset: CGFloat = 0
    private var handle: NSRect {
        let length = min(bounds.width, max(30, bounds.width * Self.duration / max(1, now - earliest)))
        let progress = (end - earliest - Self.duration) / max(0.0001, now - earliest - Self.duration)
        return NSRect(x: (bounds.width - length) * progress, y: bounds.midY - 3, width: length, height: 6)
    }

    init() {
        super.init(frame: .zero)
        isHidden = true
        setAccessibilityElement(true)
        setAccessibilityRole(.scrollBar)
        setAccessibilityLabel("协作时间线")
    }
    required init?(coder: NSCoder) { fatalError() }

    override func draw(_ dirtyRect: NSRect) {
        Theme.separator.setFill()
        let track = NSRect(x: 0, y: bounds.midY - 2, width: bounds.width, height: 4)
        NSBezierPath(roundedRect: track, xRadius: 2, yRadius: 2).fill()
        NSColor.secondaryLabelColor.setFill()
        NSBezierPath(roundedRect: handle, xRadius: 3, yRadius: 3).fill()
    }

    override func mouseDown(with event: NSEvent) {
        let x = convert(event.locationInWindow, from: nil).x
        dragOffset = (handle.minX...handle.maxX).contains(x) ? x - handle.minX : handle.width / 2
        mouseDragged(with: event)
    }

    override func mouseDragged(with event: NSEvent) {
        let x = convert(event.locationInWindow, from: nil).x - dragOffset
        let fraction = min(1, max(0, x / max(1, bounds.width - handle.width)))
        move(to: earliest + Self.duration + fraction * (now - earliest - Self.duration))
    }

    override func accessibilityPerformIncrement() -> Bool { move(to: end + 60); return true }
    override func accessibilityPerformDecrement() -> Bool { move(to: end - 60); return true }

    func update(rows: [Collaboration.Member], notes: [Collaboration.Note], now: Double, reset: Bool) {
        self.now = now
        earliest = min(now - 5, rows.compactMap(\.createdAt).min() ?? now, notes.map(\.stamp).min() ?? now)
        isHidden = !hasHistory
        if reset || !hasHistory { pinnedEnd = nil }
        move(to: end)
    }

    func move(to proposed: Double) {
        let firstEnd = earliest + Self.duration
        pinnedEnd = hasHistory && proposed < now - 0.01 ? max(firstEnd, proposed) : nil
        needsDisplay = true
        onChange?()
    }

}

final class TimelineViewport: NSScrollView {
    let timeline = TimelineScroll()
    override func scrollWheel(with event: NSEvent) {
        let shifted = event.modifierFlags.contains(.shift)
        let horizontal = event.scrollingDeltaX
        let vertical = event.scrollingDeltaY
        guard timeline.hasHistory, shifted || abs(horizontal) > abs(vertical) else {
            return super.scrollWheel(with: event)
        }
        let pixels = (horizontal == 0 ? vertical : horizontal) * (event.hasPreciseScrollingDeltas ? 1 : 24)
        let width = max(1, contentSize.width - HerdrTimeScale.leading(contentSize.width) - 73)
        timeline.move(to: timeline.end - Double(pixels / width) * TimelineScroll.duration)
    }
}

/// AppKit can initiate a background move before a transparent view sees its drag.
final class FerretWindow: NSWindow {
    private var suppressingMove = false

    private func restoreMove() {
        guard suppressingMove else { return }
        suppressingMove = false
        isMovableByWindowBackground = true
    }

    override func sendEvent(_ event: NSEvent) {
        if event.type == .leftMouseDown {
            // A menu or a cancelled gesture may have consumed the previous mouse-up.
            restoreMove()
            if isMovableByWindowBackground, let content = contentView {
                let point = content.superview?.convert(event.locationInWindow, from: nil) ?? event.locationInWindow
                let hit = content.hitTest(point)
                if hit is HelperGraph || hit is TimelineScroll {
                    suppressingMove = true
                    isMovableByWindowBackground = false
                }
            }
        }
        super.sendEvent(event)
        if event.type == .leftMouseUp { restoreMove() }
    }

    override func resignKey() {
        restoreMove()
        super.resignKey()
    }
}
