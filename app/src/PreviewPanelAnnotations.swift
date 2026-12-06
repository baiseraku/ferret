import AppKit

final class PreviewAnnotationEdit {
    let item: PreviewItem
    let overlay = PreviewAnnotationOverlay(draft: PreviewAnnotationDraft())
    var source: PreviewAnnotationSource?
    var frozen: PreviewImageView?

    init(item: PreviewItem) { self.item = item }
}

extension PreviewPanelController {
    var canAnnotate: Bool {
        guard activeItem != nil, reviewedAnnotation == nil else { return false }
        switch renderer {
        case is PreviewImageView, is PreviewDocumentView: return true
        case let web as PreviewWebView: return web.supportsAnnotation
        case let quickLook as PreviewQuickLookView: return quickLook.supportsAnnotation
        default: return false
        }
    }

    func bindAnnotationControls() {
        content.annotationToolbar.onTool = { [weak self] tool in
            guard let overlay = self?.annotationEdit?.overlay else { return }
            overlay.finishText()
            overlay.draft.tool = tool
            overlay.refresh()
        }
        content.annotationToolbar.onColor = { [weak self] color in
            guard let overlay = self?.annotationEdit?.overlay else { return }
            overlay.finishText()
            overlay.draft.color = color
            overlay.refresh()
        }
        content.annotationToolbar.onAction = { [weak self] action in self?.performAnnotationAction(action) }
        content.annotations.onAction = { [weak self] action, export in
            self?.annotationSidebarAction(action, export: export)
        }
        content.annotations.onClear = { [weak self] in self?.clearAnnotationExports() }
    }

    func beginAnnotation() {
        guard annotationEdit == nil, canAnnotate, let item = activeItem else { return }
        let edit = PreviewAnnotationEdit(item: item)
        annotationEdit = edit
        window?.isMovableByWindowBackground = false
        if window?.isVisible == true {
            NSApp.activate(ignoringOtherApps: true)
            window?.makeKey()
        }
        content.setAnnotationMode(true)
        edit.overlay.onChange = { [weak self] in self?.updateAnnotationControls() }
        updateAnnotationControls()

        if let image = renderer as? PreviewImageView {
            guard let bitmap = image.annotationBitmap else { annotationUnavailable(edit); return }
            edit.source = .image(bitmap)
            installAnnotationOverlay(edit.overlay, on: image)
        } else if let document = renderer as? PreviewDocumentView {
            edit.source = .pdf(document.document)
            installAnnotationOverlay(edit.overlay, on: document)
        } else {
            content.mountTemporaryCanvas(edit.overlay)
            let snapshot: (CGImage?) -> Void = { [weak self, weak edit] bitmap in
                guard let self, let edit, self.annotationEdit === edit else { return }
                guard let bitmap else { self.annotationUnavailable(edit); return }
                let frozen = PreviewImageView(bitmap: bitmap)
                edit.frozen = frozen
                edit.source = .image(bitmap)
                edit.overlay.removeFromSuperview()
                self.content.mountTemporaryCanvas(frozen)
                self.installAnnotationOverlay(edit.overlay, on: frozen)
                self.updateAnnotationControls()
            }
            if let web = renderer as? PreviewWebView { web.annotationSnapshot(snapshot) }
            else if let quickLook = renderer as? PreviewQuickLookView { quickLook.annotationSnapshot(snapshot) }
        }
        updateAnnotationControls()
    }

    private func annotationUnavailable(_ edit: PreviewAnnotationEdit) {
        guard annotationEdit === edit else { return }
        endAnnotation()
        content.feedback("此文件类型暂不支持标注")
    }

    private func installAnnotationOverlay(_ overlay: PreviewAnnotationOverlay, on image: PreviewImageView) {
        overlay.contentRectForPage = { [weak image, weak overlay] _ in
            guard let image, let overlay else { return .zero }
            return overlay.convert(image.imageRect, from: image)
        }
        overlay.pageAt = { [weak overlay] point in overlay?.contentRectForPage(0).contains(point) == true ? 0 : nil }
        overlay.onScroll = { [weak image] in image?.scrollWheel(with: $0) }
        overlay.onMagnify = { [weak image] in image?.magnify(with: $0) }
        image.annotationGeometryChanged = { [weak overlay] in overlay?.geometryChanged() }
        pinView(overlay, in: image, horizontal: 0, vertical: 0)
        window?.makeFirstResponder(overlay)
    }

    private func installAnnotationOverlay(_ overlay: PreviewAnnotationOverlay, on document: PreviewDocumentView) {
        overlay.contentRectForPage = { [weak document, weak overlay] page in
            guard let document, let overlay else { return .zero }
            return document.annotationRect(for: page, in: overlay, box: .mediaBox)
        }
        overlay.clipForPage = { [weak document, weak overlay] page in
            guard let document, let overlay else { return .zero }
            return document.annotationRect(for: page, in: overlay, box: document.pdf.displayBox)
        }
        overlay.pageAt = { [weak document, weak overlay] point in
            guard let document, let overlay else { return nil }
            return document.annotationPage(at: point, in: overlay)
        }
        overlay.onScroll = { [weak document] in document?.pdfScrollView?.scrollWheel(with: $0) }
        overlay.onMagnify = { [weak document] event in
            guard let pdf = document?.pdf else { return }
            pdf.autoScales = false
            pdf.scaleFactor = min(pdf.maxScaleFactor, max(pdf.minScaleFactor, pdf.scaleFactor * (1 + event.magnification)))
        }
        pinView(overlay, in: document, horizontal: 0, vertical: 0)
        document.annotationGeometryChanged = { [weak overlay] in overlay?.geometryChanged() }
        document.observeAnnotationScroll()
        window?.makeFirstResponder(overlay)
    }

