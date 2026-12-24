import AppKit
import QuartzCore

/// Single-line title strip that clips without ellipsis and pans horizontally when the title overflows.
final class PreviewScrollableTitleView: NSView {
    private let label = makeLabel("", size: 15, weight: .semibold)
    private let fadeMask = CAGradientLayer()
    private var textWidth: CGFloat = 0
    private var scrollOffset: CGFloat = 0
    private var dragStartX: CGFloat?
    private var dragStartOffset: CGFloat = 0

    var stringValue: String {
        get { label.stringValue }
        set { setTitle(newValue) }
    }

    var currentOffset: CGFloat { scrollOffset }
    var maxOffset: CGFloat { max(0, textWidth - bounds.width) }
    var canScrollHorizontally: Bool { maxOffset > 1 }
    override var mouseDownCanMoveWindow: Bool { !canScrollHorizontally }

    override var intrinsicContentSize: NSSize {
        NSSize(width: ceil(textWidth), height: max(20, ceil(label.intrinsicContentSize.height)))
    }

    init() {
        super.init(frame: .zero)
        translatesAutoresizingMaskIntoConstraints = false
        wantsLayer = true
        layer?.masksToBounds = true
        label.translatesAutoresizingMaskIntoConstraints = true
        label.maximumNumberOfLines = 1
        label.lineBreakMode = .byClipping
        addSubview(label)
        setContentHuggingPriority(.defaultHigh, for: .horizontal)
        setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        setAccessibilityRole(.staticText)
        fadeMask.startPoint = CGPoint(x: 0, y: 0.5)
        fadeMask.endPoint = CGPoint(x: 1, y: 0.5)
    }

    required init?(coder: NSCoder) { fatalError() }

    func setTitle(_ text: String) {
        let changed = label.stringValue != text
        label.stringValue = text
        setAccessibilityValue(text)
        textWidth = ceil(label.intrinsicContentSize.width)
        if changed { scrollOffset = 0 }
        invalidateIntrinsicContentSize()
        needsLayout = true
    }

    func pan(by deltaX: CGFloat) {
        guard canScrollHorizontally else { scrollOffset = 0; return }
        scrollOffset = min(maxOffset, max(0, scrollOffset - deltaX))
        positionLabel()
    }

    override func layout() {
        super.layout()
        scrollOffset = min(maxOffset, max(0, scrollOffset))
        positionLabel()
        window?.invalidateCursorRects(for: self)
    }

    private func positionLabel() {
        let height = ceil(label.intrinsicContentSize.height)
        let y = floor((bounds.height - height) / 2)
        label.frame = NSRect(x: -scrollOffset, y: y, width: max(textWidth, bounds.width), height: height)
        updateFadeMask()
    }

    private func updateFadeMask() {
        guard bounds.width > 8, canScrollHorizontally else {
            layer?.mask = nil
            return
        }
        let leftFade = scrollOffset > 1
        let rightFade = scrollOffset < maxOffset - 1
        let edge = min(20 / bounds.width, 0.25)
        let clear = NSColor.clear.cgColor
        let solid = NSColor.black.cgColor
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        fadeMask.frame = bounds
        fadeMask.colors = [leftFade ? clear : solid, solid, solid, rightFade ? clear : solid]
        fadeMask.locations = [0, NSNumber(value: Double(edge)),
                              NSNumber(value: Double(1 - edge)), 1]
        layer?.mask = fadeMask
        CATransaction.commit()
    }

    override func hitTest(_ point: NSPoint) -> NSView? {
        guard !isHidden, bounds.contains(convert(point, from: superview)) else { return nil }
        return self
    }

    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { canScrollHorizontally }

    override func mouseDown(with event: NSEvent) {
        guard canScrollHorizontally else { super.mouseDown(with: event); return }
        dragStartX = convert(event.locationInWindow, from: nil).x
        dragStartOffset = scrollOffset
        NSCursor.closedHand.set()
    }

    override func mouseDragged(with event: NSEvent) {
        guard canScrollHorizontally, let startX = dragStartX else { super.mouseDragged(with: event); return }
        let currentX = convert(event.locationInWindow, from: nil).x
        scrollOffset = min(maxOffset, max(0, dragStartOffset - (currentX - startX)))
        positionLabel()
        NSCursor.closedHand.set()
    }

    override func mouseUp(with event: NSEvent) {
        guard dragStartX != nil else { super.mouseUp(with: event); return }
        dragStartX = nil
        if canScrollHorizontally { NSCursor.openHand.set() }
    }

    override func scrollWheel(with event: NSEvent) {
        guard canScrollHorizontally else { super.scrollWheel(with: event); return }
        if abs(event.scrollingDeltaX) > 0.01 {
            pan(by: event.scrollingDeltaX)
        } else if abs(event.scrollingDeltaY) > 0.01 {
            pan(by: event.scrollingDeltaY)
        }
    }

    override func resetCursorRects() {
        if canScrollHorizontally { addCursorRect(bounds, cursor: .openHand) }
    }
}
