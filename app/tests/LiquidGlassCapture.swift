import Cocoa

enum LiquidGlassCapture {
    static func run(to folder: URL, offscreen: Bool) throws {
        let app = NSApplication.shared
        app.setActivationPolicy(offscreen ? .prohibited : .regular)
        app.finishLaunching()
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)

        if offscreen {
            try renderOffscreen(to: folder)
        } else {
            guard let screen = NSScreen.main else { throw CaptureError.noDisplay }
            guard screen.visibleFrame.width >= 1000, screen.visibleFrame.height >= 700 else {
                throw CaptureError.displayTooSmall
            }
            if #available(macOS 14.0, *) { app.activate() }
            else { app.activate(ignoringOtherApps: true) }
            try captureWindows(to: folder, on: screen)
        }
    }

    private static func captureWindows(to folder: URL, on screen: NSScreen) throws {
        // A real window behind Ferret gives WindowServer a repeatable, colored backdrop.
        let backdrop = NSWindow(contentRect: screen.frame, styleMask: .borderless,
                                backing: .buffered, defer: false)
        backdrop.contentView = CaptureBackdrop()
        backdrop.orderBack(nil)
        defer { backdrop.orderOut(nil) }

        let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
        defer { NSStatusBar.system.removeStatusItem(item) }
        guard let anchor = item.button else { throw CaptureError.noStatusItem }
        anchor.image = FerretIcon.statusBarImage()

        for (tone, name) in appearances {
            let appearance = NSAppearance(named: name)!
            NSApp.appearance = appearance
            let target = LiquidGlassFixture.window(appearance: appearance)
            let window = target.window
            for size in LiquidGlassFixture.windowSizes {
                window.setContentSize(size)
                let visible = screen.visibleFrame
                window.setFrameOrigin(NSPoint(x: floor(visible.midX - window.frame.width / 2),
                                              y: floor(visible.midY - window.frame.height / 2)))
                window.makeKeyAndOrderFront(nil)
                settle()
                try capture(window, to: folder.appendingPathComponent(windowName(size, tone: tone)))
            }
            window.orderOut(nil)

            let controller = LiquidGlassFixture.agentPanel(appearance: appearance)
            let panel = controller.window!
            panel.center()
            panel.makeKeyAndOrderFront(nil)
            settle()
            try capture(panel, to: folder.appendingPathComponent(agentPanelName(tone)))
            panel.orderOut(nil)

            let previewPanel = try makePreviewPanel(appearance: appearance)
            let previewWindow = previewPanel.window!
            previewWindow.makeKeyAndOrderFront(nil)
            settle()
            try capture(previewWindow, to: folder.appendingPathComponent("preview-panel-\(tone).png"))
            previewWindow.orderOut(nil)

            for preview in PopoverPreview.allCases {
                let content = try LiquidGlassFixture.popover(appearance: appearance, short: preview.isShort)
                let popover = NSPopover()
                popover.appearance = appearance
                popover.behavior = .transient
                popover.contentViewController = content
                popover.contentSize = content.preferredContentSize
                popover.show(relativeTo: anchor.bounds, of: anchor, preferredEdge: .minY)
                settle()
                preview.position(content)
                settle()
                guard let popoverWindow = content.view.window else { throw CaptureError.noPopover }
                try capture(popoverWindow, to: folder.appendingPathComponent(preview.filename(tone)))
                popover.close()
                settle()
            }
        }
    }

    static func settingsPreview(to folder: URL) throws {
        let app = NSApplication.shared
        app.setActivationPolicy(.prohibited)
        app.finishLaunching()
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        for (tone, name) in appearances {
            let appearance = NSAppearance(named: name)!
            app.appearance = appearance
            try renderSettings(to: folder, appearance: appearance, tone: tone)
        }
    }

    private static func renderSettings(to folder: URL, appearance: NSAppearance, tone: String) throws {
        let panel = LiquidGlassFixture.agentPanel(appearance: appearance)
        let panelWindow = panel.window!
        panelWindow.contentView!.layoutSubtreeIfNeeded()
        panelWindow.displayIfNeeded()
        settle()
        try render(panelWindow.contentView!, to: folder.appendingPathComponent(agentPanelName(tone)))
        let tabs = uiDescendants(panel.content).compactMap { $0 as? NSSegmentedControl }.first!
        tabs.selectedSegment = 1
        tabs.sendAction(tabs.action, to: tabs.target)
        panelWindow.contentView!.layoutSubtreeIfNeeded()
        settle()
        try render(panelWindow.contentView!, to: folder.appendingPathComponent("skill-library-\(tone).png"))
    }

    private static func renderOffscreen(to folder: URL) throws {
        for (tone, name) in appearances {
            let appearance = NSAppearance(named: name)!
            NSApp.appearance = appearance
            let target = LiquidGlassFixture.window(appearance: appearance)
            for size in LiquidGlassFixture.windowSizes {
                target.window.setContentSize(size)
                let content = target.window.contentView!
                let frame = content.superview.flatMap { $0.bounds.size == size ? $0 : nil } ?? content
                try render(frame, to: folder.appendingPathComponent(windowName(size, tone: tone)))
                let page = target.helperPage!
                target.workspacePage?.isHidden = true
                page.isHidden = false
                for mode in [CollaborationMode.native, .t3code] {
                    page.display(Collaboration(groups: [], notes: [], key: nil, launch: false, mode: mode))
                    try render(frame, to: folder.appendingPathComponent(mode.rawValue + "-" + windowName(size, tone: tone)))
                }
                let helpers = ["数据核对", "日志排查", "结果复核", "文档整理"].enumerated().map { i, name in
                    Collaboration.Member(id: String(i), name: name, state: i == 0 ? "running" : "completed",
                                         model: "gpt-6", effort: "medium")
                }
                let team = Collaboration.Team(key: "demo", team: "team-001", project: "/Demo", members: helpers)
                let note = Collaboration.Note(sender: "2", recipient: "0", body: "已完成复核。", stamp: 1797500000)
                page.display(Collaboration(groups: [team], notes: [note], key: "demo", launch: false))
                try render(frame, to: folder.appendingPathComponent("helpers-" + windowName(size, tone: tone)))
                let now = Date().timeIntervalSince1970
                let parent = Collaboration.Member(id: "t1", name: "agy", state: "idle", model: "agy",
                                                  effort: nil, address: "t1", canSend: true, keep: true, resume: false,
                                                  createdAt: now - 4200)
                let children = helpers.enumerated().map { i, member in
                    Collaboration.Member(id: member.id, name: member.name, state: i == 0 ? "working" : "idle",
                                         model: "Codex", effort: nil, address: "t2" + String(i), canSend: i != 0,
                                         keep: true, resume: true, createdAt: now - 1550 + Double(i) * 310,
                                         parentID: i == 2 ? nil : (i == 3 ? "2" : "t1"))
                }
                let native = Collaboration.Team(key: "workspace:demo", team: "5 个 Agent", project: "/Demo",
                                                members: children, leader: parent)
                let notes = [
                    Collaboration.Note(sender: "user:ferret", recipient: "0", body: "核对导出数据", stamp: now - 1130),
                    Collaboration.Note(sender: "2", recipient: "0", body: "已完成复核。", stamp: now - 440),
                    Collaboration.Note(sender: "3", recipient: "user:ferret", body: "文档已整理，核对结果已写入项目记录。\n下一步可按日期复查各项数据，再确认最终版本。", stamp: now - 120)
                ]
                page.display(Collaboration(groups: [native], notes: notes, key: native.key, launch: false,
                                           core: "online", autoKeep: true,
                                           links: [PeerLink(id: "x", a: "t1", b: "2", first: "sent", second: "sent")]))
                try render(frame, to: folder.appendingPathComponent("herdr-" + windowName(size, tone: tone)))
                if let list = page.subviews.compactMap({ ($0 as? NSScrollView)?.documentView as? MessageCards }).first {
                    list.cards.last?.header.performClick(nil)
                    try render(frame, to: folder.appendingPathComponent("expanded-" + windowName(size, tone: tone)))
                    let bar = page.subviews.compactMap { $0 as? TimelineScroll }.first!
                    bar.move(to: now - 980)
                    try render(frame, to: folder.appendingPathComponent("history-" + windowName(size, tone: tone)))
                }
                selectBoardView(page, active: true)
                page.display(Collaboration(groups: [native], notes: notes, key: native.key, launch: false,
                                           core: "online", autoKeep: true, board: sampleBoard(now: now)))
                try render(frame, to: folder.appendingPathComponent("board-" + windowName(size, tone: tone)))
                selectBoardView(page, active: false)
                target.showWorkspacePage()
            }

            try renderAccounts(to: folder, tone: tone)
            try renderSettings(to: folder, appearance: appearance, tone: tone)
            let previewPanel = try makePreviewPanel(appearance: appearance)
            let previewWindow = previewPanel.window!
            let previewContent = previewWindow.contentView!
            let previewFrame = previewContent.superview.flatMap {
                $0.bounds.size == previewWindow.frame.size ? $0 : nil
            } ?? previewContent
            try render(previewFrame, to: folder.appendingPathComponent("preview-panel-\(tone).png"))
            try PreviewFixture.annotate(previewPanel)
            try render(previewFrame, to: folder.appendingPathComponent("preview-annotate-\(tone).png"))

            for preview in PopoverPreview.allCases {
                let content = try LiquidGlassFixture.popover(appearance: appearance, short: preview.isShort)
                let host = NSWindow(contentRect: NSRect(origin: .zero, size: content.preferredContentSize),
                                    styleMask: .borderless, backing: .buffered, defer: true)
                host.appearance = appearance
                let frame = installWindowMaterial(in: host, material: .popover)
                let shell = host.contentView!
                shell.wantsLayer = true
                shell.layer?.cornerRadius = QuotaScrollView.cardInset + GlassRadius.card
                shell.layer?.cornerCurve = .continuous
                shell.layer?.masksToBounds = true
                pinView(content.view, in: frame, horizontal: 0, vertical: 0)
                frame.layoutSubtreeIfNeeded()
                preview.position(content)
                try render(shell, to: folder.appendingPathComponent(preview.filename(tone)))
            }
        }
    }

    private static func makePreviewPanel(appearance: NSAppearance) throws -> PreviewPanelController {
        let fixture = URL(fileURLWithPath: NSTemporaryDirectory())
            .appendingPathComponent("preview-fixture-\(UUID().uuidString)")
        try FileManager.default.createDirectory(at: fixture, withIntermediateDirectories: true)
        return try PreviewFixture.panel(appearance: appearance, folder: fixture)
    }

    private static let appearances: [(String, NSAppearance.Name)] = [("light", .aqua), ("dark", .darkAqua)]

    private static func windowName(_ size: NSSize, tone: String) -> String {
        "window-\(Int(size.width))x\(Int(size.height))-\(tone).png"
    }

    private enum PopoverPreview: String, CaseIterable {
        case normal
        case shortTop = "short-top"
        case shortMid = "short-mid"
        case shortScrolled = "short-scrolled"

        var isShort: Bool { self != .normal }

        func position(_ content: QuotaPopoverViewController) {
            let maxOffset = content.testDocumentHeight - content.testViewportHeight
            switch self {
            case .normal, .shortTop: content.scrollToTop()
            case .shortMid: content.testSetScrollOffset(maxOffset / 2)
            case .shortScrolled: content.testSetScrollOffset(maxOffset)
            }
        }

        func filename(_ tone: String) -> String { "popover-\(rawValue)-\(tone).png" }
    }

    private static func agentPanelName(_ tone: String) -> String {
        "agent-management-\(tone).png"
    }

    private static func settle() {
        RunLoop.current.run(until: Date(timeIntervalSinceNow: 0.65))
    }

    private static func capture(_ window: NSWindow, to file: URL) throws {
        let number = window.windowNumber
        guard number > 0 else { throw CaptureError.noWindow }
        let process = Process()
        process.executableURL = URL(fileURLWithPath: "/usr/sbin/screencapture")
        process.arguments = ["-x", "-S", "-o", "-l\(number)", file.path]
        try process.run()
        process.waitUntilExit()
        guard process.terminationStatus == 0, let data = try? Data(contentsOf: file),
              let image = NSBitmapImageRep(data: data),
              abs(CGFloat(image.pixelsWide) / window.backingScaleFactor - window.frame.width) <= 2,
              abs(CGFloat(image.pixelsHigh) / window.backingScaleFactor - window.frame.height) <= 2 else {
            throw CaptureError.failed(file.lastPathComponent)
        }
        print("\(image.pixelsWide)×\(image.pixelsHigh) \(file.path)")
    }

    private static func renderAccounts(to folder: URL, tone: String) throws {
        let client = CodexSwitchClient(runner: { args in
            if args.prefix(2).joined(separator: " ") == "quota check" {
                let accounts = ["工作账号", "备用账号"].enumerated().map { i, name in
                    let windows = [18000, 604800].map { duration in
                        let value = duration == 18000 ? (i == 0 ? 8.0 : 91.0) : 65.0
                        return CodexQuotaWindow(windowId: String(duration), durationSeconds: duration,
                            label: "", remainingPercent: value, rawRemainingPercent: value,
                            resetsAt: nil, resetsAtEpoch: Date().timeIntervalSince1970 + 3600, isLow: value < 10)
                    }
                    return CodexQuotaAccount(id: String(i), label: name, accountKey: String(i), isActive: i == 0,
                                             status: "fresh", errorCode: nil, plan: nil, windows: windows)
                }
                let magpie = CodexMagpieState(openaiBaseUrl: nil, pointsToMagpie3425: false,
                                              mcpCountOn3425: 0, conflictWarning: nil)
                return try JSONEncoder().encode(CodexQuotaCheckReply(ok: true, thresholdPercent: 10,
                    sampledAt: "", activeAccountKey: "0", magpieState: magpie, accounts: accounts, lowAlerts: []))
            }
            if args.first == "accounts" { return Data(#"{"ok":true,"hasPending":false}"#.utf8) }
            return try JSONEncoder().encode(CodexSessionsReply(ok: true, hcAvailable: true, allIdle: true,
                blockingCount: 0, managedRestorableCount: 0, sessions: []))
        })
        let owner = CodexSwitchCoordinator(client: client)
        owner.refreshState()
        try codexWait { !owner.busy }
        let panel = CodexAlertPanel(coordinator: owner)
        let host = NSWindow(contentRect: NSRect(x: 40, y: 40, width: 60, height: 40),
                            styleMask: .borderless, backing: .buffered, defer: false)
        defer { panel.close(animated: false) }
        guard panel.show(relativeTo: host.contentView, expanded: true, alerts: [], refresh: false),
              let view = host.childWindows?.first?.contentView else { throw CaptureError.noWindow }
        settle()
        try render(view, to: folder.appendingPathComponent("accounts-\(tone).png"))
    }

    private static func render(_ view: NSView, to file: URL) throws {
        view.layoutSubtreeIfNeeded()
        let bounds = view.bounds
        guard let bitmap = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: Int(bounds.width * 2),
                                            pixelsHigh: Int(bounds.height * 2), bitsPerSample: 8,
                                            samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
                                            colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)
        else { throw CaptureError.failed(file.lastPathComponent) }
        bitmap.size = bounds.size
        view.cacheDisplay(in: bounds, to: bitmap)
        guard let png = bitmap.representation(using: .png, properties: [:])
        else { throw CaptureError.failed(file.lastPathComponent) }
        try png.write(to: file)
        print("\(bitmap.pixelsWide)×\(bitmap.pixelsHigh) \(file.path)")
    }

    private enum CaptureError: LocalizedError {
        case noDisplay, displayTooSmall, noStatusItem, noPopover, noWindow, failed(String)

        var errorDescription: String? {
            switch self {
            case .noDisplay: "找不到 WindowServer 显示器。"
            case .displayTooSmall: "可见屏幕区域须至少为 1000 × 700 pt。"
            case .noStatusItem: "菜单栏图标不可用。"
            case .noPopover: "AppKit 未创建 Popover 窗口。"
            case .noWindow: "WindowServer 未分配窗口编号。"
            case .failed(let name): "截屏失败（\(name)）。"
            }
        }
    }
}

private final class CaptureBackdrop: NSView {
    override func draw(_ dirtyRect: NSRect) {
        let colors = [Theme.hex(0x285A82), Theme.hex(0x539F9A), Theme.hex(0xCB7D91), Theme.hex(0x654C91)]
        for (index, color) in colors.enumerated() {
            let width = bounds.width / CGFloat(colors.count)
            color.setFill()
            NSRect(x: CGFloat(index) * width, y: 0, width: width, height: bounds.height).fill()
        }
    }
}
