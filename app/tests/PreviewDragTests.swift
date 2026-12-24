import AppKit

func checkPreviewWindowDrag(picture: URL, pdf: URL, markdown: URL,
                            expect: (@autoclosure () -> Bool, String) throws -> Void) throws {
    let controller = PreviewPanelController(persistFrame: false)
    let item = PreviewItem(localPath: picture.path, path: picture.path, source: .local,
                           title: "Image", caption: nil, page: nil, workspace: nil, remotePath: nil)
    controller.setItems([item], mode: .replace)
    RunLoop.current.run(until: Date(timeIntervalSinceNow: 0.05))
    let window = controller.window!
    window.contentView?.layoutSubtreeIfNeeded()

    let imageView = controller.renderer as? PreviewImageView
    try expect(imageView != nil && imageView?.mouseDownCanMoveWindow == false,
               "PreviewImageView blocks window background dragging")
    try expect(PreviewDocumentView(url: pdf, page: 1)?.mouseDownCanMoveWindow == false,
               "PreviewDocumentView blocks window background dragging")
    let docItem = PreviewItem(localPath: markdown.path, path: markdown.path, source: .local,
                              title: "Doc", caption: nil, page: nil, workspace: nil, remotePath: nil)
    try expect(PreviewWebView(item: docItem, kind: .markdown).mouseDownCanMoveWindow == false,
               "PreviewWebView blocks window background dragging")
    try expect(PreviewFileCard(item: nil).mouseDownCanMoveWindow == false
               && controller.content.annotations.mouseDownCanMoveWindow == false
               && PreviewAnnotationOverlay(draft: PreviewAnnotationDraft()).mouseDownCanMoveWindow == false,
               "Fallback card, annotation sidebar and overlay block window background dragging")

    let topPoint = NSPoint(x: controller.content.bounds.midX, y: controller.content.bounds.maxY - 12)
    let canvasPoint = imageView!.convert(NSPoint(x: imageView!.bounds.midX, y: imageView!.bounds.midY), to: nil)
    try expect(controller.content.allowsWindowBackgroundDrag(at: topPoint),
               "Top title area still allows dragging the preview window")
    try expect(!controller.content.allowsWindowBackgroundDrag(at: canvasPoint),
               "Preview canvas area disallows window background dragging")

    guard let down = NSEvent.mouseEvent(with: .leftMouseDown, location: canvasPoint, modifierFlags: [],
                                        timestamp: 0, windowNumber: window.windowNumber, context: nil,
                                        eventNumber: 1, clickCount: 1, pressure: 1),
          let up = NSEvent.mouseEvent(with: .leftMouseUp, location: canvasPoint, modifierFlags: [],
                                      timestamp: 0.01, windowNumber: window.windowNumber, context: nil,
                                      eventNumber: 2, clickCount: 1, pressure: 0),
          let headerDown = NSEvent.mouseEvent(with: .leftMouseDown, location: topPoint, modifierFlags: [],
                                              timestamp: 0.02, windowNumber: window.windowNumber, context: nil,
                                              eventNumber: 3, clickCount: 1, pressure: 1) else {
        try expect(false, "Synthetic mouse events should construct")
        return
    }
    window.sendEvent(down)
    try expect(!window.isMovableByWindowBackground,
               "Window background drag stays suppressed while dragging inside preview canvas")
    window.sendEvent(up)
    try expect(window.isMovableByWindowBackground,
               "Window background drag restores after mouseUp")
    window.sendEvent(down)
    try expect(!window.isMovableByWindowBackground,
               "Subsequent canvas mouseDown suppresses background drag again")
    window.sendEvent(headerDown)
    try expect(window.isMovableByWindowBackground,
               "Clicking the header restores background drag even if a drag session consumed mouseUp")

    let center = NSPoint(x: imageView!.bounds.midX, y: imageView!.bounds.midY)
    let baseRatio = imageView!.zoomRatio
    imageView!.magnify(by: 0.5, around: center)
    let zoomedRatio = imageView!.zoomRatio
    try expect(zoomedRatio > baseRatio * 1.4, "Trackpad pinch zooms PreviewImageView smoothly")
    imageView!.magnify(by: -0.5, around: center)
    try expect(abs(imageView!.zoomRatio - baseRatio) < baseRatio * 0.05,
               "Symmetric trackpad pinch returns PreviewImageView to the original scale")
    imageView!.magnify(by: -5.0, around: center)
    try expect(imageView!.zoomRatio > 0, "Large negative pinch magnification stays positive and clamped")
    imageView!.zoom(.fit)
    imageView!.toggleSmartZoom(around: center)
    try expect(imageView!.zoomRatio > baseRatio * 1.1, "Smart magnify zooms in from fit scale")
    imageView!.toggleSmartZoom(around: center)
    try expect(abs(imageView!.zoomRatio - baseRatio) < baseRatio * 0.05,
               "Second smart magnify returns PreviewImageView to fit scale")

    let pdfView = PreviewDocumentView(url: pdf, page: 1)!
    pdfView.frame = NSRect(x: 0, y: 0, width: 500, height: 420)
    pdfView.layoutSubtreeIfNeeded()
    try expect(pdfView.pdfScrollView?.allowsMagnification == true,
               "PDF preview scroll view enables trackpad magnification")
    let pdfBase = pdfView.pdf.scaleFactor
    pdfView.magnify(by: 0.4, at: NSPoint(x: 250, y: 210))
    try expect(!pdfView.pdf.autoScales && pdfView.pdf.scaleFactor > pdfBase * 1.3,
               "PDF trackpad magnification zooms and disables autoScales")
    pdfView.toggleSmartZoom(at: NSPoint(x: 250, y: 210))
    try expect(pdfView.pdf.autoScales, "PDF smart magnify restores autoScales from zoomed state")
    pdfView.toggleSmartZoom(at: NSPoint(x: 250, y: 210))
    try expect(!pdfView.pdf.autoScales && pdfView.pdf.scaleFactor >= 1.5,
               "PDF smart magnify zooms in from fit state")

    let webPreview = PreviewWebView(item: docItem, kind: .markdown)
    webPreview.frame = NSRect(x: 0, y: 0, width: 500, height: 400)
    webPreview.layoutSubtreeIfNeeded()
    try expect(webPreview.webView.allowsMagnification && webPreview.supportsZoom,
               "Web preview enables WKWebView trackpad magnification and toolbar zoom")
    webPreview.zoom(.zoomIn)
    try expect(webPreview.webView.magnification > 1.2 && webPreview.detail == "125%",
               "Web preview zoomIn increases magnification and updates detail")
    webPreview.zoom(.fit)
    try expect(abs(webPreview.webView.magnification - 1.0) < 0.01 && webPreview.detail == nil,
               "Web preview fit resets magnification to 100%")
    webPreview.magnify(by: 0.4, at: NSPoint(x: 250, y: 200))
    try expect(webPreview.webView.magnification > 1.3,
               "Web preview handles direct trackpad magnification")
    webPreview.toggleSmartZoom(at: NSPoint(x: 250, y: 200))
    try expect(abs(webPreview.webView.magnification - 1.0) < 0.01,
               "Web preview smart zoom toggles back to 100%")

    imageView!.zoom(.fit)
    let beforeControllerGesture = imageView!.zoomRatio
    try expect(!controller.handleMagnifyGesture(type: .magnify, magnification: 0.4, atWindowPoint: topPoint),
               "Magnify gesture outside preview canvas is ignored")
    try expect(controller.handleMagnifyGesture(type: .magnify, magnification: 0.4, atWindowPoint: canvasPoint)
               && imageView!.zoomRatio > beforeControllerGesture * 1.3,
               "Controller routes magnify gesture inside canvas directly to image preview")
    try expect(controller.handleMagnifyGesture(type: .smartMagnify, magnification: 0, atWindowPoint: canvasPoint)
               && abs(imageView!.zoomRatio - beforeControllerGesture) < beforeControllerGesture * 0.05,
               "Controller routes smartMagnify inside canvas back to fit scale")
    controller.startGestureMonitor()
    try expect(controller.gestureMonitor != nil, "Global gesture monitor starts while panel is presented")
    controller.stopGestureMonitor()
    try expect(controller.gestureMonitor == nil, "Global gesture monitor stops cleanly when panel closes")

    let longTitle = "1. 02_dotplot_neut_markers_expanded.png (中性粒 6 簇 58 基因完整注释与表达比例总览图)"
    let longItem = PreviewItem(localPath: picture.path, path: picture.path, source: .local,
                               title: longTitle, caption: nil, page: nil, workspace: nil, remotePath: nil,
                               sessionId: "sess-long", sessionLabel: "remote-root-261012-1 · Antigravity")
    controller.setItems([longItem], mode: .replace, sessionId: "sess-long",
                        sessionLabel: "remote-root-261012-1 · Antigravity")
    RunLoop.current.run(until: Date(timeIntervalSinceNow: 0.05))
    window.setFrame(NSRect(x: 0, y: 0, width: 860, height: 620), display: false)
    window.contentView?.layoutSubtreeIfNeeded()
    let titleView = controller.content.titleView
    try expect(titleView.canScrollHorizontally && titleView.maxOffset > 40,
               "Long preview title overflows cleanly for horizontal panning")
    try expect(!titleView.mouseDownCanMoveWindow,
               "Overflowing title drags text horizontally instead of moving the window")
    let titlePoint = titleView.convert(NSPoint(x: titleView.bounds.midX, y: titleView.bounds.midY), to: nil)
    try expect(!controller.content.allowsWindowBackgroundDrag(at: titlePoint),
               "Panel suppresses background window drag when clicking an overflowing title")
    titleView.pan(by: -60)
    try expect(titleView.currentOffset > 50, "Dragging left pans long title toward the trailing text")
    titleView.pan(by: 120)
    try expect(titleView.currentOffset == 0, "Dragging right clamps cleanly back to the leading edge")
    try expect(controller.content.sessionBadge.isHidden || controller.content.sessionBadge.frame.width >= 56,
               "Session badge never collapses into an unreadable dot next to a long title")

    window.setFrame(NSRect(x: 0, y: 0, width: 680, height: 480), display: false)
    window.contentView?.layoutSubtreeIfNeeded()
    try expect(controller.content.sessionBadge.isHidden || controller.content.sessionBadge.frame.width >= 56,
               "Narrow window hides or keeps session badge readable instead of crushing it")
    try expect(titleView.frame.width >= 80, "Title strip preserves minimum pannable width at min window size")

    controller.setItems([item], mode: .replace, sessionId: "sess-long",
                        sessionLabel: "remote-root-261012-1 · Antigravity")
    RunLoop.current.run(until: Date(timeIntervalSinceNow: 0.05))
    window.setFrame(NSRect(x: 0, y: 0, width: 860, height: 620), display: false)
    window.contentView?.layoutSubtreeIfNeeded()
    try expect(!titleView.canScrollHorizontally && titleView.mouseDownCanMoveWindow,
               "Short title does not overflow and keeps normal window background drag")

    let overlay = controller.content.captionOverlay
    try expect(!overlay.isExpandedCardVisible && overlay.isMetaPillVisible,
               "Item without caption shows compact metadata pill instead of full caption card")

    let explained = PreviewItem(localPath: picture.path, path: picture.path, source: .local,
                                title: "Explained", caption: "第 1 行对比各簇标志基因表达比例与均值强度，便于直接定位高表达程序。",
                                page: nil, workspace: nil, remotePath: nil)
    controller.setItems([explained], mode: .replace)
    RunLoop.current.run(until: Date(timeIntervalSinceNow: 0.05))
    window.contentView?.layoutSubtreeIfNeeded()
    try expect(overlay.isExpandedCardVisible && !overlay.isCollapsedChipVisible
               && overlay.displayedCaption == explained.caption,
               "Item with caption opens the floating Liquid Glass caption card")

    controller.content.toggleCaptionVisibility()
    try expect(!overlay.isExpandedCardVisible && overlay.isCollapsedChipVisible && overlay.isCaptionHiddenByUser,
               "Hiding caption collapses it into the corner trigger chip")
    controller.content.toggleCaptionVisibility()
    try expect(overlay.isExpandedCardVisible && !overlay.isCollapsedChipVisible && !overlay.isCaptionHiddenByUser,
               "Toggling caption again restores the floating caption card")

    controller.content.toggleCaptionVisibility()
    controller.setItems([docItem], mode: .replace)
    controller.displaySelection()
    try expect(!overlay.isCaptionHiddenByUser, "Caption visibility resets when selecting a different file")
    controller.setItems([explained], mode: .replace)
    controller.displaySelection()
    window.contentView?.layoutSubtreeIfNeeded()
    let canvasBeforeAnnotation = controller.content.canvas.frame
    controller.beginAnnotation()
    window.contentView?.layoutSubtreeIfNeeded()
    try expect(overlay.isEditingHidden && !overlay.isExpandedCardVisible && !overlay.isCollapsedChipVisible
               && !overlay.isMetaPillVisible && !overlay.isToastVisible && overlay.displayedFeedback.isEmpty,
               "Annotation mode hides the floating caption overlay and emits no bottom-bar status line")
    try expect(controller.content.canvas.frame == canvasBeforeAnnotation,
               "Entering annotation mode keeps canvas frame identical without vertical layout jump")
    controller.endAnnotation()
    window.contentView?.layoutSubtreeIfNeeded()
    try expect(!overlay.isEditingHidden && overlay.isExpandedCardVisible
               && controller.content.canvas.frame == canvasBeforeAnnotation,
               "Exiting annotation mode restores floating caption without shifting canvas frame")
}
