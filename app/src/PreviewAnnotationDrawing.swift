import AppKit
import CoreText

enum PreviewAnnotationDrawing {
    // The drawing space has its origin at the top left, for both the overlay and PNG.
    static func point(_ unit: CGPoint, in rect: CGRect) -> CGPoint {
        CGPoint(x: rect.minX + unit.x * rect.width, y: rect.minY + unit.y * rect.height)
    }

    static func unitPoint(_ point: CGPoint, in rect: CGRect) -> CGPoint {
        PreviewAnnotation.unitPoint(CGPoint(x: (point.x - rect.minX) / rect.width,
                                            y: (point.y - rect.minY) / rect.height))
    }

    static func handle(center: CGPoint, radius: CGFloat) -> CGPoint {
        let diagonal = (radius + 3) / sqrt(2)
        return CGPoint(x: center.x + diagonal, y: center.y + diagonal)
    }

    static func draw(_ mark: PreviewAnnotation, in rect: CGRect, to context: CGContext,
                     selected: Bool = false) {
        let shortSide = min(rect.width, rect.height)
        let lineWidth = max(1.3, shortSide * 0.005)
        let color = mark.color.swatch.cgColor
        context.saveGState()
        defer { context.restoreGState() }
        context.setLineCap(.round)
        context.setLineJoin(.round)

        func stroke(_ path: CGPath) {
            // A slim dark keyline keeps bright swatches visible over white content.
            context.addPath(path)
            context.setStrokeColor(CGColor(gray: 0.05, alpha: 0.72))
            context.setLineWidth(lineWidth + max(1, lineWidth * 0.36))
            context.strokePath()
            context.addPath(path)
            context.setStrokeColor(color)
            context.setLineWidth(lineWidth)
            context.strokePath()
        }

        switch mark.shape {
        case let .oval(start, end), let .rectangle(start, end):
            let a = point(start, in: rect), b = point(end, in: rect)
            let frame = CGRect(x: min(a.x, b.x), y: min(a.y, b.y),
                               width: abs(a.x - b.x), height: abs(a.y - b.y))
            if case .oval = mark.shape { stroke(CGPath(ellipseIn: frame, transform: nil)) }
            else { stroke(CGPath(rect: frame, transform: nil)) }
        case let .arrow(start, end):
            let a = point(start, in: rect), b = point(end, in: rect)
            let angle = atan2(b.y - a.y, b.x - a.x)
            let head = min(max(7, shortSide * 0.032), hypot(b.y - a.y, b.x - a.x) * 0.45)
            let path = CGMutablePath()
            path.move(to: a)
            path.addLine(to: b)
            path.addLine(to: CGPoint(x: b.x - head * cos(angle - .pi / 6),
                                     y: b.y - head * sin(angle - .pi / 6)))
            path.move(to: b)
            path.addLine(to: CGPoint(x: b.x - head * cos(angle + .pi / 6),
                                     y: b.y - head * sin(angle + .pi / 6)))
            stroke(path)
        case .pen(let points):
            guard let first = points.first else { return }
            let path = CGMutablePath()
            let start = point(first, in: rect)
            path.move(to: start)
            if points.count == 1 { path.addLine(to: CGPoint(x: start.x + 0.01, y: start.y)) }
            else { for position in points.dropFirst() { path.addLine(to: point(position, in: rect)) } }
            stroke(path)
        case let .number(value, center, radius):
            drawNumber(value, center: point(center, in: rect), radius: radius * shortSide,
                       color: color, selected: selected, to: context)
        case let .text(value, origin):
            drawText(value, origin: point(origin, in: rect), size: max(11, shortSide * 0.035),
                     inside: rect, color: color, to: context)
        }
    }

