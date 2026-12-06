import AppKit

enum PreviewFixture {
    static func item(_ url: URL, source: PreviewSource = .local, title: String? = nil,
                     caption: String? = nil, page: Int? = nil) -> PreviewItem {
        PreviewItem(localPath: url.path, path: url.lastPathComponent, source: source,
                    title: title ?? url.lastPathComponent, caption: caption, page: page,
                    workspace: nil, remotePath: nil)
    }

    static func panel(appearance: NSAppearance, folder: URL) throws -> PreviewPanelController {
        let picture = folder.appendingPathComponent("latency.png")
        let text = folder.appendingPathComponent("notes.md")
        let remoteNote = folder.appendingPathComponent("deploy.md")
        try chart().write(to: picture)
        try "# 请求耗时\n\n采样自本地示例数据。".write(to: text, atomically: true, encoding: .utf8)
        try "# 远端发布说明\n\n另一个对话推送的预览文档。".write(to: remoteNote, atomically: true, encoding: .utf8)
        let store = PreviewAnnotationStore(root: folder.appendingPathComponent("annotation-cache"))
        let controller = PreviewPanelController(persistFrame: false, annotationStore: store)
        let panel = controller.window!
        panel.appearance = appearance
        panel.setContentSize(NSSize(width: 860, height: 620))
        controller.setItems([
            item(remoteNote, source: .remote, title: "发布检查.md", caption: "来自另一个并行对话"),
        ], mode: .replace, sessionId: "fixture-other", sessionLabel: "dsh-remote · Codex")
        controller.setItems([
            item(text, source: .local, title: "采样说明.md"),
            item(picture, source: .cache, title: "请求耗时分布.png",
                 caption: "同一批请求按耗时分组。80–120 ms 区间的样本最多。"),
        ], mode: .replace, sessionId: "fixture-main", sessionLabel: "ferret · Antigravity")
        controller.displaySelection()
        panel.contentView!.layoutSubtreeIfNeeded()
        return controller
    }

    static func annotate(_ controller: PreviewPanelController) throws {
        controller.beginAnnotation()
        guard let exported = controller.annotationEdit?.overlay.draft else { throw CocoaError(.fileReadUnknown) }
        exported.put(.init(color: .red, shape: .oval(CGPoint(x: 0.39, y: 0.23), CGPoint(x: 0.52, y: 0.50))), on: 0)
        exported.put(.init(color: .blue, shape: .number(1, center: CGPoint(x: 0.54, y: 0.22), radius: 0.035)), on: 0)
        controller.performAnnotationAction(.done)
        guard !controller.annotationStore.exports.isEmpty else { throw CocoaError(.fileWriteUnknown) }

        controller.beginAnnotation()
        guard let overlay = controller.annotationEdit?.overlay else { throw CocoaError(.fileReadUnknown) }
        let draft = overlay.draft
        draft.tool = .number
        draft.put(.init(color: .red, shape: .number(1, center: CGPoint(x: 0.55, y: 0.26), radius: 0.048)), on: 0)
        draft.put(.init(color: .blue, shape: .number(2, center: CGPoint(x: 0.74, y: 0.52), radius: 0.038)), on: 0)
        draft.put(.init(color: .red, shape: .arrow(CGPoint(x: 0.51, y: 0.32), CGPoint(x: 0.46, y: 0.43))), on: 0)
        draft.put(.init(color: .blue, shape: .rectangle(CGPoint(x: 0.71, y: 0.63), CGPoint(x: 0.82, y: 0.87))), on: 0)
        draft.put(.init(color: .yellow, shape: .text("核对峰值", origin: CGPoint(x: 0.58, y: 0.16))), on: 0)
        controller.window?.contentView?.layoutSubtreeIfNeeded()
        let point = PreviewAnnotationDrawing.point(CGPoint(x: 0.74, y: 0.52), in: overlay.contentRectForPage(0))
        let location = overlay.convert(point, to: nil)
        for type in [NSEvent.EventType.leftMouseDown, .leftMouseUp] {
            guard let event = NSEvent.mouseEvent(with: type, location: location, modifierFlags: [], timestamp: 0,
                                                windowNumber: 0, context: nil, eventNumber: 0, clickCount: 1,
                                                pressure: 1) else { throw CocoaError(.fileReadUnknown) }
            if type == .leftMouseDown { overlay.mouseDown(with: event) }
            else { overlay.mouseUp(with: event) }
        }
    }

    static func chart() throws -> Data {
        let size = NSSize(width: 1040, height: 670)
        let image = NSImage(size: size, flipped: true) { bounds in
            Theme.hex(0xF8FAF9).setFill()
            bounds.fill()
            func label(_ text: String, _ x: CGFloat, _ y: CGFloat, _ size: CGFloat,
                       color: NSColor = Theme.hex(0x203534), weight: NSFont.Weight = .regular) {
                (text as NSString).draw(at: NSPoint(x: x, y: y), withAttributes: [
                    .font: NSFont.systemFont(ofSize: size, weight: weight), .foregroundColor: color,
                ])
            }
            label("请求耗时分布", 68, 52, 42, weight: .semibold)
            label("本地采样 · 共 480 个请求", 70, 112, 22, color: Theme.hex(0x526764))
            let left: CGFloat = 116
            let bottom: CGFloat = 555
            for value in [0, 40, 80, 120, 160] {
                let y = bottom - CGFloat(value) * 2.2
                Theme.hex(0xD8E3DF).setFill()
                NSRect(x: left, y: y, width: 830, height: 2).fill()
                label(String(value), 64, y - 13, 20)
            }
            let bins = [("0–40", 26), ("40–80", 88), ("80–120", 164), ("120–160", 116),
                        ("160–200", 62), ("200–240", 24)]
            for (index, bin) in bins.enumerated() {
                let x = left + 24 + CGFloat(index) * 135
                let height = CGFloat(bin.1) * 2.2
                Theme.hex(index == 2 ? 0x19745A : 0x82B5A6).setFill()
                let bar = NSRect(x: x, y: bottom - height, width: 86, height: height)
                NSBezierPath(roundedRect: bar, xRadius: 5, yRadius: 5).fill()
                label(bin.0, x - 1, bottom + 16, 20)
            }
            label("耗时（ms）", 476, 610, 21, color: Theme.hex(0x526764))
            return true
        }
        guard let tiff = image.tiffRepresentation, let bitmap = NSBitmapImageRep(data: tiff),
              let data = bitmap.representation(using: .png, properties: [:]) else {
            throw CocoaError(.fileWriteUnknown)
        }
        return data
    }
}
