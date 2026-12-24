import AppKit

final class PreviewPanelController: NSWindowController, NSWindowDelegate {
    let content = PreviewPanelView()
    var onItemsChange: ((Int) -> Void)?
    private var store = PreviewSessionStore()
    private(set) var renderer: PreviewRenderer?
    private var inFlightRefreshes: Set<String> = []
    private let client = WorkspaceClient()
    let annotationStore: PreviewAnnotationStore
    var annotationEdit: PreviewAnnotationEdit?
    var reviewedAnnotation: PreviewAnnotationExport?
    var selectionRefreshPending = false
    var gestureMonitor: Any?

    var sessions: [PreviewSession] { store.sessions }
    var selectedSessionId: String? { store.selectedSessionId }
    var totalItemCount: Int { store.totalItemCount }
    var items: [PreviewItem] { store.displayedItems }
    var activeIndex: Int? { store.displayedActiveIndex }
    var activeItem: PreviewItem? { store.activeItem }

    init(persistFrame: Bool = true, annotationStore: PreviewAnnotationStore = PreviewAnnotationStore()) {
        self.annotationStore = annotationStore
        let panel = PreviewPanel(contentRect: NSRect(x: 0, y: 0, width: 860, height: 620),
                                 styleMask: [.titled, .closable, .resizable, .fullSizeContentView, .nonactivatingPanel],
                                 backing: .buffered, defer: true)
        panel.title = "文件预览"
        panel.titleVisibility = .hidden
        panel.titlebarAppearsTransparent = true
        panel.titlebarSeparatorStyle = .none
        panel.hidesOnDeactivate = false
        panel.isReleasedWhenClosed = false
        panel.isMovableByWindowBackground = true
        panel.collectionBehavior = [.moveToActiveSpace, .fullScreenAuxiliary]
        panel.minSize = NSSize(width: 680, height: 440)
        panel.level = .normal
        super.init(window: panel)
        let glass = installWindowMaterial(in: panel, material: .popover)
        pinView(content, in: glass, horizontal: 0, vertical: 0)
        if persistFrame {
            let restored = panel.setFrameUsingName("FerretPreviewPanel")
            if !restored { panel.center() }
            panel.setFrameAutosaveName("FerretPreviewPanel")
        } else {
            panel.center()
        }
        panel.delegate = self
        content.onAction = { [weak self] in self?.perform($0) }
        content.onSelect = { [weak self] in self?.select($0) }
        content.onRemove = { [weak self] in self?.remove($0) }
        content.onSelectSession = { [weak self] in self?.selectSession($0) }
        content.onRemoveSession = { [weak self] in self?.removeSession($0) }
        bindAnnotationControls()
        panel.onKey = { [weak self] in self?.handleKey($0) ?? false }
        panel.allowsBackgroundDrag = { [weak self] point in
            guard let self else { return false }
            return self.annotationEdit == nil && self.content.allowsWindowBackgroundDrag(at: point)
        }
        panel.canRestoreBackgroundDrag = { [weak self] in self?.annotationEdit == nil }
        panel.onMagnifyGesture = { [weak self] event in
            let amount: CGFloat = event.type == .magnify ? event.magnification : 0
            return self?.handleMagnifyGesture(type: event.type, magnification: amount,
                                              atWindowPoint: event.locationInWindow) ?? false
        }
        displaySelection()
    }

    deinit { stopGestureMonitor() }

    required init?(coder: NSCoder) { fatalError() }

