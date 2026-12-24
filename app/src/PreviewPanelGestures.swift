import AppKit

extension PreviewPanelController {
    func startGestureMonitor() {
        guard gestureMonitor == nil else { return }
        gestureMonitor = NSEvent.addGlobalMonitorForEvents(matching: [.magnify, .smartMagnify]) { [weak self] event in
            let type = event.type
            let amount: CGFloat = type == .magnify ? event.magnification : 0
            if Thread.isMainThread {
                self?.handleGlobalGesture(type: type, magnification: amount)
            } else {
                DispatchQueue.main.async {
                    self?.handleGlobalGesture(type: type, magnification: amount)
                }
            }
        }
    }

    func stopGestureMonitor() {
        if let monitor = gestureMonitor {
            NSEvent.removeMonitor(monitor)
            gestureMonitor = nil
        }
    }

    private func handleGlobalGesture(type: NSEvent.EventType, magnification: CGFloat) {
        guard let window, window.isVisible else { return }
        let screenPoint = NSEvent.mouseLocation
        guard NSWindow.windowNumber(at: screenPoint, belowWindowWithWindowNumber: 0) == window.windowNumber else {
            return
        }
        let windowPoint = window.convertPoint(fromScreen: screenPoint)
        _ = handleMagnifyGesture(type: type, magnification: magnification, atWindowPoint: windowPoint)
    }

    @discardableResult
    func handleMagnifyGesture(type: NSEvent.EventType, magnification: CGFloat, atWindowPoint point: NSPoint) -> Bool {
        guard content.containsCanvasPoint(point) else { return false }
        let target: PreviewRenderer? = annotationEdit?.frozen ?? renderer
        let handled: Bool
        switch target {
        case let image as PreviewImageView:
            let local = image.convert(point, from: nil)
            if type == .smartMagnify { image.toggleSmartZoom(around: local) }
            else { image.magnify(by: magnification, around: local) }
            handled = true
        case let document as PreviewDocumentView:
            let local = document.convert(point, from: nil)
            if type == .smartMagnify { document.toggleSmartZoom(at: local) }
            else { document.magnify(by: magnification, at: local) }
            handled = true
        case let web as PreviewWebView where web.supportsZoom:
            let local = web.convert(point, from: nil)
            if type == .smartMagnify { web.toggleSmartZoom(at: local) }
            else { web.magnify(by: magnification, at: local) }
            handled = true
        default:
            handled = false
        }
        if handled { annotationEdit?.overlay.geometryChanged() }
        return handled
    }
}