    private static func drawNumber(_ number: Int, center: CGPoint, radius: CGFloat, color: CGColor,
                                   selected: Bool, to context: CGContext) {
        let circle = CGRect(x: center.x - radius, y: center.y - radius, width: 2 * radius, height: 2 * radius)
        context.setFillColor(color)
        context.fillEllipse(in: circle)
        context.setStrokeColor(CGColor(gray: 0.08, alpha: 0.75))
        context.setLineWidth(max(1.75, radius * 0.13))
        context.strokeEllipse(in: circle)
        context.setStrokeColor(CGColor(gray: 1, alpha: 1))
        context.setLineWidth(max(1, radius * 0.075))
        context.strokeEllipse(in: circle)

        let value = String(number)
        let size = radius * min(1.26, 2.38 / CGFloat(value.count))
        let line = textLine(value, font: .monospacedDigitSystemFont(ofSize: size, weight: .heavy),
                            color: CGColor(gray: 1, alpha: 1))
        let ink = CTLineGetBoundsWithOptions(line, [.useGlyphPathBounds])
        let baseline = CGPoint(x: center.x - ink.midX, y: center.y + ink.midY)
        paint(line, at: baseline, to: context, outline: max(0.6, radius * 0.065))

        guard selected else { return }
        let halo = circle.insetBy(dx: -3, dy: -3)
        context.setStrokeColor(CGColor(gray: 1, alpha: 1))
        context.setLineWidth(2.5)
        context.strokeEllipse(in: halo)
        context.setStrokeColor(CGColor(gray: 0.12, alpha: 1))
        context.setLineWidth(1.25)
        context.setLineDash(phase: 0, lengths: [3, 3])
        context.strokeEllipse(in: halo)
        context.setLineDash(phase: 0, lengths: [])
        let grip = handle(center: center, radius: radius)
        let knob = CGRect(x: grip.x - 3.5, y: grip.y - 3.5, width: 7, height: 7)
        context.setFillColor(CGColor(gray: 1, alpha: 1))
        context.fillEllipse(in: knob)
        context.strokeEllipse(in: knob)
    }

    private static func drawText(_ value: String, origin: CGPoint, size: CGFloat, inside rect: CGRect,
                                 color: CGColor, to context: CGContext) {
        let font = NSFont.systemFont(ofSize: size, weight: .bold)
        let margin = size * 0.28
        let available = rect.width - 2 * margin
        guard available > size else { return }
        let line = textLine(value, font: font, color: color)
        let token = textLine("…", font: font, color: color)
        let displayed = CTLineCreateTruncatedLine(line, available, .end, token) ?? line
        var ascent: CGFloat = 0
        var descent: CGFloat = 0
        let width = CTLineGetTypographicBounds(displayed, &ascent, &descent, nil) + 2 * margin
        let height = ascent + descent + margin
        let x = max(rect.minX, min(origin.x, rect.maxX - width))
        let y = max(rect.minY, min(origin.y, rect.maxY - height))
        let background = CGRect(x: x, y: y, width: width, height: height)
        context.setFillColor(CGColor(gray: 0.06, alpha: 0.94))
        context.addPath(CGPath(roundedRect: background, cornerWidth: margin, cornerHeight: margin, transform: nil))
        context.fillPath()
        paint(displayed, at: CGPoint(x: x + margin, y: y + ascent + margin / 2), to: context)
    }

    private static func textLine(_ text: String, font: NSFont, color: CGColor) -> CTLine {
        CTLineCreateWithAttributedString(NSAttributedString(string: text, attributes: [
            NSAttributedString.Key(kCTFontAttributeName as String): font,
            NSAttributedString.Key(kCTForegroundColorAttributeName as String): color,
        ]))
    }

    private static func paint(_ line: CTLine, at point: CGPoint, to context: CGContext, outline: CGFloat = 0) {
        context.saveGState()
        context.translateBy(x: point.x, y: point.y)
        context.scaleBy(x: 1, y: -1)
        context.textMatrix = .identity
        context.textPosition = .zero
        if outline > 0 {
            context.setStrokeColor(CGColor(gray: 0.05, alpha: 0.85))
            context.setLineWidth(outline)
            context.setTextDrawingMode(.fillStroke)
        }
        CTLineDraw(line, context)
        context.restoreGState()
    }
}