    private func updateAnnotationControls() {
        guard let edit = annotationEdit else { return }
        let overlay = edit.overlay
        content.annotationToolbar.render(overlay.draft, pendingText: overlay.hasPendingText)
        if edit.source == nil {
            content.feedback("正在准备标注底图…")
        } else if edit.source?.isPDF == true {
            let pages = overlay.draft.annotatedPages
            let detail = pages.map { String($0 + 1) }.joined(separator: "、")
            let suffix = pages.isEmpty ? "" : "（第 \(detail) 页）"
            content.feedback("标注模式 · 已标注 \(pages.count) 页\(suffix)")
        } else {
            content.feedback("标注模式")
        }
    }

    func performAnnotationAction(_ action: PreviewAnnotationToolbar.Action) {
        guard let edit = annotationEdit else { return }
        let overlay = edit.overlay
        switch action {
        case .undo: overlay.draft.undo()
        case .redo: overlay.draft.redo()
        case .clear:
            overlay.finishText(commit: false)
            overlay.draft.clear()
        case .cancel: endAnnotation(); return
        case .done:
            overlay.finishText()
            guard let source = edit.source, !overlay.draft.pages.isEmpty else { return }
            do {
                let images = try PreviewAnnotationExporter.export(source, pages: overlay.draft.pages)
                try annotationStore.save(images, for: edit.item)
                endAnnotation()
                renderAnnotations()
                content.feedback("已导出 \(images.count) 张标注图片")
            } catch {
                content.feedback("导出失败 · \(error.localizedDescription)")
            }
            return
        }
        overlay.refresh()
    }

    func endAnnotation() {
        guard let edit = annotationEdit else { return }
        annotationEdit = nil
        edit.overlay.finishText(commit: false)
        edit.overlay.removeFromSuperview()
        edit.frozen?.removeFromSuperview()
        (renderer as? PreviewImageView)?.annotationGeometryChanged = nil
        if let document = renderer as? PreviewDocumentView {
            document.annotationGeometryChanged = nil
            document.observeAnnotationScroll()
        }
        window?.isMovableByWindowBackground = true
        content.setAnnotationMode(false)
        content.setAnnotationAvailable(canAnnotate)
        content.feedback("")
        if selectionRefreshPending {
            selectionRefreshPending = false
            displaySelection()
        }
    }

    func handleAnnotationKey(_ event: NSEvent) -> Bool {
        guard let overlay = annotationEdit?.overlay else { return false }
        if event.keyCode == 53 {
            if overlay.isEditingText { overlay.finishText(commit: false) }
            else { endAnnotation() }
            return true
        }
        if event.modifierFlags.contains(.command) {
            if [36, 76].contains(event.keyCode) {
                performAnnotationAction(.done)
                return true
            }
            switch event.charactersIgnoringModifiers?.lowercased() {
            case "z":
                guard !overlay.isEditingText else { return false }
                performAnnotationAction(event.modifierFlags.contains(.shift) ? .redo : .undo)
            case "e", "r", "[", "]": break
            default: return false
            }
            return true
        }
        guard !overlay.isEditingText, let pdf = (renderer as? PreviewDocumentView)?.pdf else { return false }
        switch event.keyCode {
        case 116: pdf.goToPreviousPage(nil)
        case 121: pdf.goToNextPage(nil)
        default: return false
        }
        return true
    }

    func renderAnnotations() {
        content.annotations.render(annotationStore.exports, selection: reviewedAnnotation?.url)
    }

    func annotationSidebarAction(_ action: PreviewAnnotationSidebar.Action, export: PreviewAnnotationExport) {
        switch action {
        case .review:
            guard annotationEdit == nil else { return }
            if reviewedAnnotation?.url == export.url {
                displaySelection()
            } else {
                reviewedAnnotation = export
                showSelection()
            }
        case .copyImage:
            let copied = PreviewAnnotationTransfer.copy(PreviewAnnotationTransfer.imageItem(for: export.url), to: .general)
            content.feedback(copied ? "已复制标注图片" : "无法复制标注图片")
        case .copyPath:
            let copied = PreviewAnnotationTransfer.copy(PreviewAnnotationTransfer.pathItem(for: export.url), to: .general)
            content.feedback(copied ? "已复制文件路径" : "无法复制文件路径")
        case .reveal:
            NSWorkspace.shared.activateFileViewerSelecting([export.url])
        case .delete:
            do {
                try annotationStore.remove(export.url)
                if reviewedAnnotation?.url == export.url { displaySelection() }
                else { renderAnnotations() }
            } catch {
                content.feedback("删除失败 · \(error.localizedDescription)")
            }
        }
    }

    private func clearAnnotationExports() {
        do {
            try annotationStore.clear()
            if reviewedAnnotation != nil { displaySelection() }
            else { renderAnnotations() }
        } catch {
            renderAnnotations()
            content.feedback("清空失败 · \(error.localizedDescription)")
        }
    }

    func clearAnnotationsAndCancelEdit() {
        endAnnotation()
        clearAnnotationExports()
    }
}
