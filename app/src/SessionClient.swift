import Foundation

struct SessionItem: Decodable, Equatable {
    let source: String
    let id: String
    let kind: String
    let title: String
    let cwd: String
    let model: String
    let createdAt: Double?
    let updatedAt: Double?
    let bytes: Int64
    let isActive: Bool
    let activeReason: String?
    let archived: Bool
    let path: String
    let tokensUsed: Int64
    let fileCount: Int
    let crossRootNote: String?
    let workspaceKey: String?
    let childCount: Int

    enum CodingKeys: String, CodingKey {
        case source, id, kind, title, cwd, model, createdAt, updatedAt, bytes, isActive
        case activeReason, archived, path, tokensUsed, fileCount, crossRootNote, workspaceKey, childCount
    }

    init(from decoder: Decoder) throws {
        let box = try decoder.container(keyedBy: CodingKeys.self)
        source = try box.decodeIfPresent(String.self, forKey: .source) ?? ""
        id = try box.decodeIfPresent(String.self, forKey: .id) ?? ""
        kind = try box.decodeIfPresent(String.self, forKey: .kind) ?? "conversation"
        title = try box.decodeIfPresent(String.self, forKey: .title) ?? ""
        cwd = try box.decodeIfPresent(String.self, forKey: .cwd) ?? ""
        model = try box.decodeIfPresent(String.self, forKey: .model) ?? ""
        createdAt = try box.decodeIfPresent(Double.self, forKey: .createdAt)
        updatedAt = try box.decodeIfPresent(Double.self, forKey: .updatedAt)
        bytes = try box.decodeIfPresent(Int64.self, forKey: .bytes) ?? 0
        isActive = try box.decodeIfPresent(Bool.self, forKey: .isActive) ?? false
        activeReason = try box.decodeIfPresent(String.self, forKey: .activeReason)
        archived = try box.decodeIfPresent(Bool.self, forKey: .archived) ?? false
        path = try box.decodeIfPresent(String.self, forKey: .path) ?? ""
        tokensUsed = try box.decodeIfPresent(Int64.self, forKey: .tokensUsed) ?? 0
        fileCount = try box.decodeIfPresent(Int.self, forKey: .fileCount) ?? 0
        crossRootNote = try box.decodeIfPresent(String.self, forKey: .crossRootNote)
        workspaceKey = try box.decodeIfPresent(String.self, forKey: .workspaceKey)
        childCount = try box.decodeIfPresent(Int.self, forKey: .childCount) ?? 0
    }
}

struct SessionSourceSummary: Decodable, Equatable {
    let source: String
    let count: Int
    let bytes: Int64
    let error: String?
    let notes: [String]?
}

struct SessionListResult: Decodable {
    let items: [SessionItem]
    let sources: [SessionSourceSummary]
    let notes: [String]
    let generatedAt: Double?
}

struct SessionFileEntry: Decodable, Equatable {
    let path: String
    let bytes: Int64
    let kind: String
    let fileCount: Int?
    let identity: String?
}

struct SessionRecordEntry: Decodable, Equatable {
    let database: String
    let table: String
    let count: Int
    let description: String
}

struct SessionPreservedEntry: Decodable, Equatable {
    let path: String
    let reason: String
}

struct SessionNativeInfo: Decodable, Equatable {
    let available: Bool
    let binary: String?
    let command: String?
    let note: String?
    let ok: Bool?
    let matched: [String]?
    let error: String?
}

struct SessionResidual: Decodable, Equatable {
    let path: String
    let reason: String
}

struct SessionInspectResult: Decodable {
    let source: String
    let id: String
    let item: SessionItem
    let files: [SessionFileEntry]
    let records: [SessionRecordEntry]
    let preview: [String]
    let preserved: [SessionPreservedEntry]
    let native: SessionNativeInfo?
    let canDelete: Bool
    let blockedReason: String?
    let totalBytes: Int64
    let children: [String]?
    let identityChanges: [String]?

    var identity: [String: String] {
        var map: [String: String] = [:]
        for file in files where file.identity != nil {
            map[file.path] = file.identity
        }
        return map
    }
}

struct SessionDeleteRequest: Encodable, Equatable {
    let source: String
    let id: String
    let identity: [String: String]
    let includeArtifacts: Bool
    let expectedNativeMatched: [String]?

    init(source: String, id: String, identity: [String: String],
         includeArtifacts: Bool, expectedNativeMatched: [String]? = nil) {
        self.source = source
        self.id = id
        self.identity = identity
        self.includeArtifacts = includeArtifacts
        self.expectedNativeMatched = expectedNativeMatched
    }
}

struct SessionDeleteItemResult: Decodable {
    let source: String
    let id: String
    let status: String
    let removedPaths: [String]
    let prunedRecords: [String]
    let residuals: [SessionResidual]
    let preservedNotes: [String]
    let freedBytes: Int64
    let error: String?
    let detail: String

    var label: String { SessionFormat.status(status) }
}

struct SessionBatchSummary: Decodable, Equatable {
    let total: Int
    let deleted: Int
    let partial: Int
    let blocked: Int
    let failed: Int
    let freedBytes: Int64
}

