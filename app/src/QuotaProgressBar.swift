import Cocoa

final class QuotaProgressBar: NSView {
    private static let trackHeight: CGFloat = 6
    private static let markerWidth: CGFloat = 3.5
    private static let markerHeight: CGFloat = 10

    let percent: Double
    let referencePercent: Double?

    var trackRect: NSRect {
        NSRect(x: bounds.minX, y: bounds.midY - Self.trackHeight / 2,
               width: bounds.width, height: Self.trackHeight)
    }

    init(percent: Double?, referencePercent: Double? = nil, reserveReferenceHeight: Bool = false) {
        self.percent = percent ?? 0
        self.referencePercent = referencePercent
        super.init(frame: .zero)
        translatesAutoresizingMaskIntoConstraints = false
        let height = referencePercent != nil || reserveReferenceHeight ? Self.markerHeight : Self.trackHeight
        heightAnchor.constraint(equalToConstant: height).isActive = true

        let summary = QuotaPace.summary(actualRemaining: percent, referenceRemaining: referencePercent)
        toolTip = summary
        setAccessibilityElement(true)
        setAccessibilityRole(.image)
        setAccessibilityLabel(summary)
    }

    required init?(coder: NSCoder) { fatalError() }

    override var isFlipped: Bool { true }

    override func draw(_ dirtyRect: NSRect) {
        guard !bounds.isEmpty else { return }
        let track = trackRect
        let radius = track.height / 2
        Theme.progressTrack.setFill()
        NSBezierPath(roundedRect: track, xRadius: radius, yRadius: radius).fill()

        let fraction = min(max(percent / 100, 0), 1)
        if fraction > 0 {
            var fill = track
            fill.size.width = min(track.width, max(4, track.width * fraction))
            Theme.barTint(for: percent).setFill()
            NSBezierPath(roundedRect: fill, xRadius: radius, yRadius: radius).fill()
        }

        if let referencePercent { drawMarker(at: referencePercent) }
    }

    private func drawMarker(at reference: Double) {
        guard let context = NSGraphicsContext.current?.cgContext else { return }
        let width = min(Self.markerWidth, bounds.width)
        let radius = width / 2
        let position = bounds.minX + bounds.width * CGFloat(reference / 100)
        let center = min(max(position, bounds.minX + radius), bounds.maxX - radius)
        let rect = NSRect(x: center - radius, y: bounds.midY - Self.markerHeight / 2,
                          width: width, height: Self.markerHeight)

        context.saveGState()
        NSBezierPath(roundedRect: rect, xRadius: radius, yRadius: radius).addClip()

        // Inset the shadow source so the blur fades within the capsule at both endpoints.
        let backing = rect.insetBy(dx: width / 6, dy: 0.85)
        context.saveGState()
        context.setShadow(offset: CGSize(width: 0, height: -0.35), blur: 0.55, color: NSColor.black.cgColor)
        Theme.paceGlassShadow.setFill()
        NSBezierPath(roundedRect: backing, xRadius: backing.width / 2, yRadius: backing.width / 2).fill()
        context.restoreGState()

        let body = NSGradient(colors: [Theme.paceGlassTop, Theme.paceGlassMiddle, Theme.paceGlassBottom],
                              atLocations: [0, 0.56, 1], colorSpace: .sRGB)
        body?.draw(from: NSPoint(x: center, y: rect.minY), to: NSPoint(x: center, y: rect.maxY), options: [])

        let rimWidth: CGFloat = 0.5
        let rimRadius = max(0, radius - rimWidth / 2)
        let rim = NSBezierPath(roundedRect: rect.insetBy(dx: rimWidth / 2, dy: rimWidth / 2),
                               xRadius: rimRadius, yRadius: rimRadius)
        rim.lineWidth = rimWidth
        Theme.paceGlassBorder.setStroke()
        rim.stroke()

        let highlight = NSBezierPath()
        let highlightX = center - width / 8
        highlight.move(to: NSPoint(x: highlightX, y: rect.minY + 1.35))
        highlight.line(to: NSPoint(x: highlightX, y: rect.minY + 3.4))
        highlight.lineWidth = 0.55
        highlight.lineCapStyle = .round
        Theme.paceGlassHighlight.setStroke()
        highlight.stroke()
        context.restoreGState()
    }

    override func viewDidChangeEffectiveAppearance() {
        super.viewDidChangeEffectiveAppearance()
        needsDisplay = true
    }
}
