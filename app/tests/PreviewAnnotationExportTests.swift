import AppKit
import PDFKit

extension PreviewAnnotationTests {
    func exportImagesAndPDF() throws {
        let mark = PreviewAnnotation(color: .red, shape: .number(1, center: CGPoint(x: 0.4, y: 0.2), radius: 0.1))
        let image = try coloredBitmap(width: 320, height: 200, alpha: false)
        let picture = try PreviewAnnotationExporter.export(.image(image), pages: [0: [mark]])[0]
        try expect(picture.data.starts(with: signature) && picture.width == 320 && picture.height == 200,
                   "Image PNG preserves smaller pixel dimensions")
        try expect(picture.data[25] == 2, "Opaque PNG uses RGB without Alpha")
        let red = try pixel(in: picture, x: 118, y: 40)
        try expect(red.redComponent > 0.8 && red.greenComponent < 0.4,
                   "Number circle renders red at its normalized position")
        let alpha = try coloredBitmap(width: 200, height: 180, alpha: true)
        let transparent = try PreviewAnnotationExporter.export(.image(alpha), pages: [0: [mark]])[0]
        try expect(transparent.data[25] == 6, "Transparent PNG preserves Alpha")
        let allOpaque = try coloredBitmap(width: 200, height: 180, alpha: true, fillAll: true)
        let optimized = try PreviewAnnotationExporter.export(.image(allOpaque), pages: [0: [mark]])[0]
        try expect(optimized.data[25] == 2, "PNG removes a fully opaque source Alpha channel")
        let noise = try noisyBitmap()
        let compressed = try PreviewAnnotationExporter.export(.image(noise), pages: [0: [mark]])[0]
        try expect(compressed.width < 1600 && compressed.height <= 1600
                   && compressed.data.count <= 1_572_864 && compressed.data.starts(with: signature),
                   "Noisy source is resampled and recomposited under the PNG cap")
        let compressedRed = try pixel(in: compressed, x: Int(CGFloat(compressed.width) * 0.36),
                                      y: Int(CGFloat(compressed.height) * 0.2))
        try expect(compressedRed.redComponent > 0.8 && compressedRed.greenComponent < 0.4,
                   "Vector mark stays red after retrying at a smaller size")

        let url = folder.appendingPathComponent("report.pdf")
        try makePDF(at: url)
        guard let document = PDFDocument(url: url) else { throw Failure("Missing PDF fixture") }
        document.page(at: 2)?.rotation = 90
        let pngs = try PreviewAnnotationExporter.export(.pdf(document), pages: [2: [mark], 0: [mark]])
        try expect(pngs.map(\.page) == [1, 3] && pngs.allSatisfy { $0.data.starts(with: signature) },
                   "Only annotated PDF pages export, in page order")
        try expect(pngs[0].height == 1600 && pngs[1].width == 1600 && pngs[1].height < 1600,
                   "PDF output follows page rotation and the 1600-pixel target")
        let unrotated = try pixel(in: pngs[0], x: 140, y: 170)
        let rotated = try pixel(in: pngs[1], x: 1430, y: 140)
        try expect(unrotated.blueComponent > 0.8 && unrotated.redComponent < 0.2
                   && rotated.blueComponent > 0.8 && rotated.redComponent < 0.2,
                   "PDF vector background keeps its position on regular and rotated pages")
        let store = PreviewAnnotationStore(root: folder.appendingPathComponent("pdf-exports"))
        try store.save(pngs, for: PreviewFixture.item(url))
        try expect(store.exports.map { $0.url.lastPathComponent } == ["report-p1-ann1.png", "report-p3-ann1.png"],
                   "PDF file names retain page and batch")
        try checkPDFOverlay(url)
    }

