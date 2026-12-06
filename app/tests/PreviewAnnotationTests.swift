import AppKit

func runPreviewAnnotationTests() throws {
    let folder = URL(fileURLWithPath: NSTemporaryDirectory(), isDirectory: true)
        .appendingPathComponent("annotation-tests-\(UUID().uuidString)", isDirectory: true)
    try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
    defer { try? FileManager.default.removeItem(at: folder) }
    let tests = PreviewAnnotationTests(folder: folder)
    try tests.modelAndGestures()
    try tests.exportImagesAndPDF()
    try tests.sidebarAndLifecycle()
    print("PASS: \(tests.checks) preview annotation checks")
}

final class PreviewAnnotationTests {
    let folder: URL
    private(set) var checks = 0
    let signature = Data([137, 80, 78, 71, 13, 10, 26, 10])

    init(folder: URL) { self.folder = folder }

    func expect(_ condition: @autoclosure () throws -> Bool, _ message: String) throws {
        checks += 1
        guard try condition() else { throw Failure(message) }
    }

    struct Failure: LocalizedError {
        let errorDescription: String?
        init(_ message: String) { errorDescription = message }
    }

    func modelAndGestures() throws {
        let draft = PreviewAnnotationDraft()
        try expect(PreviewAnnotationTool.allCases.map(\.rawValue) == ["oval", "rectangle", "arrow", "pen", "number", "text"],
                   "Six annotation tools are present")
        try expect(draft.tool == .oval && draft.color == .red && draft.nextNumber == 1, "Initial tool, color and number")
        let overlay = PreviewAnnotationOverlay(draft: draft)
        overlay.frame = CGRect(x: 0, y: 0, width: 400, height: 300)
        overlay.contentRectForPage = { _ in overlay.bounds }
        defer { overlay.contentRectForPage = { _ in .zero } }
        var page = 0
        overlay.pageAt = { _ in page }
        draft.tool = .number

        func mark(_ n: Int, on page: Int) throws -> (CGPoint, CGFloat) {
            for mark in draft.pages[page] ?? [] {
                if case let .number(value, center, radius) = mark.shape, value == n { return (center, radius) }
            }
            throw Failure("Missing marker \(n) on page \(page)")
        }
        try gesture(on: overlay, from: CGPoint(x: 100, y: 90))
        try expect(mark(1, on: 0).1 == PreviewAnnotation.defaultRadius, "Click creates a default number")
        try gesture(on: overlay, from: CGPoint(x: 100, y: 90), to: CGPoint(x: 160, y: 120))
        try expect(mark(1, on: 0).0 == CGPoint(x: 0.4, y: 0.4), "Dragging inside moves the selected number")
        draft.undo()
        try expect(mark(1, on: 0).0 == CGPoint(x: 0.25, y: 0.3), "Undo restores the number position")
        draft.redo()
        try expect(mark(1, on: 0).0 == CGPoint(x: 0.4, y: 0.4), "Redo restores the moved position")

        let grip = PreviewAnnotationDrawing.handle(center: CGPoint(x: 160, y: 120),
                                                    radius: PreviewAnnotation.defaultRadius * 300)
        try gesture(on: overlay, from: grip, to: CGPoint(x: 370, y: 280))
        try expect(mark(1, on: 0).1 == PreviewAnnotation.radiusRange.upperBound, "Resize handle clamps to maximum")
        let grown = PreviewAnnotationDrawing.handle(center: CGPoint(x: 160, y: 120),
                                                     radius: PreviewAnnotation.radiusRange.upperBound * 300)
        try gesture(on: overlay, from: grown, to: CGPoint(x: 160, y: 120))
        try expect(mark(1, on: 0).1 == PreviewAnnotation.radiusRange.lowerBound, "Resize handle clamps to minimum")
        draft.undo()
        try expect(mark(1, on: 0).1 == PreviewAnnotation.radiusRange.upperBound, "Undo restores the radius")
        draft.redo()
        try expect(mark(1, on: 0).1 == PreviewAnnotation.radiusRange.lowerBound, "Redo reapplies the radius")
        let radius = try mark(1, on: 0).1
        try gesture(on: overlay, from: CGPoint(x: 160 - radius * 300, y: 120), to: CGPoint(x: 132, y: 120))
        try expect(abs(mark(1, on: 0).1 - 28 / 300) < 0.001, "Dragging the selected number edge resizes it")

        page = 2
        try gesture(on: overlay, from: CGPoint(x: 70, y: 60), to: CGPoint(x: 100, y: 60))
        try expect(abs(mark(2, on: 2).1 - 0.1) < 0.001 && draft.nextNumber == 3 && draft.annotatedPages == [0, 2],
                   "A new drag sets the radius and advances numbering across pages")
        draft.undo()
        try expect(draft.nextNumber == 2 && draft.annotatedPages == [0], "Undo rolls back the highest number across pages")
        try gesture(on: overlay, from: CGPoint(x: 70, y: 60))
        try expect(draft.nextNumber == 3 && !draft.canRedo, "A replacement number reuses the sequence and drops redo")

        draft.tool = .arrow
        try gesture(on: overlay, from: CGPoint(x: 70, y: 60), to: CGPoint(x: 145, y: 125))
        try expect(draft.pages[2]?.count == 2 && mark(2, on: 2).0 == CGPoint(x: 0.175, y: 0.2),
                   "Arrow drawing over a number does not move it")
        draft.clear()
        try expect(draft.annotatedPages.isEmpty && draft.nextNumber == 1 && draft.canUndo, "Clear resets the draft")
        draft.undo()
        try expect(draft.annotatedPages == [0, 2], "Clear is undoable")
    }

