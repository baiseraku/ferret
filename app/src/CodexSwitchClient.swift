import Foundation

enum CodexSwitchError: LocalizedError {
    case missing, timeout, invalid, execution
    case cli(String, String)

    var errorDescription: String? {
        switch self {
        case .missing: return "未找到 Codex 账号管理脚本。"
        case .timeout: return "操作超时，请刷新并核对实际状态。"
        case .invalid: return "无法解析账号管理结果，请检查脚本版本。"
        case .execution, .cli: return "账号管理命令失败，请检查本机服务。"
        }
    }
}

final class CodexSwitchClient {
    typealias Runner = ([String]) throws -> Data
    typealias Completion<T> = (Result<T, CodexSwitchError>) -> Void
    private let runner: Runner

    init(timeout: TimeInterval = 30, runner: Runner? = nil) {
        self.runner = runner ?? { try Self.run($0, timeout: timeout) }
    }

    func listAccounts(completion: @escaping Completion<CodexAccountsReply>) {
        call(["accounts", "list"], completion)
    }

    func enrollCurrentAccount(label: String, completion: @escaping Completion<CodexEnrollReply>) {
        call(["accounts", "enroll"] + Self.value("--label", label), completion)
    }

    struct Removal: Decodable {
        let ok: Bool
        let removedId: String
    }

    func removeAccount(id: String, completion: @escaping Completion<Removal>) {
        call(["accounts", "remove", "--id", id], completion)
    }

    func renameAccount(id: String, label: String, completion: @escaping Completion<CodexEnrollReply>) {
        call(["accounts", "rename", "--id", id] + Self.value("--label", label), completion)
    }

    func switchAccount(to id: String, source: String? = nil, completion: @escaping Completion<CodexAccountSwitchReply>) {
        var args = ["accounts", "switch", "--to", id]
        if let source { args += ["--source-key", source] }
        call(args, completion)
    }

    func pendingStatus(completion: @escaping Completion<CodexPendingReply>) {
        call(["accounts", "pending"], completion)
    }

    static func value(_ flag: String, _ text: String) -> [String] {
        text.hasPrefix("-") ? [flag + "=" + text] : [flag, text]
    }

    func retryPending(completion: @escaping Completion<CodexAccountSwitchReply>) {
        call(["accounts", "retry-pending"], completion)
    }

    func checkQuota(threshold: Int = 10, localOnly: Bool = false, completion: @escaping Completion<CodexQuotaCheckReply>) {
        var args = ["quota", "check", "--threshold", String(threshold)]
        if localOnly { args.append("--local-only") }
        call(args, completion)
    }

    func notifyParents(kind: String, targets: [String] = [], exclude: [String] = [],
                       account: String, detail: String,
                       completion: @escaping Completion<CodexParentNotifyReply>) {
        var args = ["sessions", "notify-parents", "--kind", kind]
        if !targets.isEmpty { args += ["--targets", targets.joined(separator: ",")] }
        if !exclude.isEmpty { args += ["--exclude", exclude.joined(separator: ",")] }
        args += Self.value("--account", account) + Self.value("--detail", detail)
        call(args, completion)
    }

    func listSessions(completion: @escaping Completion<CodexSessionsReply>) {
        call(["sessions", "list"], completion)
    }

    func stopSessions(instances: [String], expected: [String: [String: Any]]? = nil,
                      partial: ((CodexInstancesReply) -> Void)? = nil,
                      completion: @escaping Completion<CodexInstancesReply>) {
        var args = ["sessions", "stop", "--instances", instances.joined(separator: ",")]
        if let expected, !expected.isEmpty,
           let data = try? JSONSerialization.data(withJSONObject: expected),
           let encoded = String(data: data, encoding: .utf8) {
            args.append(contentsOf: ["--expected", encoded])
        }
        call(args, completion, partial: partial)
    }

    func resumeSessions(instances: [String], partial: ((CodexInstancesReply) -> Void)? = nil,
                        completion: @escaping Completion<CodexInstancesReply>) {
        call(["sessions", "resume", "--instances", instances.joined(separator: ",")], completion, partial: partial)
    }

    private func call<T: Decodable>(_ args: [String], _ completion: @escaping Completion<T>,
                                    partial: ((T) -> Void)? = nil) {
        DispatchQueue.global(qos: .utility).async { [runner] in
            let result: Result<T, CodexSwitchError>
            do {
                let output = try runner(args)
                let decoder = JSONDecoder()
                let envelope = try decoder.decode(CodexErrorEnvelope.self, from: output)
                guard envelope.ok else {
                    // 总结果仍为失败，同时保留逐实例结果以免重试已恢复的对话。
                    let batch = partial == nil ? nil : try? decoder.decode(T.self, from: output)
                    let error = CodexSwitchError.cli(envelope.errorCode ?? "operation_failed",
                                                    envelope.error ?? "操作失败")
                    DispatchQueue.main.async {
                        if let batch { partial?(batch) }
                        completion(.failure(error))
                    }
                    return
                }
                result = .success(try decoder.decode(T.self, from: output))
            } catch let error as CodexSwitchError {
                result = .failure(error)
            } catch is DecodingError {
                result = .failure(.invalid)
            } catch {
                result = .failure(.execution)
            }
            DispatchQueue.main.async { completion(result) }
        }
    }

    private static func run(_ args: [String], timeout: TimeInterval) throws -> Data {
        let path = "codex_switch/cli.py"
        let candidates = [Bundle.main.resourceURL?.appendingPathComponent(path),
                          URL(fileURLWithPath: ROOT).appendingPathComponent("scripts/" + path)]
        guard let script = candidates.compactMap({ $0 }).first(where: {
            FileManager.default.isReadableFile(atPath: $0.path)
        }) else { throw CodexSwitchError.missing }

        // ProcessQuotaHandle 分别排空两个管道，进程退出且两端 EOF 后才回调。
        let handle = ProcessQuotaHandle(executable: URL(fileURLWithPath: "/usr/bin/python3"),
                                        arguments: ["-B", script.path] + args)
        let drained = DispatchSemaphore(value: 0)
        var output = Data()
        var status: Int32 = -1
        handle.onStdout = { output.append($0) }
        handle.onStderr = { _ in }
        handle.onExit = { status = $0; drained.signal() }
        try handle.start()
        guard drained.wait(timeout: .now() + timeout) == .success else {
            handle.terminate()
            throw CodexSwitchError.timeout
        }
        // 批量停止或恢复可能在非零退出时返回部分结果。只接受明确的失败回复。
        if status != 0 {
            guard let reply = try? JSONSerialization.jsonObject(with: output) as? [String: Any],
                  reply["ok"] as? Bool == false else { throw CodexSwitchError.execution }
        }
        return output
    }
}