    private func checkPDFOverlay(_ url: URL) throws {
        guard let renderer = PreviewDocumentView(url: url, page: 1),
              let third = renderer.document.page(at: 2) else { throw Failure("PDF annotation renderer") }
        // Keep PDFKit's WindowServer-backed tiles out of the geometry test.
        renderer.pdf.isHidden = true
        third.rotation = 90
        third.setBounds(CGRect(x: 25, y: 30, width: 185, height: 260), for: .cropBox)
        renderer.frame = CGRect(x: 0, y: 0, width: 500, height: 380)
        let overlay = PreviewAnnotationOverlay(draft: PreviewAnnotationDraft())
        pinView(overlay, in: renderer, horizontal: 0, vertical: 0)
        renderer.layoutSubtreeIfNeeded()
        overlay.contentRectForPage = { [weak overlay] index in
            guard let overlay else { return .zero }
            return renderer.annotationRect(for: index, in: overlay, box: .mediaBox)
        }
        overlay.clipForPage = { [weak overlay] index in
            guard let overlay else { return .zero }
            return renderer.annotationRect(for: index, in: overlay, box: renderer.pdf.displayBox)
        }
        overlay.pageAt = { [weak overlay] point in
            guard let overlay else { return nil }
            return renderer.annotationPage(at: point, in: overlay)
        }
        defer {
            overlay.contentRectForPage = { _ in .zero }
            overlay.clipForPage = nil
            overlay.pageAt = { _ in nil }
        }
        overlay.draft.tool = .number
        for index in [0, 2] {
            guard let page = renderer.document.page(at: index) else { throw Failure("PDF overlay page") }
            renderer.pdf.go(to: page)
            let media = overlay.contentRectForPage(index)
            let visible = (overlay.clipForPage?(index) ?? media).intersection(overlay.bounds)
            try expect(!visible.isEmpty && !media.isEmpty, "PDF overlay finds the visible page after changing pages")
            let point = CGPoint(x: visible.midX, y: visible.midY)
            let unit = PreviewAnnotationDrawing.unitPoint(point, in: media)
            try expect(overlay.pageAt(point) == index, "PDFKit maps the pointer onto the correct page")
            try gesture(on: overlay, from: point)
            let marks = overlay.draft.pages[index] ?? []
            guard marks.count == 1, case let .number(value, center, _) = marks[0].shape else {
                throw Failure("Number was not bound to the PDF page")
            }
            try expect(value == (index == 0 ? 1 : 2) && hypot(center.x - unit.x, center.y - unit.y) < 0.01,
                       "Rotated, cropped PDF keeps the mark in normalized media-box coordinates")
        }
        let images = try PreviewAnnotationExporter.export(.pdf(renderer.document), pages: overlay.draft.pages)
        try expect(images.map(\.page) == [1, 3], "Completing the PDF draft exports only its annotated pages")
    }

    private func coloredBitmap(width: Int, height: Int, alpha: Bool, fillAll: Bool = false) throws -> CGImage {
        guard let context = CGContext(data: nil, width: width, height: height, bitsPerComponent: 8, bytesPerRow: 0,
                                      space: CGColorSpace(name: CGColorSpace.sRGB)!,
                                      bitmapInfo: alpha ? CGImageAlphaInfo.premultipliedLast.rawValue
                                        : CGImageAlphaInfo.noneSkipLast.rawValue) else { throw Failure("Image context") }
        context.setFillColor(CGColor(gray: 0.9, alpha: 1))
        context.fill(CGRect(x: 0, y: 0, width: fillAll ? width : width / 2, height: height))
        guard let image = context.makeImage() else { throw Failure("Image fixture") }
        return image
    }

    private func noisyBitmap() throws -> CGImage {
        let side = 1800
        var state: UInt64 = 207
        var pixels = Data(count: side * side * 4)
        pixels.withUnsafeMutableBytes { bytes in
            let words = bytes.bindMemory(to: UInt32.self)
            for index in words.indices {
                state = state &* 6364136223846793005 &+ 1
                words[index] = UInt32(truncatingIfNeeded: state >> 32)
            }
        }
        guard let provider = CGDataProvider(data: pixels as CFData),
              let image = CGImage(width: side, height: side, bitsPerComponent: 8, bitsPerPixel: 32,
                                  bytesPerRow: side * 4, space: CGColorSpace(name: CGColorSpace.sRGB)!,
                                  bitmapInfo: CGBitmapInfo(rawValue: CGImageAlphaInfo.noneSkipLast.rawValue),
                                  provider: provider, decode: nil, shouldInterpolate: true, intent: .defaultIntent)
        else { throw Failure("Noise fixture") }
        return image
    }

    private func makePDF(at url: URL) throws {
        var media = CGRect(x: 0, y: 0, width: 240, height: 320)
        guard let context = CGContext(url as CFURL, mediaBox: &media, nil) else { throw Failure("PDF fixture") }
        for _ in 0..<3 {
            context.beginPDFPage(nil)
            context.setFillColor(CGColor(srgbRed: 0, green: 0.2, blue: 1, alpha: 1))
            context.fill(CGRect(x: 12, y: 264, width: 38, height: 38))
            context.endPDFPage()
        }
        context.closePDF()
    }

    private func pixel(in png: PreviewAnnotationExporter.PNG, x: Int, y: Int) throws -> NSColor {
        guard let color = NSBitmapImageRep(data: png.data)?.colorAt(x: x, y: y)?.usingColorSpace(.sRGB) else {
            throw Failure("Could not decode PNG pixel")
        }
        return color
    }
}