struct SessionDeleteBatchResult: Decodable {
    let items: [SessionDeleteItemResult]
    let summary: SessionBatchSummary
}

extension SessionBatchSummary {
    func adding(_ other: SessionBatchSummary) -> SessionBatchSummary {
        SessionBatchSummary(total: total + other.total, deleted: deleted + other.deleted,
                            partial: partial + other.partial, blocked: blocked + other.blocked,
                            failed: failed + other.failed,
                            freedBytes: freedBytes + other.freedBytes)
    }
}

enum SessionFormat {
    static func bytes(_ count: Int64) -> String {
        count <= 0 ? "0 B" : ByteCountFormatter.string(fromByteCount: count, countStyle: .file)
    }

    static func date(_ seconds: Double?) -> String {
        guard let seconds, seconds > 0 else { return "—" }
        let formatter = DateFormatter()
        formatter.dateFormat = "MM-dd HH:mm"
        return formatter.string(from: Date(timeIntervalSince1970: seconds))
    }

    static func status(_ raw: String) -> String {
        switch raw {
        case "deleted": return "已清理"
        case "partial": return "部分残留"
        case "blocked": return "已阻止"
        case "failed": return "失败"
        default: return raw
        }
    }

    static func source(_ raw: String) -> String {
        switch raw {
        case "codex": return "Codex"
        case "agy-cli": return "AGY CLI"
        case "agy-desktop": return "AGY 桌面"
        case "dsh": return "DSH"
        default: return raw
        }
    }

    static func summary(_ items: [SessionItem]) -> String {
        let active = items.filter(\.isActive).count
        let size = items.reduce(Int64(0)) { $0 + $1.bytes }
        return "\(items.count) 个会话 · 可清理 \(items.count - active) · 共 \(bytes(size))"
    }
}

enum SessionFilter {
    static func apply(_ items: [SessionItem], source: String, query: String) -> [SessionItem] {
        let needle = query.trimmingCharacters(in: .whitespacesAndNewlines)
        return items.filter { item in
            let sourceOK: Bool
            switch source {
            case "codex": sourceOK = item.source == "codex"
            case "agy": sourceOK = item.source == "agy-cli" || item.source == "agy-desktop"
            case "dsh": sourceOK = item.source == "dsh"
            default: sourceOK = true
            }
            guard sourceOK else { return false }
            guard !needle.isEmpty else { return true }
            return [item.title, item.cwd, item.model, item.id, item.activeReason ?? ""]
                .contains { $0.localizedCaseInsensitiveContains(needle) }
        }
    }

    static func key(_ item: SessionItem) -> String {
        item.source + "|" + item.id
    }
}

func sessionCLIScriptPath() -> String {
    let relative = "session_manager/cli.py"
    if let resource = Bundle.main.resourcePath {
        let bundled = resource + "/" + relative
        if FileManager.default.fileExists(atPath: bundled) { return bundled }
    }
    return ROOT + "/scripts/" + relative
}

struct SessionClient {
    func perform<Value>(_ work: @escaping () throws -> Value,
                        completion: @escaping (Result<Value, Error>) -> Void) {
        DispatchQueue.global(qos: .userInitiated).async {
            let result = Result(catching: work)
            DispatchQueue.main.async { completion(result) }
        }
    }

    func request<Value: Decodable>(_ type: Value.Type, _ arguments: [String],
                                   timeout: TimeInterval = 120,
                                   completion: @escaping (Result<Value, Error>) -> Void) {
        perform({ try run(type, arguments, timeout: timeout) }, completion: completion)
    }

    func run<Value: Decodable>(_ type: Value.Type, _ arguments: [String],
                               timeout: TimeInterval = 120) throws -> Value {
        let output = try WorkspaceProcess.run(
            "/usr/bin/python3", ["-B", sessionCLIScriptPath()] + arguments, timeout: timeout)
        return try Self.decode(type, output: output)
    }

    func list(completion: @escaping (Result<SessionListResult, Error>) -> Void) {
        request(SessionListResult.self, ["list"], timeout: 90, completion: completion)
    }

    func inspect(source: String, id: String, identity: [String: String]? = nil,
                 allowMissing: Bool = false,
                 completion: @escaping (Result<SessionInspectResult, Error>) -> Void) {
        var arguments = ["inspect", "--source", source, "--id", id]
        if allowMissing {
            arguments.append("--allow-missing")
        }
        if let identity, !identity.isEmpty,
           let data = try? JSONEncoder().encode(identity) {
            arguments += ["--identity-json", String(decoding: data, as: UTF8.self)]
        }
        request(SessionInspectResult.self, arguments, timeout: 90, completion: completion)
    }

    static func chunked<Value>(_ values: [Value], limit: Int = 50) -> [[Value]] {
        guard limit > 0, !values.isEmpty else { return [] }
        return stride(from: 0, to: values.count, by: limit).map {
            Array(values[$0..<min($0 + limit, values.count)])
        }
    }

