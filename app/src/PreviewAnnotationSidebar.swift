import AppKit
import ImageIO

enum PreviewAnnotationTransfer {
    static func draggingItem(for url: URL) -> NSDraggingItem {
        NSDraggingItem(pasteboardWriter: url as NSURL)
    }

    static func imageItem(for url: URL) -> NSPasteboardItem? {
        guard let data = try? Data(contentsOf: url) else { return nil }
        let item = NSPasteboardItem()
        item.setData(data, forType: .png)
        item.setString(url.absoluteString, forType: .fileURL)
        return item
    }

    static func pathItem(for url: URL) -> NSPasteboardItem {
        let item = NSPasteboardItem()
        item.setString(url.path, forType: .string)
        return item
    }

    static func copy(_ item: NSPasteboardItem?, to pasteboard: NSPasteboard) -> Bool {
        guard let item else { return false }
        pasteboard.clearContents()
        return pasteboard.writeObjects([item])
    }
}

final class PreviewAnnotationSidebar: GlassPlate {
    enum Action { case review, copyImage, copyPath, reveal, delete }
    var onAction: ((Action, PreviewAnnotationExport) -> Void)?
    var onClear: (() -> Void)?
    private let title = makeLabel("", size: 12, weight: .semibold)
    private let scroll = NSScrollView()
    private let stack = NSStackView()

    init() {
        super.init(radius: GlassRadius.card)
        setAccessibilityLabel("临时标注")
        isHidden = true
        wantsLayer = true
        layer?.masksToBounds = true

        let clear = makeTintButton("清空", target: self, action: #selector(clearClicked), fill: .clear,
                                   label: Theme.mutedText, height: 23, inset: 7)
        let header = workspaceHorizontal([title, NSView(), clear], spacing: 4)
        let document = AnnotationScrollDocument()
        scroll.drawsBackground = false
        scroll.hasVerticalScroller = true
        scroll.autohidesScrollers = true
        scroll.scrollerStyle = .overlay
        scroll.documentView = document
        scroll.translatesAutoresizingMaskIntoConstraints = false
        document.translatesAutoresizingMaskIntoConstraints = false
        stack.translatesAutoresizingMaskIntoConstraints = false
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.spacing = 6
        document.addSubview(stack)

        let column = NSStackView(views: [header, scroll])
        column.orientation = .vertical
        column.alignment = .leading
        column.spacing = 6
        pinView(column, in: self, horizontal: 8, vertical: 8)
        NSLayoutConstraint.activate([
            widthAnchor.constraint(equalToConstant: 192),
            header.widthAnchor.constraint(equalTo: column.widthAnchor),
            scroll.widthAnchor.constraint(equalTo: column.widthAnchor),
            document.topAnchor.constraint(equalTo: scroll.contentView.topAnchor),
            document.leadingAnchor.constraint(equalTo: scroll.contentView.leadingAnchor),
            document.widthAnchor.constraint(equalTo: scroll.contentView.widthAnchor),
            stack.topAnchor.constraint(equalTo: document.topAnchor),
            stack.bottomAnchor.constraint(equalTo: document.bottomAnchor),
            stack.leadingAnchor.constraint(equalTo: document.leadingAnchor),
            stack.trailingAnchor.constraint(equalTo: document.trailingAnchor, constant: -2),
        ])
    }

    required init?(coder: NSCoder) { fatalError() }

    override var mouseDownCanMoveWindow: Bool { false }

    func render(_ exports: [PreviewAnnotationExport], selection: URL?) {
        isHidden = exports.isEmpty
        title.stringValue = "标注 (\(exports.count))"
        let existing = stack.arrangedSubviews.compactMap { $0 as? AnnotationCard }
        if existing.map(\.export.url) != exports.map(\.url) {
            for card in existing {
                stack.removeArrangedSubview(card)
                card.removeFromSuperview()
            }
            for export in exports {
                let card = AnnotationCard(export: export) { [weak self] action in self?.onAction?(action, export) }
                stack.addArrangedSubview(card)
                card.widthAnchor.constraint(equalTo: stack.widthAnchor).isActive = true
            }
        }
        for case let card as AnnotationCard in stack.arrangedSubviews {
            card.selected = card.export.url == selection
        }
    }

    @objc private func clearClicked() { onClear?() }
}

private final class AnnotationScrollDocument: NSView {
    override var isFlipped: Bool { true }
}

private final class AnnotationCard: GlassPlate, NSDraggingSource {
    typealias Action = PreviewAnnotationSidebar.Action
    let export: PreviewAnnotationExport
    let onAction: (Action) -> Void
    private let thumbnail: NSImage?
    private let preview = NSImageView()

    var selected = false {
        didSet {
            fillColor = selected ? Theme.accentSoft : Theme.cardBG
            strokeColor = selected ? Theme.rowSelectedBorder : Theme.glassRim
            setAccessibilityValue(selected ? 1 : 0)
        }
    }

