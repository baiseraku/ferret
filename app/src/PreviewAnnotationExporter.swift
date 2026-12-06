import AppKit
import ImageIO
import PDFKit
import UniformTypeIdentifiers

enum PreviewAnnotationSource {
    case image(CGImage)
    case pdf(PDFDocument)

    var isPDF: Bool {
        if case .pdf = self { return true }
        return false
    }
}

enum PreviewAnnotationExporter {
    static let maxEdge = 1600
    static let maxBytes = 1_572_864

    struct PNG {
        let data: Data
        let page: Int?
        let width: Int
        let height: Int
    }

    static func export(_ source: PreviewAnnotationSource, pages: PreviewAnnotationDraft.Pages) throws -> [PNG] {
        try pages.keys.sorted().map { index in
            let marks = pages[index, default: []]
            switch source {
            case .image(let image):
                return try encode(size: CGSize(width: image.width, height: image.height),
                                  opaque: !hasAlpha(image), page: nil, marks: marks) { context, rect in
                    context.draw(image, in: rect)
                }
            case .pdf(let document):
                guard let page = document.page(at: index) else { throw ExportError.render }
                let media = page.bounds(for: .mediaBox)
                let rotate = page.rotation % 180 != 0
                let size = rotate ? CGSize(width: media.height, height: media.width) : media.size
                return try encode(size: size, opaque: true, page: index + 1, marks: marks,
                                  expand: true) { context, rect in
                    context.setFillColor(CGColor(gray: 1, alpha: 1))
                    context.fill(rect)
                    context.scaleBy(x: rect.width / size.width, y: rect.height / size.height)
                    page.draw(with: .mediaBox, to: context)
                }
            }
        }
    }

    private static func hasAlpha(_ image: CGImage) -> Bool {
        switch image.alphaInfo {
        case .none, .noneSkipFirst, .noneSkipLast: false
        default: true
        }
    }

    private static func encode(size: CGSize, opaque: Bool, page: Int?, marks: [PreviewAnnotation],
                               expand: Bool = false, paint: (CGContext, CGRect) -> Void) throws -> PNG {
        let edge = max(size.width, size.height)
        guard edge.isFinite, size.width > 0, size.height > 0 else { throw ExportError.render }
        var previous = CGSize.zero
        for limit in [maxEdge, 1280, 1024, 800, 640, 480] {
            let target = expand ? CGFloat(limit) : min(edge, CGFloat(limit))
            let width = max(1, Int((size.width / edge * target).rounded()))
            let height = max(1, Int((size.height / edge * target).rounded()))
            let dimensions = CGSize(width: width, height: height)
            guard dimensions != previous else { continue }
            previous = dimensions
            let rgb = CGImageAlphaInfo.noneSkipLast.rawValue | CGBitmapInfo.byteOrder32Big.rawValue
            let rgba = CGImageAlphaInfo.premultipliedLast.rawValue | CGBitmapInfo.byteOrder32Big.rawValue
            guard let space = CGColorSpace(name: CGColorSpace.sRGB),
                  let context = CGContext(data: nil, width: width, height: height, bitsPerComponent: 8,
                                          bytesPerRow: 0, space: space, bitmapInfo: opaque ? rgb : rgba) else {
                throw ExportError.render
            }
            let rect = CGRect(origin: .zero, size: dimensions)
            context.interpolationQuality = .high
            context.saveGState()
            paint(context, rect)
            context.restoreGState()
            context.translateBy(x: 0, y: dimensions.height)
            context.scaleBy(x: 1, y: -1)
            for mark in marks { PreviewAnnotationDrawing.draw(mark, in: rect, to: context) }

            let data = NSMutableData()
            guard var image = context.makeImage(),
                  let writer = CGImageDestinationCreateWithData(data, UTType.png.identifier as CFString, 1, nil)
            else { throw ExportError.render }
            if !opaque, isFullyOpaque(context), let provider = image.dataProvider,
               let rgbImage = CGImage(width: width, height: height, bitsPerComponent: 8, bitsPerPixel: 32,
                                      bytesPerRow: image.bytesPerRow, space: space,
                                      bitmapInfo: CGBitmapInfo(rawValue: rgb), provider: provider, decode: nil,
                                      shouldInterpolate: true, intent: .defaultIntent) {
                image = rgbImage
            }
            CGImageDestinationAddImage(writer, image, nil)
            guard CGImageDestinationFinalize(writer) else { throw ExportError.render }
            if data.length <= maxBytes {
                return PNG(data: data as Data, page: page, width: width, height: height)
            }
        }
        throw ExportError.size
    }

    private static func isFullyOpaque(_ context: CGContext) -> Bool {
        guard let bytes = context.data?.assumingMemoryBound(to: UInt8.self) else { return false }
        for row in 0..<context.height {
            let start = row * context.bytesPerRow + 3
            for column in 0..<context.width where bytes[start + 4 * column] != 255 { return false }
        }
        return true
    }

    enum ExportError: LocalizedError {
        case render, size

        var errorDescription: String? {
            switch self {
            case .render: "无法生成标注图片"
            case .size: "标注图片无法压缩至 1.5 MB"
            }
        }
    }
}
