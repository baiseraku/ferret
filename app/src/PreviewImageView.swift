import AppKit

final class PreviewImageView: NSView, PreviewRenderer {
    let image: NSImage
    let pixels: NSSize
    private var manualScale: CGFloat?
    private var offset = NSPoint.zero
    var detailChanged: (() -> Void)?
    var annotationGeometryChanged: (() -> Void)?

    var view: NSView { self }
    var supportsZoom: Bool { true }
    var detail: String? {
        "\(Int(pixels.width)) × \(Int(pixels.height)) px · \(Int((scale / actualScale * 100).rounded()))%"
    }

    convenience init?(url: URL) {
        guard let image = NSImage(contentsOf: url), image.isValid else { return nil }
        let representation = image.representations.max { $0.pixelsWide < $1.pixelsWide }
        let pixels = representation.map { NSSize(width: $0.pixelsWide, height: $0.pixelsHigh) } ?? image.size
        guard pixels.width > 0, pixels.height > 0 else { return nil }
        self.init(image: image, pixels: pixels)
        setAccessibilityLabel(url.lastPathComponent)
    }

    convenience init(bitmap: CGImage) {
        let pixels = NSSize(width: bitmap.width, height: bitmap.height)
        self.init(image: NSImage(cgImage: bitmap, size: pixels), pixels: pixels)
    }

    private init(image: NSImage, pixels: NSSize) {
        self.image = image
        self.pixels = pixels
        super.init(frame: .zero)
        setAccessibilityRole(.image)
    }

    required init?(coder: NSCoder) { fatalError() }

    private var actualScale: CGFloat { 1 / (window?.backingScaleFactor ?? 1) }
    private var fitScale: CGFloat {
        let width = max(1, bounds.width - 40)
        let height = max(1, bounds.height - 40)
        let fit = min(width / pixels.width, height / pixels.height)
        return max(0.001, min(actualScale, fit))
    }
    var zoomRatio: CGFloat { scale / actualScale }
    private var scale: CGFloat { manualScale ?? fitScale }

    var imageRect: NSRect {
        let size = NSSize(width: pixels.width * scale, height: pixels.height * scale)
        return NSRect(x: bounds.midX - size.width / 2 + offset.x,
                      y: bounds.midY - size.height / 2 + offset.y, width: size.width, height: size.height)
    }

    var annotationBitmap: CGImage? { image.cgImage(forProposedRect: nil, context: nil, hints: nil) }

    override func layout() {
        super.layout()
        applyTransformUpdate()
    }

    private func applyTransformUpdate() {
        clampOffset()
        needsDisplay = true
        detailChanged?()
        annotationGeometryChanged?()
    }

    override func viewDidChangeBackingProperties() {
        super.viewDidChangeBackingProperties()
        needsLayout = true
    }

    override func draw(_ dirtyRect: NSRect) {
        NSColor.controlBackgroundColor.setFill()
        dirtyRect.fill()
        image.draw(in: imageRect, from: .zero, operation: .sourceOver, fraction: 1,
                   respectFlipped: true, hints: [.interpolation: NSImageInterpolation.high])
    }

    func zoom(_ action: PreviewZoom) {
        switch action {
        case .out: rescale(by: 1 / 1.25, around: NSPoint(x: bounds.midX, y: bounds.midY))
        case .zoomIn: rescale(by: 1.25, around: NSPoint(x: bounds.midX, y: bounds.midY))
        case .fit: manualScale = nil; offset = .zero; applyTransformUpdate()
        case .actual: manualScale = actualScale; offset = .zero; applyTransformUpdate()
        }
    }

    private func rescale(by factor: CGFloat, around point: NSPoint) {
        let ratio = scale
        let minimum = min(0.02 * actualScale, scale)
        let next = max(minimum, min(16 * actualScale, ratio * factor))
        let pivot = NSPoint(x: point.x - bounds.midX, y: point.y - bounds.midY)
        offset.x = pivot.x + (offset.x - pivot.x) * next / ratio
        offset.y = pivot.y + (offset.y - pivot.y) * next / ratio
        manualScale = next
        applyTransformUpdate()
    }

    private func clampOffset() {
        let x = max(0, (pixels.width * scale - bounds.width) / 2)
        let y = max(0, (pixels.height * scale - bounds.height) / 2)
        offset.x = max(-x, min(x, offset.x))
        offset.y = max(-y, min(y, offset.y))
    }

    func magnify(by magnification: CGFloat, around point: NSPoint) {
        rescale(by: exp(magnification), around: point)
    }

    func toggleSmartZoom(around point: NSPoint) {
        let fit = fitScale
        if manualScale == nil || abs(scale - fit) <= fit * 0.02 {
            let target = min(16 * actualScale, max(actualScale, fit * 2))
            rescale(by: target / scale, around: point)
        } else {
            zoom(.fit)
        }
    }

    override func magnify(with event: NSEvent) {
        magnify(by: event.magnification, around: convert(event.locationInWindow, from: nil))
    }

    override func smartMagnify(with event: NSEvent) {
        toggleSmartZoom(around: convert(event.locationInWindow, from: nil))
    }

    override func scrollWheel(with event: NSEvent) {
        let divisor: CGFloat = event.hasPreciseScrollingDeltas ? 200 : 12
        rescale(by: exp(event.scrollingDeltaY / divisor), around: convert(event.locationInWindow, from: nil))
    }

    override var mouseDownCanMoveWindow: Bool { false }

    override func mouseDown(with event: NSEvent) {}

    override func mouseDragged(with event: NSEvent) {
        offset.x += event.deltaX
        offset.y -= event.deltaY
        applyTransformUpdate()
        NSCursor.closedHand.set()
    }

    override func mouseUp(with event: NSEvent) { NSCursor.openHand.set() }

    override func resetCursorRects() {
        addCursorRect(bounds, cursor: .openHand)
    }
}