    func receive(_ data: Data) -> Data {
        let reply: PreviewReply
        do {
            let request = try JSONDecoder().decode(PreviewRequest.self, from: data)
            let sid = PreviewSessionStore.normalizedId(request.sessionId)
            let label = PreviewSessionStore.normalizedLabel(request.sessionLabel, id: sid)
            let allSessions = request.allSessions ?? false
            switch request.command {
            case .show:
                guard let incoming = request.items, (1...24).contains(incoming.count),
                      incoming.allSatisfy({ $0.bytes != nil && ($0.page ?? 1) >= 1 }) else {
                    return PreviewReply.failure("INVALID_ITEMS", "请选择 1 至 24 个符合大小限制的普通文件。").encoded
                }
                let mode = request.mode ?? .append
                let stamped = applyItems(incoming, mode: mode, sessionId: sid, sessionLabel: label)
                present(focus: request.focus ?? false)
                let session = store.session(for: sid)
                reply = PreviewReply(
                    ok: true,
                    mode: mode.rawValue,
                    count: session?.items.count ?? 0,
                    totalCount: store.totalItemCount,
                    activeIndex: session?.activeIndex,
                    sessionId: sid,
                    sessionLabel: session?.label ?? label,
                    sessions: store.summaries(),
                    shown: stamped
                )
            case .list:
                reply = store.snapshot(sessionId: sid, allSessions: allSessions, visible: window?.isVisible ?? false)
            case .close:
                closePanel(clear: request.clear ?? false, sessionId: sid, allSessions: allSessions)
                reply = store.snapshot(sessionId: sid, allSessions: allSessions, visible: window?.isVisible ?? false)
            }
        } catch {
            reply = .failure("INVALID_REQUEST", "无法读取预览命令。")
        }
        return reply.encoded
    }

    func setItems(_ incoming: [PreviewItem], mode: PreviewMode,
                  sessionId: String = PreviewSession.defaultId, sessionLabel: String? = nil) {
        _ = applyItems(incoming, mode: mode, sessionId: sessionId, sessionLabel: sessionLabel)
    }

    private func applyItems(_ incoming: [PreviewItem], mode: PreviewMode,
                            sessionId: String, sessionLabel: String?) -> [PreviewItem] {
        let previousTotal = store.totalItemCount
        let stamped = store.setItems(incoming, mode: mode, sessionId: sessionId, sessionLabel: sessionLabel)
        if store.totalItemCount != previousTotal { onItemsChange?(store.totalItemCount) }
        // Queue expensive renderer initialization after the IPC handler returns its acknowledgement.
        DispatchQueue.main.async { [weak self] in self?.displaySelection() }
        return stamped
    }

    func clearSession(_ sessionId: String) {
        let previousTotal = store.totalItemCount
        store.clearSession(sessionId)
        if store.totalItemCount != previousTotal { onItemsChange?(store.totalItemCount) }
        DispatchQueue.main.async { [weak self] in self?.displaySelection() }
    }

    func clearAllSessions() {
        let previousTotal = store.totalItemCount
        store.clearAll()
        clearAnnotationsAndCancelEdit()
        if store.totalItemCount != previousTotal { onItemsChange?(store.totalItemCount) }
        DispatchQueue.main.async { [weak self] in self?.displaySelection() }
    }

    func selectSession(_ sessionId: String?) {
        guard annotationEdit == nil, store.selectSession(sessionId) else { return }
        displaySelection()
    }

    func removeSession(_ sessionId: String) {
        guard annotationEdit == nil else { return }
        let previousTotal = store.totalItemCount
        store.clearSession(sessionId)
        if store.totalItemCount != previousTotal { onItemsChange?(store.totalItemCount) }
        displaySelection()
    }

    func present(focus: Bool) {
        guard let window else { return }
        constrainFrame(window)
        if focus {
            NSApp.activate(ignoringOtherApps: true)
            window.orderFrontRegardless()
            window.makeKey()
        } else {
            // 后台 .accessory 模式下使用 orderFrontRegardless 才能浮到前台终端之上，
            // 同时因 .nonactivatingPanel 不会激活应用或抢走终端输入焦点。
            window.orderFrontRegardless()
        }
        startGestureMonitor()
    }

    private func constrainFrame(_ window: NSWindow) {
        var frame = window.frame
        let screen = NSScreen.screens.max {
            let first = $0.visibleFrame.intersection(frame)
            let second = $1.visibleFrame.intersection(frame)
            return first.width * first.height < second.width * second.height
        }
        guard let visible = (screen ?? NSScreen.main)?.visibleFrame else { return }
        if visible.intersection(frame).isEmpty {
            frame.origin = NSPoint(x: visible.midX - frame.width / 2, y: visible.midY - frame.height / 2)
        }
        frame.size.width = min(frame.width, visible.width)
        frame.size.height = min(frame.height, visible.height)
        frame.origin.x = min(max(visible.minX, frame.minX), visible.maxX - frame.width)
        frame.origin.y = min(max(visible.minY, frame.minY), visible.maxY - frame.height)
        if frame != window.frame { window.setFrame(frame, display: false) }
    }

