import AppKit
import Darwin
import PDFKit

private struct PreviewTestError: LocalizedError {
    let errorDescription: String?
    init(_ message: String) { errorDescription = message }
}

func runPreviewTests() throws {
    var checks = 0
    func expect(_ value: @autoclosure () -> Bool, _ message: String) throws {
        checks += 1
        guard value() else { throw PreviewTestError(message) }
    }
    let app = NSApplication.shared
    let activationPolicy = app.activationPolicy()
    app.setActivationPolicy(.accessory)
    defer { app.setActivationPolicy(activationPolicy) }

    let root = URL(fileURLWithPath: ROOT).appendingPathComponent(".cache/pv-\(getpid())")
    try FileManager.default.createDirectory(at: root, withIntermediateDirectories: false,
                                            attributes: [.posixPermissions: 0o700])
    defer { try? FileManager.default.removeItem(at: root) }
    let picture = root.appendingPathComponent("figure.png")
    let pdf = root.appendingPathComponent("pages.pdf")
    let markdown = root.appendingPathComponent("report.md")
    let html = root.appendingPathComponent("offline.html")
    let svg = root.appendingPathComponent("diagram.svg")
    let rtf = root.appendingPathComponent("note.rtf")
    try PreviewFixture.chart().write(to: picture)
    try makePreviewPDF(at: pdf)
    try "# Report\n\n**Read** <script>text</script>\n\n- First\n- Second".write(to: markdown, atomically: true, encoding: .utf8)
    try """
        <h1 id="proof">Offline HTML</h1>
        <script>document.body.setAttribute('data-executed', 'yes')</script>
        <img id="remote" src="http://127.0.0.1:1/no-network.svg">
        """.write(to: html, atomically: true, encoding: .utf8)
    try #"<svg xmlns="http://www.w3.org/2000/svg" width="20" height="20"><circle cx="10" cy="10" r="9"/></svg>"#
        .write(to: svg, atomically: true, encoding: .utf8)
    try #"{\rtf1\ansi Quick Look}"#.write(to: rtf, atomically: true, encoding: .utf8)

    let controller = PreviewPanelController(persistFrame: false)
    var itemCounts: [Int] = []
    controller.onItemsChange = { itemCounts.append($0) }
    let window = controller.window!
    defer { controller.closePanel(clear: true) }
    let path = root.appendingPathComponent("preview.sock").path
    try makePreviewStaleSocket(at: path)
    let server = PreviewIPCServer(path: path, handler: controller.receive)
    try server.start()
    defer { server.stop() }
    var socketInfo = stat()
    try expect(lstat(path, &socketInfo) == 0 && socketInfo.st_mode & 0o777 == 0o600, "Preview socket is 0600")
    let contender = PreviewIPCServer(path: path, handler: controller.receive)
    try expect((try? contender.start()) == nil, "Second server cannot take a live socket")
    var peers: [Int32] = [-1, -1]
    try expect(socketpair(AF_UNIX, SOCK_STREAM, 0, &peers) == 0, "Create a same-user socket pair")
    try expect(PreviewIPCServer.isSameUser(peers[0]), "Authenticate real socket peer UID")
    try expect(!PreviewIPCServer.isSameUser(peers[0], uid: getuid() &+ 1), "Reject mismatched effective UID")
    peers.forEach { close($0) }

    let image = PreviewFixture.item(picture, caption: "First")
    let second = PreviewFixture.item(markdown)
    let front = NSWorkspace.shared.frontmostApplication?.processIdentifier
    let first = try sendPreview(path, command: "show", items: [image, second])
    try expect(first["ok"] as? Bool == true && first["count"] as? Int == 2, "Show acknowledges 2 files")
    try expect(itemCounts == [2], "Show publishes the new count")
    try expect(first["activeIndex"] as? Int == 1 && first["mode"] as? String == "append", "Default append selects last")
    try expect(window.styleMask.contains(.nonactivatingPanel) && window.hidesOnDeactivate == false,
               "Panel supports accessory mode and remains visible")
    try expect((window.contentView as? NSVisualEffectView)?.material == .popover,
               "Preview panel shares the popover glass material with the status bar panel")
    try expect(uiDescendants(controller.content).compactMap { $0 as? GlassPlate }.contains { $0.radius == GlassRadius.card },
               "Preview panel wraps its canvas in a 14 pt continuous GlassPlate")
    try expect(!window.isKeyWindow && front == NSWorkspace.shared.frontmostApplication?.processIdentifier,
               "Default request preserves the frontmost app and key focus")
    try checkPDFPage(at: pdf, requested: 25, expected: 3, expect: expect)
    try checkPDFPage(at: pdf, requested: 2, expected: 2, expect: expect)

    let updated = PreviewFixture.item(picture, title: "Updated", caption: "New caption")
    let append = try sendPreview(path, command: "show", items: [updated])
    try expect(append["count"] as? Int == 2 && append["activeIndex"] as? Int == 0,
               "Same-path image is updated in place")
    try expect(controller.items[0].caption == "New caption" && controller.renderer is PreviewImageView,
               "Image renderer and updated caption")
    let focused = try sendPreview(path, command: "show", items: [updated], focus: true)
    try expect(focused["ok"] as? Bool == true && window.isVisible, "Focused preview request succeeds and shows the panel")
    try expect(itemCounts == [2], "Updating the same paths leaves the count unchanged")
    controller.content.onRemove?(1)
    try expect(controller.items.count == 1 && itemCounts == [2, 1], "Removing a preview publishes the new count synchronously")
    controller.setPinned(true)
    try expect(window.level == .floating, "Pin floats the panel")
    controller.setPinned(false)
    try expect(window.level == .normal, "Unpin restores normal level")

    for (url, kind) in [(markdown, PreviewKind.markdown), (html, .html), (svg, .html), (rtf, .quickLook)] {
        let replace = try sendPreview(path, command: "show", items: [PreviewFixture.item(url)], mode: "replace")
        try expect(replace["count"] as? Int == 1 && replace["activeIndex"] as? Int == 0, "Replace leaves a single item")
        try expect(PreviewKind(url: url) == kind, "Renderer format classification")
        try expect(kind == .quickLook ? controller.renderer is PreviewQuickLookView : controller.renderer is PreviewWebView,
                   "Supported file reaches the expected renderer")
    }

    let list = try sendPreview(path, command: "list")
    try expect((list["items"] as? [[String: Any]])?.first?["path"] as? String == "note.rtf", "List returns selection")
    let oversized = try sendPreview(path, command: "oversize")
    try expect(oversized["ok"] as? Bool == false && oversized["error"] != nil, "Reject IPC frames larger than 512 KB")
    let hidden = try sendPreview(path, command: "close")
    try expect(hidden["count"] as? Int == 1 && hidden["visible"] as? Bool == false, "Close leaves the list intact")
    try expect(itemCounts == [2, 1], "Replacing one item or hiding the panel keeps the count")
    let cleared = try sendPreview(path, command: "close", clear: true)
    try expect(itemCounts == [2, 1, 0], "Closing and clearing publishes zero")
    controller.closePanel(clear: true)
    try expect(itemCounts == [2, 1, 0], "Clearing an empty list keeps the count")
    try expect(cleared["count"] as? Int == 0 && controller.activeIndex == nil, "Close can clear the list")

    let sessA = try sendPreview(path, command: "show", items: [image, second], mode: "replace",
                                sessionId: "sess-a", sessionLabel: "ferret · Antigravity")
    try expect(sessA["count"] as? Int == 2 && sessA["totalCount"] as? Int == 2
               && sessA["sessionId"] as? String == "sess-a",
               "Session A tracks its own count and identity")
    let sessB = try sendPreview(path, command: "show", items: [PreviewFixture.item(html), PreviewFixture.item(svg)],
                                mode: "replace", sessionId: "sess-b", sessionLabel: "dsh-remote · Codex")
    try expect(sessB["count"] as? Int == 2 && sessB["totalCount"] as? Int == 4
               && controller.sessions.count == 2 && controller.selectedSessionId == "sess-b",
               "Session B replace isolates Session A and focuses Session B")
    // Session scoping is independent of rendering. PDFKit page checks above stay offscreen.
    let sessAReplace = try sendPreview(path, command: "show", items: [image],
                                       mode: "replace", sessionId: "sess-a", sessionLabel: "ferret · Antigravity")
    try expect(sessAReplace["count"] as? Int == 1 && sessAReplace["totalCount"] as? Int == 3,
               "Session A replace updates only Session A while keeping Session B intact")
    let listA = try sendPreview(path, command: "list", sessionId: "sess-a")
    let listB = try sendPreview(path, command: "list", sessionId: "sess-b")
    let listAll = try sendPreview(path, command: "list", sessionId: "sess-a", allSessions: true)
    try expect(listA["count"] as? Int == 1 && listB["count"] as? Int == 2 && listAll["count"] as? Int == 3,
               "Scoped list returns current session while allSessions lists across conversations")
    controller.selectSession(nil)
    try expect(controller.selectedSessionId == nil && controller.items.count == 3,
               "All-sessions view flattens files across conversations")
    controller.selectSession("sess-b")
    try expect(controller.selectedSessionId == "sess-b" && controller.items.count == 2,
               "Selecting a conversation filters the sidebar to that conversation")
    let clearA = try sendPreview(path, command: "close", clear: true, sessionId: "sess-a")
    try expect(clearA["count"] as? Int == 0 && clearA["totalCount"] as? Int == 2
               && controller.sessions.count == 1 && controller.selectedSessionId == "sess-b",
               "Closing with clear=true clears only the calling conversation")
    let clearAll = try sendPreview(path, command: "close", clear: true, sessionId: "sess-a", allSessions: true)
    try expect(clearAll["count"] as? Int == 0 && clearAll["totalCount"] as? Int == 0 && controller.sessions.isEmpty,
               "Closing with allSessions=true clears every conversation")

    let appearance = NSAppearance(named: .aqua)!
    let agentPanel = LiquidGlassFixture.agentPanel(appearance: appearance)
    let row = uiDescendants(agentPanel.content).first { $0.identifier?.rawValue == "agent-dsh" }!
    let toggle = uiDescendants(row).compactMap { $0 as? NSSwitch }.first {
        $0.identifier?.rawValue == "agent-feature-preview"
    }!
    var operation: (String, String, Bool, AgentScope?)?
    agentPanel.content.onApply = { operation = ($0, $1, $2, $3) }
    try expect(toggle.isEnabled && toggle.state == .off, "Global preview switch is available without remote scope selection")
    toggle.state = .on
    _ = toggle.sendAction(toggle.action, to: toggle.target)
    try expect(operation?.0 == "dsh" && operation?.1 == "preview" && operation?.2 == true && operation?.3 == .global,
               "Preview submits through the same Agent apply callback with its own scope")
    let uninstalledRow = uiDescendants(agentPanel.content).first { $0.identifier?.rawValue == "agent-zcode" }!
    let uninstalledPreview = uiDescendants(uninstalledRow).compactMap { $0 as? NSSwitch }.first {
        $0.identifier?.rawValue == "agent-feature-preview"
    }
    try expect(uninstalledPreview == nil || uninstalledPreview?.isHiddenOrHasHiddenAncestor == true,
               "Uninstalled Agent without registration hides the dead preview switch")

    let rendered = PreviewHTML.markdown(try String(contentsOf: markdown, encoding: .utf8))
    try expect(rendered.contains("<h1>Report</h1>") && rendered.contains("<strong>Read</strong>") &&
               rendered.contains("&lt;script&gt;") && rendered.contains("<ul><li>First</li>"),
               "Offline Markdown renders structure and escapes HTML")
    try expect(PreviewWebView.permitsNavigation(URL(string: "about:blank"), mainFrame: true),
               "The local opaque document may load")
    for target in ["https://example.test/file", "http://127.0.0.1/file", "file:///private/test", "ftp://example.test"] {
        try expect(!PreviewWebView.permitsNavigation(URL(string: target), mainFrame: true),
                   "Web navigation denies \(target)")
    }
    try expect(!PreviewWebView.permitsNavigation(URL(string: "about:blank"), mainFrame: false),
               "Preview WebView disallows embedded navigations")
    try expect(PreviewWebView.networkRules.contains("^https?://"), "Subresource block covers HTTP and HTTPS")
    server.stop()
    try expect(!FileManager.default.fileExists(atPath: path), "Shutdown unlinks the socket")
    print("PASS: \(checks) preview checks")
}

