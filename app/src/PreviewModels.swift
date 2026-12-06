import AppKit

enum PreviewSource: String, Codable {
    case local, cache, remote

    var label: String {
        switch self {
        case .local: "本机"
        case .cache: "缓存"
        case .remote: "远端"
        }
    }
}

enum PreviewMode: String, Decodable { case append, replace }

struct PreviewItem: Codable {
    let localPath: String
    let path: String
    let source: PreviewSource
    let title: String
    let caption: String?
    let page: Int?
    let workspace: String?
    let remotePath: String?
    var sessionId: String?
    var sessionLabel: String?

    init(localPath: String, path: String, source: PreviewSource, title: String,
         caption: String?, page: Int?, workspace: String?, remotePath: String?,
         sessionId: String? = nil, sessionLabel: String? = nil) {
        self.localPath = localPath
        self.path = path
        self.source = source
        self.title = title
        self.caption = caption
        self.page = page
        self.workspace = workspace
        self.remotePath = remotePath
        self.sessionId = sessionId
        self.sessionLabel = sessionLabel
    }

    var url: URL { URL(fileURLWithPath: localPath) }
    var remoteLocation: (mirror: String, path: String)? {
        guard source != .local, let workspace, let remotePath else { return nil }
        return (workspace, remotePath)
    }

    var bytes: Int64? {
        guard localPath.hasPrefix("/"), !localPath.utf8.contains(0) else { return nil }
        var info = stat()
        guard lstat(localPath, &info) == 0, info.st_mode & S_IFMT == S_IFREG else { return nil }
        let kind = PreviewKind(url: url)
        let limit: Int64 = kind == .pdf || kind == .quickLook ? 100 : 25
        return info.st_size <= limit * 1024 * 1024 ? info.st_size : nil
    }
}

struct PreviewSession {
    static let defaultId = "default"
    static let defaultLabel = "默认预览"

    let id: String
    var label: String
    var items: [PreviewItem]
    var activeIndex: Int?
}

struct PreviewSessionSummary: Encodable {
    let id: String
    let label: String
    let count: Int
    let active: Bool
}

struct PreviewRequest: Decodable {
    enum Command: String, Decodable { case show, list, close }
    let command: Command
    let items: [PreviewItem]?
    let mode: PreviewMode?
    let focus: Bool?
    let clear: Bool?
    let sessionId: String?
    let sessionLabel: String?
    let allSessions: Bool?
}

struct PreviewReply: Encodable {
    struct Issue: Encodable {
        let code: String
        let message: String
    }

    let ok: Bool
    var mode: String? = nil
    var count: Int? = nil
    var totalCount: Int? = nil
    var activeIndex: Int? = nil
    var sessionId: String? = nil
    var sessionLabel: String? = nil
    var sessions: [PreviewSessionSummary]? = nil
    var items: [PreviewItem]? = nil
    var shown: [PreviewItem]? = nil
    var visible: Bool? = nil
    var error: Issue? = nil

    static func failure(_ code: String, _ message: String) -> Self {
        Self(ok: false, error: Issue(code: code, message: message))
    }

    func encode(to encoder: Encoder) throws {
        var values = encoder.container(keyedBy: CodingKeys.self)
        try values.encode(ok, forKey: .ok)
        try values.encodeIfPresent(mode, forKey: .mode)
        try values.encodeIfPresent(count, forKey: .count)
        try values.encodeIfPresent(totalCount, forKey: .totalCount)
        if count != nil { try values.encode(activeIndex, forKey: .activeIndex) }
        try values.encodeIfPresent(sessionId, forKey: .sessionId)
        try values.encodeIfPresent(sessionLabel, forKey: .sessionLabel)
        try values.encodeIfPresent(sessions, forKey: .sessions)
        try values.encodeIfPresent(items, forKey: .items)
        try values.encodeIfPresent(shown, forKey: .shown)
        try values.encodeIfPresent(visible, forKey: .visible)
        try values.encodeIfPresent(error, forKey: .error)
    }

    private enum CodingKeys: String, CodingKey {
        case ok, mode, count, totalCount, activeIndex, sessionId, sessionLabel, sessions, items, shown, visible, error
    }

    var encoded: Data {
        (try? JSONEncoder().encode(self)) ?? Data(#"{"ok":false,"error":{"code":"ENCODING_FAILED","message":"Preview reply failed"}}"#.utf8)
    }
}

enum PreviewKind: Equatable {
    case image, pdf, html, markdown, text, quickLook

    init(url: URL) {
        switch url.pathExtension.lowercased() {
        case "png", "jpg", "jpeg", "webp", "gif", "tif", "tiff", "bmp", "heic", "icns": self = .image
        case "pdf": self = .pdf
        case "html", "htm", "svg": self = .html
        case "md", "markdown": self = .markdown
        case "txt", "text", "log", "json", "jsonl", "yaml", "yml", "csv", "tsv", "toml", "xml", "ini",
             "cfg", "conf", "py", "rb", "pl", "php", "js", "jsx", "ts", "tsx", "css", "scss", "swift",
             "go", "rs", "java", "kt", "c", "h", "cpp", "hpp", "cs", "sh", "bash", "zsh", "fish", "r",
             "sql", "lua", "m", "mm", "diff", "patch", "tex", "rst": self = .text
        default: self = .quickLook
        }
    }
}

enum PreviewZoom { case out, zoomIn, fit, actual }

protocol PreviewRenderer: AnyObject {
    var view: NSView { get }
    var supportsZoom: Bool { get }
    var detail: String? { get }
    var detailChanged: (() -> Void)? { get set }
    func zoom(_ action: PreviewZoom)
}

extension PreviewRenderer {
    var supportsZoom: Bool { false }
    func zoom(_ action: PreviewZoom) {}
}
