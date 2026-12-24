import AppKit
import WebKit

final class PreviewWebView: NSView, PreviewRenderer, WKNavigationDelegate {
    let webView: WKWebView
    var view: NSView { self }
    var supportsZoom: Bool { webView.superview != nil }
    var detail: String? {
        guard webView.superview != nil, abs(webView.magnification - 1) >= 0.005 else { return nil }
        return "\(Int((webView.magnification * 100).rounded()))%"
    }
    var detailChanged: (() -> Void)?
    private(set) var supportsAnnotation = false
    private let item: PreviewItem
    private var magnificationObserver: NSKeyValueObservation?

    init(item: PreviewItem, kind: PreviewKind) {
        self.item = item
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = .nonPersistent()
        configuration.defaultWebpagePreferences.allowsContentJavaScript = false
        configuration.preferences.javaScriptCanOpenWindowsAutomatically = false
        configuration.preferences.isFraudulentWebsiteWarningEnabled = false
        configuration.mediaTypesRequiringUserActionForPlayback = .all
        webView = WKWebView(frame: .zero, configuration: configuration)
        super.init(frame: .zero)
        webView.allowsMagnification = true
        webView.navigationDelegate = self
        magnificationObserver = webView.observe(\.magnification, options: [.new]) { [weak self] _, _ in
            self?.detailChanged?()
        }
        pinView(webView, in: self, horizontal: 0, vertical: 0)
        load(kind: kind)
    }

    required init?(coder: NSCoder) { fatalError() }

    override var mouseDownCanMoveWindow: Bool { false }

    func zoom(_ action: PreviewZoom) {
        guard webView.superview != nil else { return }
        let target: CGFloat
        switch action {
        case .out: target = webView.magnification / 1.25
        case .zoomIn: target = webView.magnification * 1.25
        case .fit, .actual: target = 1.0
        }
        setWebMagnification(target, centeredAt: NSPoint(x: webView.bounds.midX, y: webView.bounds.midY))
    }

    func setWebMagnification(_ value: CGFloat, centeredAt point: NSPoint) {
        let clamped = max(0.25, min(5.0, value))
        webView.setMagnification(clamped, centeredAt: point)
        detailChanged?()
    }

    func magnify(by magnification: CGFloat, at pointInSelf: NSPoint) {
        guard webView.superview != nil else { return }
        setWebMagnification(webView.magnification * exp(magnification),
                            centeredAt: webView.convert(pointInSelf, from: self))
    }

    func toggleSmartZoom(at pointInSelf: NSPoint) {
        guard webView.superview != nil else { return }
        let target: CGFloat = abs(webView.magnification - 1.0) <= 0.05 ? 1.6 : 1.0
        setWebMagnification(target, centeredAt: webView.convert(pointInSelf, from: self))
    }

    static let networkRules = #"[{"trigger":{"url-filter":"^https?://"},"action":{"type":"block"}}]"#
    private static var rules: WKContentRuleList?

    private func load(kind: PreviewKind) {
        if let rules = Self.rules {
            read(kind: kind, gatedBy: rules)
            return
        }
        WKContentRuleListStore.default().compileContentRuleList(
            forIdentifier: "ferret-preview-no-network-v1", encodedContentRuleList: Self.networkRules
        ) { [weak self] rules, _ in
            DispatchQueue.main.async {
                guard let self else { return }
                guard let rules else { self.fallback(); return }
                Self.rules = rules
                self.read(kind: kind, gatedBy: rules)
            }
        }
    }

    private func read(kind: PreviewKind, gatedBy rules: WKContentRuleList) {
        webView.configuration.userContentController.add(rules)
        let url = item.url
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            let html = (try? Data(contentsOf: url)).map { data in
                PreviewHTML.document(String(decoding: data, as: UTF8.self), kind: kind)
            }
            DispatchQueue.main.async {
                guard let self else { return }
                guard let html else { self.fallback(); return }
                self.webView.loadHTMLString(html, baseURL: nil)
            }
        }
    }

    static func permitsNavigation(_ url: URL?, mainFrame: Bool) -> Bool {
        // The initial document has an opaque origin. Local subresources and
        // sibling files have no base URL or filesystem read grant.
        mainFrame && url?.absoluteString == "about:blank"
    }

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        decisionHandler(Self.permitsNavigation(action.request.url, mainFrame: action.targetFrame?.isMainFrame == true)
                        ? .allow : .cancel)
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        if (error as NSError).code != NSURLErrorCancelled { fallback() }
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        supportsAnnotation = true
        detailChanged?()
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        if (error as NSError).code != NSURLErrorCancelled { fallback() }
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) { fallback() }

    func annotationSnapshot(_ completion: @escaping (CGImage?) -> Void) {
        guard supportsAnnotation, !webView.bounds.isEmpty else { completion(nil); return }
        let configuration = WKSnapshotConfiguration()
        configuration.rect = webView.bounds
        webView.takeSnapshot(with: configuration) { image, _ in
            completion(image?.cgImage(forProposedRect: nil, context: nil, hints: nil))
        }
    }

    private func fallback() {
        guard webView.superview != nil else { return }
        webView.removeFromSuperview()
        supportsAnnotation = false
        pinView(PreviewFileCard(item: item), in: self, horizontal: 0, vertical: 0)
        detailChanged?()
    }
}

