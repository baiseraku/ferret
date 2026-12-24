import Foundation
import Darwin

struct RemoteDirEntry: Decodable {
    let name: String
    let type: String
    let size: Int64?
    let mtime: Double?
}

struct MirrorStats: Decodable {
    let mirrorPath: String
    let exists: Bool
    let logicalBytes: Int64
    let allocatedBytes: Int64
    let cacheBytes: Int64
    let cacheFileCount: Int
    let metaBytes: Int64
    let totalFileCount: Int
}

struct BusyProcess: Decodable {
    let pid: Int
    let command: String
}

struct WorkspaceBusyResult: Decodable {
    let processes: [BusyProcess]
    let detail: String?
    let bindingIssue: AgentDetail?
}

struct WorkspaceOperationResult: Decodable {
    let mirrorPath: String
    let freedBytes: Int64?
    let docsError: String?
    let agentSync: AgentLifecycleReply?
    let agentDetach: AgentLifecycleReply?
}

struct WorkspaceCreateResult: Decodable {
    let reused: Bool?
    let id: String
    let name: String
    let serverName: String
    let probeHost: String
    let remotePath: String
    let mirrorPath: String
    let sandbox: String
    let createdAt: String
    let docsError: String?
    let agentSync: AgentLifecycleReply?

    var workspace: RemoteWorkspace {
        RemoteWorkspace(id: id, name: name, serverName: serverName, probeHost: probeHost,
                        remotePath: remotePath, localPath: mirrorPath, sandbox: sandbox, createdAt: createdAt)
    }
}

enum WorkspaceSizeFormatting {
    static func bytes(_ count: Int64) -> String {
        count == 0 ? "0 B" : ByteCountFormatter.string(fromByteCount: count, countStyle: .file)
    }

    static func cache(_ stats: MirrorStats) -> String {
        if !stats.exists { return "本地目录已缺失" }
        if stats.cacheFileCount == 0 { return "无缓存" }
        return "缓存 \(bytes(stats.cacheBytes)) · \(stats.cacheFileCount) 个文件"
    }

    static func total(_ stats: [MirrorStats]) -> String {
        let mirrors = stats.filter(\.exists)
        let size = mirrors.reduce(Int64(0)) { $0 + $1.logicalBytes }
        return "共 \(mirrors.count) 个镜像 · 总占用 \(bytes(size))"
    }
}

func workspaceCLIScriptPath() -> String {
    let relativePath = "remote_mcp/workspace_cli.py"
    if let resource = Bundle.main.resourcePath {
        let bundled = resource + "/" + relativePath
        if FileManager.default.fileExists(atPath: bundled) { return bundled }
    }
    return ROOT + "/scripts/" + relativePath
}

struct WorkspaceFailure: LocalizedError {
    var code: String? = nil
    let message: String
    var errorDescription: String? { message }
}

struct WorkspaceClient {
    func perform<Response>(_ work: @escaping () throws -> Response,
                           completion: @escaping (Result<Response, Error>) -> Void) {
        DispatchQueue.global(qos: .userInitiated).async {
            let result = Result(catching: work)
            DispatchQueue.main.async { completion(result) }
        }
    }

    func request<Response: Decodable>(_ type: Response.Type, _ arguments: [String], timeout: TimeInterval = 120,
                                      completion: @escaping (Result<Response, Error>) -> Void) {
        perform({ try run(type, arguments, timeout: timeout) }, completion: completion)
    }

    // 同步入口只在后台操作中使用，以便一次操作调用多个 CLI 命令。
    func run<Response: Decodable>(_ type: Response.Type, _ arguments: [String],
                                  timeout: TimeInterval = 120) throws -> Response {
        try runPython(type, [workspaceCLIScriptPath()] + arguments, timeout: timeout)
    }

    func stats(_ paths: [String]) throws -> [MirrorStats] {
        guard !paths.isEmpty else { return [] }
        let encoded = String(decoding: try JSONEncoder().encode(paths), as: UTF8.self)
        return try run([MirrorStats].self, ["stats-all", "--mirrors-json", encoded])
    }

    func resolveRemoteHome(probeHost: String, completion: @escaping (String) -> Void) {
        perform({
            let output = try WorkspaceProcess.run("/usr/bin/ssh", [
                "-o", "BatchMode=yes", "-o", "ConnectTimeout=8",
                "-o", "ClearAllForwardings=yes", "-o", "ControlMaster=no", "-o", "ControlPath=none",
                "--", probeHost, #"printf %s "$HOME""#,
            ], timeout: 12)
            let home = String(decoding: output.stdout, as: UTF8.self)
            guard output.status == 0, home.hasPrefix("/"), !home.unicodeScalars.contains(where: { $0.value < 32 })
            else { return "/" }
            return home
        }, completion: { completion((try? $0.get()) ?? "/") })
    }

    func openRemoteTerminal(_ workspace: RemoteWorkspace) throws {
        let remoteCommand = "cd \(Self.shellArgument(workspace.remotePath)) && exec ${SHELL:-/bin/bash} -l"
        let command = "/usr/bin/ssh -t -o ClearAllForwardings=yes -o ControlMaster=no -o ControlPath=none -- "
            + "\(Self.shellArgument(workspace.probeHost)) \(Self.shellArgument(remoteCommand))"
        let script = """
        on run argv
            tell application "Terminal"
                activate
                do script (item 1 of argv)
            end tell
        end run
        """
        let output = try WorkspaceProcess.run("/usr/bin/osascript", ["-e", script, command], timeout: 60)
        guard output.status == 0 else { throw WorkspaceFailure(message: output.failureMessage) }
    }