    init(export: PreviewAnnotationExport, onAction: @escaping (Action) -> Void) {
        self.export = export
        self.onAction = onAction
        thumbnail = Self.readThumbnail(export.url)
        super.init(radius: GlassRadius.badge)
        setAccessibilityRole(.button)
        setAccessibilityLabel(export.title)
        toolTip = export.url.path

        let frame = GlassPlate(radius: 6, fill: Theme.windowWash, stroke: Theme.glassRim)
        frame.wantsLayer = true
        frame.layer?.masksToBounds = true
        preview.image = thumbnail
        preview.imageScaling = .scaleProportionallyUpOrDown
        pinView(preview, in: frame, horizontal: 1, vertical: 1)
        frame.heightAnchor.constraint(equalToConstant: 88).isActive = true

        let title = makeLabel(export.title, size: 12, weight: .semibold, truncating: .byTruncatingTail)
        let bytes = ByteCountFormatter.string(fromByteCount: Int64(export.bytes), countStyle: .file)
        let detail = makeLabel("\(export.width)×\(export.height) · \(bytes)", size: 10,
                               color: Theme.mutedText, monospaced: true, truncating: .byTruncatingTail)
        let copy = makeIconButton("doc.on.doc", tooltip: "复制图片", target: self, action: #selector(copyImage),
                                  tint: Theme.mutedText, size: 20)
        let remove = makeIconButton("xmark", tooltip: "删除", target: self, action: #selector(deleteImage),
                                    tint: Theme.mutedText, size: 20)
        let header = workspaceHorizontal([title, NSView(), copy, remove], spacing: 1)
        let column = NSStackView(views: [frame, header, detail])
        column.orientation = .vertical
        column.alignment = .leading
        column.spacing = 3
        pinView(column, in: self, horizontal: 6, vertical: 6)
        frame.widthAnchor.constraint(equalTo: column.widthAnchor).isActive = true
        header.widthAnchor.constraint(equalTo: column.widthAnchor).isActive = true

        let menu = NSMenu()
        for (label, selector) in [
            ("复制图片", #selector(copyImage)), ("复制文件路径", #selector(copyPath)),
            ("在 Finder 中显示", #selector(reveal)),
        ] {
            let item = menu.addItem(withTitle: label, action: selector, keyEquivalent: "")
            item.target = self
        }
        menu.addItem(.separator())
        menu.addItem(withTitle: "删除", action: #selector(deleteImage), keyEquivalent: "").target = self
        self.menu = menu
    }

    required init?(coder: NSCoder) { fatalError() }

    private static func readThumbnail(_ url: URL) -> NSImage? {
        guard let source = CGImageSourceCreateWithURL(url as CFURL, nil),
              let image = CGImageSourceCreateThumbnailAtIndex(source, 0, [
                kCGImageSourceCreateThumbnailFromImageAlways: true,
                kCGImageSourceThumbnailMaxPixelSize: 352,
              ] as CFDictionary) else { return nil }
        return NSImage(cgImage: image, size: NSSize(width: image.width, height: image.height))
    }

    override var mouseDownCanMoveWindow: Bool { false }

    override func hitTest(_ point: NSPoint) -> NSView? {
        guard let view = super.hitTest(point) else { return nil }
        return view is NSButton ? view : self
    }

    override func mouseDown(with event: NSEvent) { window?.makeKey() }

    override func mouseUp(with event: NSEvent) {
        if bounds.contains(convert(event.locationInWindow, from: nil)) { onAction(.review) }
    }

    override func accessibilityPerformPress() -> Bool { onAction(.review); return true }

    override func mouseDragged(with event: NSEvent) {
        guard FileManager.default.fileExists(atPath: export.url.path) else { return }
        let item = PreviewAnnotationTransfer.draggingItem(for: export.url)
        let center = convert(event.locationInWindow, from: nil)
        let scale = thumbnail.map { min(110 / $0.size.width, 72 / $0.size.height) } ?? 1
        let size = thumbnail.map { NSSize(width: $0.size.width * scale, height: $0.size.height * scale) }
            ?? NSSize(width: 72, height: 56)
        let rect = NSRect(x: center.x - size.width / 2, y: center.y - size.height / 2,
                          width: size.width, height: size.height)
        item.setDraggingFrame(rect, contents: thumbnail ?? NSWorkspace.shared.icon(forFile: export.url.path))
        beginDraggingSession(with: [item], event: event, source: self)
    }

    func draggingSession(_ session: NSDraggingSession, sourceOperationMaskFor context: NSDraggingContext)
    -> NSDragOperation { .copy }

    @objc private func copyImage() { onAction(.copyImage) }
    @objc private func copyPath() { onAction(.copyPath) }
    @objc private func reveal() { onAction(.reveal) }
    @objc private func deleteImage() { onAction(.delete) }
}
