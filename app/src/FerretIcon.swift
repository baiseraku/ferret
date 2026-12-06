import AppKit

enum FerretIcon {
    static func statusBarImage() -> NSImage {
        let size = NSSize(width: 20, height: 18)
        let image = NSImage(size: size, flipped: true) { rect in
            let subjectScale: CGFloat = 1.14
            let transform = NSAffineTransform()
            transform.translateX(by: rect.midX, yBy: rect.midY)
            transform.scaleX(by: rect.width / size.width * subjectScale, yBy: rect.height / size.height * subjectScale)
            transform.translateX(by: -9, yBy: -9.2)
            NSGraphicsContext.saveGraphicsState()
            transform.concat()
            NSColor.black.setFill()
            silhouette().fill()
            NSGraphicsContext.restoreGraphicsState()
            return true
        }
        image.isTemplate = true
        image.accessibilityDescription = "Ferret"
        return image
    }

    static func statusBarAnimatedFrames() -> [NSImage] { animatedFrames }
    static func statusBarPreviewStaticImage() -> NSImage { previewStaticImage }

    private static let animatedFrames = (0..<8).map { frame in
        previewImage(pose: Pose(phase: CGFloat(frame) * .pi / 4))
    }
    private static let previewStaticImage = previewImage(pose: Pose(phase: .pi * 1.5), badge: true)

    private static func previewImage(pose: Pose, badge: Bool = false) -> NSImage {
        let size = NSSize(width: 20, height: 18)
        let path = silhouette(pose: pose)
        let transform = AffineTransform(translationByX: size.width / 2 - 9.1 * 1.054,
                                        byY: size.height / 2 - 9.2 * 1.054)
        path.transform(using: AffineTransform(scale: 1.054))
        path.transform(using: transform)
        if badge {
            path.appendOval(in: NSRect(x: 16.4, y: 13.9, width: 2.5, height: 2.5))
        }

        let image = NSImage(size: size)
        image.isTemplate = true
        image.accessibilityDescription = "Ferret"
        // Rasterize the vector paths once at each backing scale. Timer ticks only assign images.
        for scale in 1...3 {
            let context = CGContext(data: nil, width: Int(size.width) * scale, height: Int(size.height) * scale,
                                    bitsPerComponent: 8, bytesPerRow: 0, space: CGColorSpaceCreateDeviceRGB(),
                                    bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
            context.translateBy(x: 0, y: CGFloat(context.height))
            context.scaleBy(x: CGFloat(scale), y: -CGFloat(scale))
            NSGraphicsContext.saveGraphicsState()
            NSGraphicsContext.current = NSGraphicsContext(cgContext: context, flipped: true)
            NSColor.black.setFill()
            path.fill()
            NSGraphicsContext.restoreGraphicsState()
            let rep = NSBitmapImageRep(cgImage: context.makeImage()!)
            rep.size = size
            image.addRepresentation(rep)
        }
        return image
    }

    private struct Pose {
        let phase: CGFloat

        func point(x: CGFloat, y: CGFloat) -> NSPoint {
            let tail = blend((6 - x) / 5)
            let head = blend((x - 9) / 4) * blend((11 - y) / 2)
            let back = (1 - tail) * (1 - head) * blend((12 - y) / 4)
            let ear = head * blend((6 - y) / 2)
            let paw = blend((x - 11) / 2) * blend((y - 9.5) / 2)
            let tap = max(0, sin(phase - .pi / 4))

            return NSPoint(
                x: x + tail * 0.16 * (1 - cos(phase)) + head * 0.15 * cos(phase) + paw * 0.24 * tap,
                y: y + tail * 1.35 * sin(phase) + head * 0.47 * sin(phase + .pi / 4)
                    + back * 0.42 * sin(phase - .pi / 4) + ear * 0.24 * sin(phase + .pi / 2)
                    - paw * 0.78 * tap
            )
        }

        private func blend(_ value: CGFloat) -> CGFloat {
            let t = min(max(value, 0), 1)
            return t * t * (3 - 2 * t)
        }
    }

    private static func silhouette(pose: Pose? = nil) -> NSBezierPath {
        func point(_ x: CGFloat, _ y: CGFloat) -> NSPoint {
            pose?.point(x: x, y: y) ?? NSPoint(x: x, y: y)
        }

        func curve(
            _ path: NSBezierPath,
            _ x1: CGFloat, _ y1: CGFloat,
            _ x2: CGFloat, _ y2: CGFloat,
            _ x: CGFloat, _ y: CGFloat
        ) {
            path.curve(to: point(x, y), controlPoint1: point(x1, y1), controlPoint2: point(x2, y2))
        }

        let path = NSBezierPath()
        path.windingRule = .evenOdd

        // Round ear and short muzzle, kept broad enough for the 1× menu bar.
        path.move(to: point(10.9, 6.8))
        curve(path, 11.3, 6.3, 11.7, 6.0, 12.1, 5.8)
        curve(path, 11.7, 5.0, 12.0, 4.0, 12.9, 3.9)
        curve(path, 13.7, 3.7, 14.2, 4.4, 14.1, 5.2)
        curve(path, 15.0, 5.2, 15.6, 5.7, 16.0, 6.2)
        curve(path, 16.3, 6.5, 16.6, 6.6, 17.1, 6.8)
        curve(path, 17.6, 7.0, 17.3, 7.6, 16.9, 7.8)

        curve(path, 15.9, 8.2, 15.5, 8.0, 15.0, 8.8)
        curve(path, 14.5, 9.5, 14.0, 10.2, 13.7, 10.5)
        curve(path, 13.8, 11.4, 14.2, 11.9, 14.8, 12.1)
        curve(path, 15.3, 12.3, 15.2, 12.8, 14.7, 12.8)
        curve(path, 13.6, 12.8, 12.9, 12.4, 12.4, 11.6)
        curve(path, 11.0, 12.3, 9.0, 12.7, 7.6, 12.4)
        curve(path, 7.4, 13.1, 7.7, 13.6, 8.2, 13.8)
        curve(path, 8.6, 14.0, 8.4, 14.5, 7.9, 14.5)
        curve(path, 6.7, 14.5, 6.1, 13.7, 6.1, 12.1)

        // A low body and raised, tapered tail carry the silhouette at a glance.
        curve(path, 4.0, 11.8, 2.5, 11.0, 1.6, 9.6)
        curve(path, 0.9, 8.5, 0.6, 7.2, 0.9, 6.2)
        curve(path, 1.0, 5.8, 1.4, 5.8, 1.5, 6.3)
        curve(path, 1.8, 7.8, 2.5, 8.7, 3.6, 9.2)
        curve(path, 4.4, 9.6, 5.3, 9.6, 5.9, 9.4)
        curve(path, 6.8, 8.1, 8.0, 7.8, 9.4, 7.7)
        curve(path, 10.0, 7.6, 10.5, 7.3, 10.9, 6.8)
        path.close()

        // A single transparent face mark renders cleanly at each backing scale.
        path.move(to: point(13.0, 6.8))
        curve(path, 13.6, 6.1, 14.7, 6.2, 15.3, 6.7)
        curve(path, 15.6, 7.0, 16.0, 7.1, 16.3, 7.2)
        curve(path, 15.5, 7.3, 14.8, 7.4, 14.4, 7.9)
        curve(path, 14.0, 8.4, 13.4, 8.5, 13.0, 8.2)
        curve(path, 13.4, 7.7, 13.4, 7.2, 13.0, 6.8)
        path.close()
        return path
    }
}
