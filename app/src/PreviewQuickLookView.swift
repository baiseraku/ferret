import AppKit
import Quartz
import QuickLookThumbnailing
import UniformTypeIdentifiers

final class PreviewQuickLookView: NSView, PreviewRenderer {
    private let quickLook: QLPreviewView
    private let url: URL
    let supportsAnnotation: Bool
    var view: NSView { self }
    var detail: String? { nil }
    var detailChanged: (() -> Void)?

    init?(item: PreviewItem) {
        guard let preview = QLPreviewView(frame: .zero, style: .normal) else { return nil }
        quickLook = preview
        url = item.url
        let type = try? item.url.resourceValues(forKeys: [.contentTypeKey]).contentType
        supportsAnnotation = type?.isDeclared == true
        super.init(frame: .zero)
        preview.shouldCloseWithWindow = false
        if supportsAnnotation {
            preview.previewItem = item.url as NSURL
            pinView(preview, in: self, horizontal: 0, vertical: 0)
        } else {
            pinView(PreviewFileCard(item: item), in: self, horizontal: 0, vertical: 0)
        }
    }

    required init?(coder: NSCoder) { fatalError() }

    override var mouseDownCanMoveWindow: Bool { false }

    func annotationSnapshot(_ completion: @escaping (CGImage?) -> Void) {
        let edge = PreviewAnnotationExporter.maxEdge
        let request = QLThumbnailGenerator.Request(fileAt: url, size: CGSize(width: edge, height: edge),
                                                  scale: 1, representationTypes: .thumbnail)
        QLThumbnailGenerator.shared.generateBestRepresentation(for: request) { thumbnail, _ in
            DispatchQueue.main.async { completion(thumbnail?.cgImage) }
        }
    }

    deinit { quickLook.close() }
}

final class PreviewFileCard: NSView, PreviewRenderer {
    var view: NSView { self }
    var detail: String? { nil }
    var detailChanged: (() -> Void)?
    private let item: PreviewItem?

    init(item: PreviewItem?) {
        self.item = item
        super.init(frame: .zero)
        let name = makeLabel(item?.title ?? "暂无预览文件", size: 16, weight: .semibold,
                             truncating: .byTruncatingTail)
        let message = makeLabel(item == nil ? "Agent 发来的文件会出现在这里" : "此文件无法内嵌预览",
                                color: Theme.mutedText)
        let stack = NSStackView(views: [name, message])
        stack.orientation = .vertical
        stack.alignment = .centerX
        stack.spacing = 10
        if item != nil {
            let open = NSButton(title: "用默认应用打开", target: self, action: #selector(openFile))
            styleSheetButton(open)
            stack.addArrangedSubview(open)
        }
        stack.translatesAutoresizingMaskIntoConstraints = false
        addSubview(stack)
        NSLayoutConstraint.activate([
            stack.centerXAnchor.constraint(equalTo: centerXAnchor),
            stack.centerYAnchor.constraint(equalTo: centerYAnchor),
            stack.leadingAnchor.constraint(greaterThanOrEqualTo: leadingAnchor, constant: 18),
            stack.trailingAnchor.constraint(lessThanOrEqualTo: trailingAnchor, constant: -18),
        ])
    }

    required init?(coder: NSCoder) { fatalError() }

    override var mouseDownCanMoveWindow: Bool { false }

    @objc private func openFile() {
        if let item { NSWorkspace.shared.open(item.url) }
    }
}