    func gesture(on overlay: PreviewAnnotationOverlay, from start: CGPoint, to end: CGPoint? = nil) throws {
        func event(_ type: NSEvent.EventType, at point: CGPoint) throws -> NSEvent {
            guard let event = NSEvent.mouseEvent(with: type, location: overlay.convert(point, to: nil),
                                                modifierFlags: [], timestamp: 0, windowNumber: 0, context: nil,
                                                eventNumber: 0, clickCount: 1, pressure: 1) else {
                throw Failure("Could not create a mouse event")
            }
            return event
        }
        overlay.mouseDown(with: try event(.leftMouseDown, at: start))
        if let end { overlay.mouseDragged(with: try event(.leftMouseDragged, at: end)) }
        overlay.mouseUp(with: try event(.leftMouseUp, at: end ?? start))
    }

    func sidebarAndLifecycle() throws {
        let fm = FileManager.default
        let root = folder.appendingPathComponent("runs")
        let stale = root.appendingPathComponent(UUID().uuidString)
        try fm.createDirectory(at: stale, withIntermediateDirectories: true)
        let unrelated = root.appendingPathComponent("keep")
        try fm.createDirectory(at: unrelated, withIntermediateDirectories: false)
        let storage = PreviewAnnotationStore(root: root)
        let concurrent = PreviewAnnotationStore(root: root)
        defer { concurrent.cleanup(); storage.cleanup() }
        try expect(!fm.fileExists(atPath: stale.path) && fm.fileExists(atPath: unrelated.path)
                   && fm.fileExists(atPath: storage.directory.path), "Startup sweeps stale runs and keeps active and unrelated folders")
        let mode = try fm.attributesOfItem(atPath: storage.directory.path)[.posixPermissions] as? NSNumber
        try expect(mode?.intValue == 0o700, "Run directory is private")

        let file = folder.appendingPathComponent("latency.png")
        try PreviewFixture.chart().write(to: file)
        let controller = PreviewPanelController(persistFrame: false, annotationStore: storage)
        let window = controller.window!
        window.setContentSize(CGSize(width: 680, height: 440))
        let item = PreviewFixture.item(file)
        func load() {
            controller.setItems([item], mode: .replace)
            RunLoop.current.run(until: Date(timeIntervalSinceNow: 0.02))
            window.contentView?.layoutSubtreeIfNeeded()
        }

        let start = CGPoint(x: 0.35, y: 0.4)
        func export() throws -> URL {
            controller.beginAnnotation()
            try expect(controller.annotationEdit != nil && !window.isMovableByWindowBackground,
                       "Editing locks the window background")
            let overlay = controller.annotationEdit?.overlay
            overlay?.draft.put(.init(color: .blue, shape: .number(1, center: start, radius: 0.08)), on: 0)
            overlay?.refresh()
            let toolbar = controller.content.annotationToolbar
            window.contentView?.layoutSubtreeIfNeeded()
            let bar = controller.content.convert(toolbar.bounds, from: toolbar)
            try expect(bar.minX >= 0 && bar.width > 300 && bar.maxX <= 680,
                       "Every annotation control fits at the minimum window width")
            controller.performAnnotationAction(.done)
            try expect(controller.annotationEdit == nil && window.isMovableByWindowBackground,
                       "Finish restores window drag behavior")
            guard let export = storage.exports.first else { throw Failure("Expected export in the annotation sidebar") }
            return export.url
        }

        load()
        try expect(controller.content.annotations.isHidden, "Sidebar is hidden before the first export")
        let first = try export()
        try expect(!controller.content.annotations.isHidden && fm.fileExists(atPath: first.path), "Sidebar shows an existing PNG")
        let info = storage.exports[0]
        try expect(info.source.localPath == file.path && info.bytes == Data(contentsOf: first).count,
                   "Export tracks the original path and exact byte count")
        controller.annotationSidebarAction(.review, export: info)
        try expect(controller.reviewedAnnotation?.url == first && controller.items.count == 1 && !controller.canAnnotate,
                   "Reviewing an export leaves the original items alone")
        controller.annotationSidebarAction(.review, export: info)
        try expect(controller.reviewedAnnotation == nil && controller.canAnnotate,
                   "Clicking the active export again exits export review")
        controller.annotationSidebarAction(.review, export: info)
        controller.content.onSelect?(0)
        try expect(controller.reviewedAnnotation == nil && controller.canAnnotate, "Selecting the original exits export review")
        let drag = PreviewAnnotationTransfer.draggingItem(for: first)
        let provider = drag.item as? NSURL
        let dragURL = provider?.pasteboardPropertyList(forType: .fileURL) as? String
        try expect(dragURL.flatMap(URL.init(string:)) == first, "Dragging writes the real PNG file URL")
        let pasteImage = PreviewAnnotationTransfer.imageItem(for: first)
        try expect(pasteImage?.data(forType: .png)?.starts(with: signature) == true
                   && pasteImage?.string(forType: .fileURL) == first.absoluteString, "Copy image offers PNG bytes and file URL")
        let pastePath = PreviewAnnotationTransfer.pathItem(for: first)
        try expect(pastePath.string(forType: .string) == first.path && pastePath.types == [.string],
                   "Copy path writes only plain text")

        let esc = NSEvent.keyEvent(with: .keyDown, location: .zero, modifierFlags: [], timestamp: 0,
                                  windowNumber: 0, context: nil, characters: "\u{1B}",
                                  charactersIgnoringModifiers: "\u{1B}", isARepeat: false, keyCode: 53)!
        controller.beginAnnotation()
        try expect(controller.handleKey(esc) && controller.annotationEdit == nil
                   && window.isMovableByWindowBackground && fm.fileExists(atPath: first.path),
                   "Escape cancels the draft and retains prior exports")
        controller.present(focus: false)
        try expect(window.isVisible, "Preview is visible before Escape")
        try expect(controller.handleKey(esc) && !window.isVisible && fm.fileExists(atPath: first.path)
                   && storage.exports.count == 1, "Escape in normal mode hides and preserves exports")
        controller.annotationSidebarAction(.delete, export: info)
        try expect(!fm.fileExists(atPath: first.path) && controller.content.annotations.isHidden,
                   "Deleting the last export removes the PNG and hides the sidebar")

        let redClose = try export()
        try expect(!controller.windowShouldClose(window) && !fm.fileExists(atPath: redClose.path)
                   && controller.items.count == 1 && controller.content.annotations.isHidden,
                   "Red close deletes annotations and keeps the original list")
        let clearAll = try export()
        controller.clearAllSessions()
        try expect(!fm.fileExists(atPath: clearAll.path) && controller.totalItemCount == 0
                   && controller.content.annotations.isHidden, "Clear all removes annotations and original items")
        load()
        let clearMCP = try export()
        let reply = controller.receive(Data(#"{"command":"close","clear":true,"allSessions":true}"#.utf8))
        let decoded = try JSONSerialization.jsonObject(with: reply) as? [String: Any]
        try expect(decoded?["ok"] as? Bool == true && !fm.fileExists(atPath: clearMCP.path)
                   && storage.exports.isEmpty, "MCP close with clear deletes the annotations")
        load()
        let quit = try export()
        storage.cleanup()
        try expect(!fm.fileExists(atPath: quit.path) && !fm.fileExists(atPath: storage.directory.path)
                   && storage.exports.isEmpty, "Cleanup removes the entire run directory and export records")
    }
}
