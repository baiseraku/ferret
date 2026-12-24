import AppKit
import PDFKit

final class PreviewDocumentView: NSView, PreviewRenderer {
    let pdf = PDFView()
    let document: PDFDocument
    private var initialPage: Int?
    var detailChanged: (() -> Void)?
    var annotationGeometryChanged: (() -> Void)?
    private var scrollObserver: NSObjectProtocol?
    private var magnifyObserver: NSObjectProtocol?
    private weak var observedClip: NSClipView?
    private weak var observedScroll: NSScrollView?
    private var previousBoundsNotifications = false

    var view: NSView { self }
    var supportsZoom: Bool { true }
    var pageNumber: Int? { pdf.currentPage.map { document.index(for: $0) + 1 } }
    var detail: String? {
        "第 \(pageNumber ?? 1) / \(document.pageCount) 页 · \(Int((pdf.scaleFactor * 100).rounded()))%"
    }

    init?(url: URL, page: Int?) {
        guard let document = PDFDocument(url: url), document.pageCount > 0 else { return nil }
        self.document = document
        initialPage = min(max(1, page ?? 1), document.pageCount) - 1
        super.init(frame: .zero)
        pdf.displayMode = .singlePageContinuous
        pdf.displaysPageBreaks = true
        pdf.backgroundColor = .controlBackgroundColor
        pdf.minScaleFactor = 0.25
        pdf.maxScaleFactor = 8.0
        pdf.document = document
        pdf.autoScales = true
        pinView(pdf, in: self, horizontal: 0, vertical: 0)
        configureScrollMagnification()
        NotificationCenter.default.addObserver(self, selector: #selector(pageChanged),
                                               name: .PDFViewPageChanged, object: pdf)
        NotificationCenter.default.addObserver(self, selector: #selector(pageChanged),
                                               name: .PDFViewScaleChanged, object: pdf)
    }

    required init?(coder: NSCoder) { fatalError() }

    override var mouseDownCanMoveWindow: Bool { false }

    override func layout() {
        super.layout()
        if let index = initialPage, !bounds.isEmpty, let page = document.page(at: index) {
            initialPage = nil
            pdf.layoutSubtreeIfNeeded()
            pdf.go(to: page)
            pageChanged()
        }
        configureScrollMagnification()
        observeAnnotationScroll()
        annotationGeometryChanged?()
    }

    private func configureScrollMagnification() {
        guard let scroll = pdfScrollView else { return }
        scroll.allowsMagnification = true
        scroll.minMagnification = pdf.minScaleFactor
        scroll.maxMagnification = pdf.maxScaleFactor
        guard observedScroll !== scroll else { return }
        if let magnifyObserver { NotificationCenter.default.removeObserver(magnifyObserver) }
        observedScroll = scroll
        magnifyObserver = NotificationCenter.default.addObserver(
            forName: NSScrollView.willStartLiveMagnifyNotification, object: scroll, queue: nil
        ) { [weak self] _ in
            self?.pdf.autoScales = false
        }
    }

    func magnify(by magnification: CGFloat, at pointInSelf: NSPoint) {
        let target = min(pdf.maxScaleFactor, max(pdf.minScaleFactor, pdf.scaleFactor * exp(magnification)))
        pdf.autoScales = false
        if let scroll = pdfScrollView, let docView = scroll.documentView {
            scroll.setMagnification(target, centeredAt: docView.convert(pointInSelf, from: self))
        } else {
            pdf.scaleFactor = target
        }
        pageChanged()
    }

    func toggleSmartZoom(at pointInSelf: NSPoint) {
        let fit = max(pdf.minScaleFactor, pdf.scaleFactorForSizeToFit)
        if pdf.autoScales || abs(pdf.scaleFactor - fit) <= fit * 0.05 {
            let target = min(pdf.maxScaleFactor, max(1.5, fit * 1.8))
            pdf.autoScales = false
            if let scroll = pdfScrollView, let docView = scroll.documentView {
                scroll.setMagnification(target, centeredAt: docView.convert(pointInSelf, from: self))
            } else {
                pdf.scaleFactor = target
            }
        } else {
            pdf.autoScales = true
        }
        pageChanged()
    }

    override func magnify(with event: NSEvent) {
        magnify(by: event.magnification, at: convert(event.locationInWindow, from: nil))
    }

    override func smartMagnify(with event: NSEvent) {
        toggleSmartZoom(at: convert(event.locationInWindow, from: nil))
    }

    @objc private func pageChanged() {
        detailChanged?()
        annotationGeometryChanged?()
    }

    var pdfScrollView: NSScrollView? { pdf.documentView?.enclosingScrollView }

    func observeAnnotationScroll() {
        let clip = annotationGeometryChanged == nil ? nil : pdfScrollView?.contentView
        guard observedClip !== clip else { return }
        if let scrollObserver { NotificationCenter.default.removeObserver(scrollObserver) }
        observedClip?.postsBoundsChangedNotifications = previousBoundsNotifications
        scrollObserver = nil
        observedClip = clip
        guard let clip else { return }
        previousBoundsNotifications = clip.postsBoundsChangedNotifications
        clip.postsBoundsChangedNotifications = true
        scrollObserver = NotificationCenter.default.addObserver(forName: NSView.boundsDidChangeNotification,
                                                                 object: clip, queue: nil) { [weak self] _ in
            self?.annotationGeometryChanged?()
        }
    }

    func annotationPage(at point: CGPoint, in overlay: NSView) -> Int? {
        let location = pdf.convert(point, from: overlay)
        guard let page = pdf.page(for: location, nearest: false),
              page.bounds(for: pdf.displayBox).contains(pdf.convert(location, to: page)) else { return nil }
        return document.index(for: page)
    }

    func annotationRect(for index: Int, in overlay: NSView, box: PDFDisplayBox) -> CGRect {
        guard let page = document.page(at: index) else { return .zero }
        return overlay.convert(pdf.convert(page.bounds(for: box), from: page), from: pdf)
    }

    func zoom(_ action: PreviewZoom) {
        switch action {
        case .out: pdf.zoomOut(nil)
        case .zoomIn: pdf.zoomIn(nil)
        case .fit: pdf.autoScales = true
        case .actual: pdf.autoScales = false; pdf.scaleFactor = 1
        }
    }

    deinit {
        if let scrollObserver { NotificationCenter.default.removeObserver(scrollObserver) }
        if let magnifyObserver { NotificationCenter.default.removeObserver(magnifyObserver) }
        NotificationCenter.default.removeObserver(self)
    }
}