private func checkPDFPage(at url: URL, requested: Int, expected: Int,
                          expect: (@autoclosure () -> Bool, String) throws -> Void) throws {
    let renderer = PreviewDocumentView(url: url, page: requested)
    renderer?.frame = NSRect(x: 0, y: 0, width: 500, height: 380)
    renderer?.layoutSubtreeIfNeeded()
    try expect(renderer?.pageNumber == expected && renderer?.pdf.autoScales == true,
               "PDFKit selects the requested page within document bounds")
}

private func makePreviewPDF(at target: URL) throws {
    var bounds = CGRect(x: 0, y: 0, width: 300, height: 340)
    guard let context = CGContext(target as CFURL, mediaBox: &bounds, nil) else {
        throw PreviewTestError("Could not create PDF fixture")
    }
    for _ in 1...3 {
        context.beginPDFPage(nil)
        context.setFillColor(gray: 0.8, alpha: 1)
        context.fill(CGRect(x: 20, y: 280, width: 260, height: 40))
        context.endPDFPage()
    }
    context.closePDF()
}

private func makePreviewStaleSocket(at path: String) throws {
    let descriptor = socket(AF_UNIX, SOCK_STREAM, 0)
    guard descriptor >= 0 else { throw PreviewTestError("Could not create stale socket fixture") }
    defer { close(descriptor) }
    let address = try PreviewIPCServer.address(for: path)
    let result = withUnsafePointer(to: address) {
        $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
            bind(descriptor, $0, socklen_t(PreviewIPCServer.addressLength))
        }
    }
    guard result == 0 else { throw PreviewTestError("Could not bind stale socket fixture") }
}