    func closePanel(clear: Bool, sessionId: String? = nil, allSessions: Bool = true) {
        stopGestureMonitor()
        window?.orderOut(nil)
        guard clear else { return }
        if allSessions || sessionId == nil {
            clearAllSessions()
        } else if let sessionId {
            clearAnnotationsAndCancelEdit()
            clearSession(sessionId)
        }
    }

    func windowShouldClose(_ sender: NSWindow) -> Bool {
        closePanel(clear: false)
        clearAnnotationsAndCancelEdit()
        return false
    }

    func setPinned(_ pinned: Bool) {
        window?.level = pinned ? .floating : .normal
        content.setPinned(pinned)
    }

    private func select(_ index: Int) {
        guard annotationEdit == nil, store.selectDisplayed(index) else { return }
        displaySelection()
    }

    private func remove(_ index: Int) {
        guard annotationEdit == nil else { return }
        let previousTotal = store.totalItemCount
        guard store.removeDisplayed(index) else { return }
        if store.totalItemCount != previousTotal { onItemsChange?(store.totalItemCount) }
        displaySelection()
    }

    func displaySelection() {
        guard annotationEdit == nil else { selectionRefreshPending = true; return }
        reviewedAnnotation = nil
        showSelection()
    }

    func showSelection() {
        content.render(items: store.displayedItems, index: store.displayedActiveIndex,
                       sessions: store.sessions, selectedSessionId: store.selectedSessionId,
                       pinned: window?.level == .floating, reviewing: reviewedAnnotation)
        let item = activeItem
        if let export = reviewedAnnotation {
            renderer = PreviewImageView(url: export.url)
        } else if let item, item.bytes != nil {
            let kind = PreviewKind(url: item.url)
            let view: PreviewRenderer?
            switch kind {
            case .image: view = PreviewImageView(url: item.url)
            case .pdf: view = PreviewDocumentView(url: item.url, page: item.page)
            case .html, .markdown, .text: view = PreviewWebView(item: item, kind: kind)
            case .quickLook: view = PreviewQuickLookView(item: item)
            }
            renderer = view ?? PreviewFileCard(item: item)
        } else {
            renderer = PreviewFileCard(item: item)
        }
        renderer?.detailChanged = { [weak self] in
            self?.updatePreviewMetadata()
        }
        content.display(renderer, item: reviewedAnnotation == nil ? item : nil)
        updatePreviewMetadata()
        renderAnnotations()
        let refreshing = reviewedAnnotation == nil && item.map { inFlightRefreshes.contains($0.localPath) } == true
        content.feedback(refreshing ? "正在刷新远端副本…" : "", refreshing: refreshing)
    }

    private func updatePreviewMetadata() {
        if let export = reviewedAnnotation {
            content.setAnnotationMetadata(export, detail: renderer?.detail)
        } else {
            content.setMetadata(renderer?.detail, item: annotationEdit?.item ?? activeItem)
        }
        content.setAnnotationAvailable(canAnnotate)
    }

    private func perform(_ action: PreviewPanelView.Action) {
        switch action {
        case .zoomOut: renderer?.zoom(.out)
        case .zoomIn: renderer?.zoom(.zoomIn)
        case .zoomFit: renderer?.zoom(.fit)
        case .zoomActual: renderer?.zoom(.actual)
        case .annotate: beginAnnotation()
        case .pin: setPinned(window?.level != .floating)
        case .clear:
            if let sid = store.selectedSessionId, store.sessions.count > 1 {
                clearSession(sid)
            } else {
                clearAllSessions()
            }
        case .refresh: if reviewedAnnotation == nil { refresh() }
        case .reveal:
            if let url = reviewedAnnotation?.url ?? activeItem?.url { NSWorkspace.shared.activateFileViewerSelecting([url]) }
        case .open:
            if let url = reviewedAnnotation?.url ?? activeItem?.url { NSWorkspace.shared.open(url) }
        case .copy:
            if let export = reviewedAnnotation { annotationSidebarAction(.copyPath, export: export) }
            else if let item = activeItem {
                NSPasteboard.general.clearContents()
                NSPasteboard.general.setString(item.localPath, forType: .string)
                content.feedback("已复制本机路径")
            }
        }
    }