    func delete(_ requests: [SessionDeleteRequest], includeArtifacts: Bool,
                completion: @escaping (Result<SessionDeleteBatchResult, Error>) -> Void) {
        let groups = Self.chunked(requests)
        perform({
            var items: [SessionDeleteItemResult] = []
            var summary = SessionBatchSummary(total: 0, deleted: 0, partial: 0,
                                              blocked: 0, failed: 0, freedBytes: 0)
            for group in groups {
                do {
                    let data = try JSONEncoder().encode(group)
                    let json = String(decoding: data, as: UTF8.self)
                    let batch = try self.run(
                        SessionDeleteBatchResult.self,
                        ["delete", "--items-json", json, "--include-artifacts",
                         includeArtifacts ? "true" : "false"], timeout: 300)
                    items.append(contentsOf: batch.items)
                    summary = summary.adding(batch.summary)
                } catch {
                    items.append(contentsOf: group.map {
                        SessionDeleteItemResult(
                            source: $0.source, id: $0.id, status: "failed",
                            removedPaths: [], prunedRecords: [], residuals: [],
                            preservedNotes: [], freedBytes: 0,
                            error: error.localizedDescription, detail: "")
                    })
                    summary = summary.adding(SessionBatchSummary(
                        total: group.count, deleted: 0, partial: 0, blocked: 0,
                        failed: group.count, freedBytes: 0))
                }
            }
            return SessionDeleteBatchResult(items: items, summary: summary)
        }, completion: completion)
    }

    static func decode<Value: Decodable>(_ type: Value.Type,
                                         output: WorkspaceProcess.Output) throws -> Value {
        let decoder = JSONDecoder()
        if output.status == 0 {
            do { return try decoder.decode(type, from: output.stdout) }
            catch { throw SessionFailure(message: "无法读取会话 CLI 返回的 JSON：\(error.localizedDescription)") }
        }
        if let reply = try? decoder.decode(SessionErrorReply.self, from: output.stdout) {
            throw SessionFailure(message: reply.error)
        }
        throw SessionFailure(message: output.failureMessage)
    }

    private struct SessionErrorReply: Decodable {
        let error: String
    }
}

struct SessionFailure: LocalizedError {
    let message: String
    var errorDescription: String? { message }
}

enum SessionDetailText {
    static func render(_ inspect: SessionInspectResult) -> String {
        let item = inspect.item
        var lines: [String] = []
        lines.append("会话：" + item.title)
        lines.append("来源：\(SessionFormat.source(item.source))    ID：\(item.id)")
        lines.append("目录：" + (item.cwd.isEmpty ? "—" : item.cwd))
        lines.append("模型：\(item.model.isEmpty ? "—" : item.model)    "
                     + "创建：\(SessionFormat.date(item.createdAt))    "
                     + "更新：\(SessionFormat.date(item.updatedAt))")
        lines.append("体积：\(SessionFormat.bytes(inspect.totalBytes))    "
                     + "文件：\(inspect.files.count)    索引项：\(inspect.records.count)    "
                     + "Token：\(item.tokensUsed)")
        if item.isActive {
            lines.append("状态：运行中 · " + (item.activeReason ?? "检测到活跃占用"))
        } else if !inspect.canDelete {
            lines.append("状态：暂不可清理 · " + (inspect.blockedReason ?? "占用未知"))
        } else {
            lines.append("状态：可清理")
        }
        if let note = item.crossRootNote, !note.isEmpty {
            lines.append("归属：" + note)
        }
        lines.append("")
        lines.append("── 对话预览 ──")
        lines.append(contentsOf: inspect.preview.isEmpty ? ["（暂无可用预览）"] : inspect.preview)
        lines.append("")
        lines.append("── 待清理文件（\(inspect.files.count)）──")
        if inspect.files.isEmpty {
            lines.append("（无独立文件，仅清理索引记录）")
        }
        for file in inspect.files {
            lines.append("[\(file.kind)] \(file.path)  (\(SessionFormat.bytes(file.bytes)) · "
                         + "\(file.fileCount ?? 0) 个文件)")
            if let identity = file.identity {
                lines.append("    dev:ino \(identity)")
            }
        }
        lines.append("")
        lines.append("── 索引记录（\(inspect.records.count)）──")
        if inspect.records.isEmpty {
            lines.append("（无）")
        }
        for record in inspect.records {
            lines.append("\(record.database) · \(record.table): \(record.count)  \(record.description)")
        }
        if let children = inspect.children, !children.isEmpty {
            lines.append("")
            lines.append("── 关联子会话 ──")
            lines.append(contentsOf: children)
        }
        lines.append("")
        lines.append("── 有意保留 ──")
        for entry in inspect.preserved {
            lines.append("\(entry.path) — \(entry.reason)")
        }
        if let native = inspect.native {
            lines.append("")
            lines.append("── 原生能力 ──")
            if let binary = native.binary {
                lines.append("可执行：\(binary)")
            }
            if let command = native.command, !command.isEmpty {
                lines.append("命令：\(command)")
            }
            if let note = native.note, !note.isEmpty {
                lines.append(note)
            }
            if native.available == false && native.note == nil {
                lines.append("原生清理不可用，将按受控流程处理")
            }
        }
        return lines.joined(separator: "\n")
    }
}