private func sendPreview(_ path: String, command: String, items: [PreviewItem] = [],
                         mode: String? = nil, focus: Bool? = nil, clear: Bool = false,
                         sessionId: String? = nil, sessionLabel: String? = nil,
                         allSessions: Bool? = nil) throws -> [String: Any] {
    var request: [String: Any] = ["command": command, "clear": clear]
    if !items.isEmpty {
        request["items"] = try JSONSerialization.jsonObject(with: JSONEncoder().encode(items))
    }
    if let mode { request["mode"] = mode }
    if let focus { request["focus"] = focus }
    if let sessionId { request["sessionId"] = sessionId }
    if let sessionLabel { request["sessionLabel"] = sessionLabel }
    if let allSessions { request["allSessions"] = allSessions }
    let data = try JSONSerialization.data(withJSONObject: request)
    let python = """
        import socket, sys
        with socket.socket(socket.AF_UNIX) as connection:
            connection.settimeout(5)
            connection.connect(sys.argv[1])
            request = sys.argv[2].encode() + b"\\n"
            if sys.argv[3] == "oversize":
                request = b"x" * (512 * 1024 + 1)
            connection.sendall(request)
            with connection.makefile("rb") as reader:
                sys.stdout.buffer.write(reader.readline())
        """
    let arguments = ["-Bc", python, path, String(decoding: data, as: UTF8.self), command]
    var result: Result<WorkspaceProcess.Output, Error>?
    WorkspaceClient().perform({ try WorkspaceProcess.run("/usr/bin/python3", arguments, timeout: 8) }) {
        result = $0
    }
    let deadline = Date(timeIntervalSinceNow: 9)
    while result == nil && Date() < deadline {
        RunLoop.current.run(until: Date(timeIntervalSinceNow: 0.01))
    }
    guard let result else { throw PreviewTestError("Preview socket test timed out") }
    let output = try result.get()
    guard output.status == 0,
          let reply = try JSONSerialization.jsonObject(with: output.stdout) as? [String: Any] else {
        throw PreviewTestError("Invalid preview socket reply: " + output.failureMessage)
    }
    return reply
}