    private struct RefreshReply: Decodable { let localPath: String }

    private func refresh() {
        guard let item = activeItem else { return }
        guard let remote = item.remoteLocation else { displaySelection(); return }
        guard inFlightRefreshes.insert(item.localPath).inserted else { return }
        content.feedback("正在刷新远端副本…", refreshing: true)
        client.request(RefreshReply.self, ["preview-refresh", "--mirror", remote.mirror, "--remote-path", remote.path]) {
            [weak self] result in
            guard let self else { return }
            self.inFlightRefreshes.remove(item.localPath)
            guard self.activeItem?.localPath == item.localPath,
                  self.activeItem?.workspace == item.workspace,
                  self.activeItem?.remotePath == item.remotePath else { return }
            self.displaySelection()
            guard self.annotationEdit == nil else { return }
            switch result {
            case .success: self.content.feedback("已刷新远端副本")
            case .failure(let error): self.content.feedback(error.localizedDescription)
            }
        }
    }

    func handleKey(_ event: NSEvent) -> Bool {
        if annotationEdit != nil { return handleAnnotationKey(event) }
        if event.keyCode == 53 {
            closePanel(clear: false)
            return true
        }
        guard event.modifierFlags.contains(.command), let key = event.charactersIgnoringModifiers?.lowercased()
        else { return false }
        switch key {
        case "e": beginAnnotation()
        case "i": content.toggleCaptionVisibility()
        case "c":
            guard let export = reviewedAnnotation else { return false }
            annotationSidebarAction(.copyImage, export: export)
        case "+", "=": perform(.zoomIn)
        case "-": perform(.zoomOut)
        case "0": perform(.zoomFit)
        case "r": perform(.refresh)
        case "[", "]":
            let count = items.count
            if let idx = activeIndex, count > 0 && (count > 1 || reviewedAnnotation != nil) {
                select((idx + (key == "[" ? count - 1 : 1)) % count)
            }
        default: return false
        }
        return true
    }
}

private final class PreviewPanel: NSPanel {
    var onKey: ((NSEvent) -> Bool)?
    var allowsBackgroundDrag: ((NSPoint) -> Bool)?
    var canRestoreBackgroundDrag: (() -> Bool)?
    var onMagnifyGesture: ((NSEvent) -> Bool)?
    private var suppressedBackgroundDrag = false
    override var canBecomeKey: Bool { true }
    override var canBecomeMain: Bool { false }

    override func performKeyEquivalent(with event: NSEvent) -> Bool {
        onKey?(event) == true || super.performKeyEquivalent(with: event)
    }

    override func sendEvent(_ event: NSEvent) {
        if event.type == .keyDown,
           ([53, 116, 121].contains(event.keyCode)
            || event.modifierFlags.contains(.command) && [36, 76].contains(event.keyCode)),
           onKey?(event) == true { return }
        if (event.type == .magnify || event.type == .smartMagnify),
           onMagnifyGesture?(event) == true { return }
        if event.type == .leftMouseDown {
            let allowed = allowsBackgroundDrag?(event.locationInWindow) ?? true
            if allowed {
                if suppressedBackgroundDrag {
                    suppressedBackgroundDrag = false
                    isMovableByWindowBackground = canRestoreBackgroundDrag?() ?? true
                }
            } else if isMovableByWindowBackground {
                suppressedBackgroundDrag = true
                isMovableByWindowBackground = false
            }
        }
        super.sendEvent(event)
        if event.type == .leftMouseUp, suppressedBackgroundDrag {
            suppressedBackgroundDrag = false
            isMovableByWindowBackground = canRestoreBackgroundDrag?() ?? true
        }
    }
}