    static func shellArgument(_ value: String) -> String {
        "'" + value.replacingOccurrences(of: "'", with: "'\\''") + "'"
    }

    func mirrorPathExists(_ path: String) throws -> Bool {
        var info = stat()
        if lstat(path, &info) == 0 { return true }
        if errno == ENOENT { return false }
        throw POSIXError(POSIXErrorCode(rawValue: errno) ?? .EIO)
    }

    private func runPython<Response: Decodable>(_ type: Response.Type, _ args: [String],
                                               timeout: TimeInterval) throws -> Response {
        let output = try WorkspaceProcess.run("/usr/bin/python3", ["-B"] + args, timeout: timeout)
        return try Self.decode(type, output: output)
    }

    static func decode<Response: Decodable>(_ type: Response.Type, output: WorkspaceProcess.Output) throws -> Response {
        let decoder = JSONDecoder()
        if output.status == 0 {
            do { return try decoder.decode(type, from: output.stdout) }
            catch { throw WorkspaceFailure(message: "无法读取工作区 CLI 返回的 JSON：\(error.localizedDescription)") }
        }
        if Response.self == AgentStatusReply.self, let report = try? decoder.decode(type, from: output.stdout) {
            return report
        }
        if let reply = try? decoder.decode(WorkspaceErrorReply.self, from: output.stdout) {
            throw WorkspaceFailure(code: reply.code, message: reply.message)
        }
        throw WorkspaceFailure(message: output.failureMessage)
    }

    private struct WorkspaceErrorReply: Decodable {
        let code: String?
        let message: String

        private enum CodingKeys: String, CodingKey { case error, agentDetach }

        init(from decoder: Decoder) throws {
            let container = try decoder.container(keyedBy: CodingKeys.self)
            code = try? container.decode(AgentDetail.self, forKey: .error).code
            let base: String
            if let text = try? container.decode(String.self, forKey: .error) {
                base = text
            } else {
                base = try container.decode(AgentDetail.self, forKey: .error).message
            }
            let detach = try? container.decodeIfPresent(AgentLifecycleReply.self, forKey: .agentDetach)
            message = ([base] + (detach?.issues ?? [])).joined(separator: " · ")
        }
    }
}

enum WorkspaceProcess {
    struct Output {
        let status: Int32
        let stdout: Data
        let stderr: Data

        var failureMessage: String {
            for stream in [stderr, stdout] {
                let text = String(decoding: stream, as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines)
                if !text.isEmpty { return text }
            }
            return "命令退出，状态码 \(status)。"
        }
    }

    static func run(_ executable: String, _ arguments: [String], timeout: TimeInterval, input: Data? = nil) throws -> Output {
        let process = Process()
        process.executableURL = URL(fileURLWithPath: executable)
        process.arguments = arguments
        let writer = input.map { _ in Pipe() }
        if let writer { process.standardInput = writer }
        else { process.standardInput = FileHandle.nullDevice }
        let stdout = Pipe()
        let stderr = Pipe()
        process.standardOutput = stdout
        process.standardError = stderr

        let out = stdout.fileHandleForReading
        let err = stderr.fileHandleForReading
        defer {
            for handle in [out, err, stdout.fileHandleForWriting, stderr.fileHandleForWriting] {
                try? handle.close()
            }
        }
        for handle in [out, err] {
            let flags = fcntl(handle.fileDescriptor, F_GETFL)
            guard flags >= 0, fcntl(handle.fileDescriptor, F_SETFL, flags | O_NONBLOCK) == 0 else {
                throw POSIXError(POSIXErrorCode(rawValue: errno) ?? .EIO)
            }
        }
        try process.run()
        if let writer, let input {
            DispatchQueue.global(qos: .utility).async {
                defer { try? writer.fileHandleForWriting.close() }
                try? writer.fileHandleForWriting.write(contentsOf: input)
            }
        }
        try? stdout.fileHandleForWriting.close()
        try? stderr.fileHandleForWriting.close()
        var output = Data()
        var errors = Data()
        var buffer = [UInt8](repeating: 0, count: 65_536)

        func drain(_ handle: FileHandle, into data: inout Data) throws -> Int {
            let count = read(handle.fileDescriptor, &buffer, buffer.count)
            if count > 0 { data.append(buffer, count: count) }
            if count < 0 && errno != EAGAIN && errno != EWOULDBLOCK && errno != EINTR {
                throw POSIXError(POSIXErrorCode(rawValue: errno) ?? .EIO)
            }
            return max(0, count)
        }

        defer {
            if process.isRunning {
                let pid = process.processIdentifier
                // 只终止由本次命令启动的独立进程组。
                if getpgid(pid) == pid { kill(-pid, SIGKILL) }
                else { kill(pid, SIGKILL) }
            }
        }
        let deadline = ProcessInfo.processInfo.systemUptime + timeout
        while ProcessInfo.processInfo.systemUptime < deadline {
            let running = process.isRunning
            let outCount = try drain(out, into: &output)
            let errCount = try drain(err, into: &errors)
            if outCount == 0 && errCount == 0 {
                if !running { return Output(status: process.terminationStatus, stdout: output, stderr: errors) }
                Thread.sleep(forTimeInterval: 0.01)
            }
        }
        throw WorkspaceFailure(message: "命令超过 \(Int(timeout)) 秒，已终止。")
    }
}