enum PreviewHTML {
    private static let head = """
        <!doctype html><meta charset="utf-8">
        <meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src data:; font-src data:; media-src data:; form-action 'none'; base-uri 'none'">
        <meta name="viewport" content="width=device-width, initial-scale=1">
        <meta name="color-scheme" content="light dark">
        <style>
        :root { color-scheme: light dark; font-family: -apple-system, system-ui, sans-serif }
        body { box-sizing: border-box; margin: 0; padding: 2rem; overflow-wrap: anywhere }
        article { max-width: 52rem; margin: 0 auto; line-height: 1.6 }
        pre { font: 0.88rem ui-monospace, monospace; white-space: pre-wrap }
        code { font-family: ui-monospace, monospace }
        h1, h2, h3 { line-height: 1.2 }
        blockquote { margin-inline: 0; border-inline-start: 3px solid GrayText; padding-inline-start: 1rem }
        svg { max-width: 100%; height: auto }
        </style>
        """

    static func document(_ source: String, kind: PreviewKind) -> String {
        switch kind {
        case .html: return head + source
        case .markdown: return head + "<article>" + markdown(source) + "</article>"
        default: return head + "<pre>" + escape(source) + "</pre>"
        }
    }

    private static func escape(_ text: String) -> String {
        text.replacingOccurrences(of: "&", with: "&amp;")
            .replacingOccurrences(of: "<", with: "&lt;")
            .replacingOccurrences(of: ">", with: "&gt;")
    }

    private static let inlinePattern = try! NSRegularExpression(
        pattern: #"(`[^`]+`)|(\*\*[^*]+\*\*)|(\*[^*]+\*)"#)

    private static func inline(_ text: String) -> String {
        let escaped = escape(text)
        guard escaped.utf8.count <= 8192 else { return escaped }
        let result = NSMutableString(string: escaped)
        let matches = inlinePattern.matches(in: escaped, range: NSRange(location: 0, length: result.length))
        for match in matches.reversed() {
            let raw = result.substring(with: match.range)
            let tag: String
            let trim: Int
            if match.range(at: 1).location != NSNotFound { tag = "code"; trim = 1 }
            else if match.range(at: 2).location != NSNotFound { tag = "strong"; trim = 2 }
            else { tag = "em"; trim = 1 }
            result.replaceCharacters(in: match.range, with: "<\(tag)>\(raw.dropFirst(trim).dropLast(trim))</\(tag)>")
        }
        return String(result)
    }

    static func markdown(_ source: String) -> String {
        var output = ""
        var paragraph = false
        var list: String?
        var fence: Character?
        func closeBlock() {
            if paragraph { output += "</p>"; paragraph = false }
            if let tag = list { output += "</\(tag)>"; list = nil }
        }
        for raw in source.split(omittingEmptySubsequences: false, whereSeparator: \.isNewline) {
            let line = raw.trimmingCharacters(in: .whitespaces)
            if let open = fence {
                if line.count >= 3, line.allSatisfy({ $0 == open }) {
                    fence = nil
                    output += "</code></pre>"
                } else {
                    output += escape(String(raw)) + "\n"
                }
                continue
            }
            let hashes = line.prefix { $0 == "#" }.count
            let digits = line.prefix(while: \.isNumber).count
            let unordered = ["- ", "* ", "+ "].contains { line.hasPrefix($0) }
            let ordered = digits > 0 && line.dropFirst(digits).hasPrefix(". ")
            if line.hasPrefix("```") || line.hasPrefix("~~~") {
                closeBlock()
                fence = line.first
                output += "<pre><code>"
            } else if line.isEmpty {
                closeBlock()
            } else if (1...6).contains(hashes), line.dropFirst(hashes).first == " " {
                closeBlock()
                output += "<h\(hashes)>\(inline(String(line.dropFirst(hashes + 1))))</h\(hashes)>"
            } else if line == "---" || line == "***" {
                closeBlock()
                output += "<hr>"
            } else if unordered || ordered {
                let tag = ordered ? "ol" : "ul"
                if list != tag { closeBlock(); list = tag; output += "<\(tag)>" }
                output += "<li>\(inline(String(line.dropFirst(ordered ? digits + 2 : 2))))</li>"
            } else if line.hasPrefix("> ") {
                closeBlock()
                output += "<blockquote>\(inline(String(line.dropFirst(2))))</blockquote>"
            } else {
                if !paragraph { closeBlock(); output += "<p>"; paragraph = true }
                else { output += " " }
                output += inline(line)
            }
        }
        closeBlock()
        if fence != nil { output += "</code></pre>" }
        return output
    }
}
