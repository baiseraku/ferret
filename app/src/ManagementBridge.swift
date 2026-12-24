import Foundation

/// Reuse the socket implementation only. Each listener holds an exclusive directory lock.
/// Requests and completion callbacks run on the main queue, including job bookkeeping.
final class ManagementBridge {
    static let path = NSHomeDirectory() + "/Library/Application Support/Ferret/manage/control.sock"
    private weak var app: AppDelegate?
    lazy var listener = PreviewIPCServer(path: Self.path) { [weak self] data in
        self?.receive(data) ?? Data()
    }
    private var jobs: [[String: Any]] = []

    init(app: AppDelegate) { self.app = app }

    func receive(_ data: Data) -> Data {
        let request = (try? JSONDecoder().decode([String: String].self, from: data)) ?? [:]
        let result = handle(request)
        return (try? JSONSerialization.data(withJSONObject: result)) ?? Data()
    }

    private func failure(_ code: String) -> [String: Any] {
        ["ok": false, "errorCode": code]
    }

    private func begin(_ operation: String) -> String {
        let id = UUID().uuidString
        if jobs.count >= 32 { jobs.removeFirst() }
        jobs.append(["ok": true, "jobId": id, "operation": operation, "state": "running"])
        return id
    }

    private func finish(_ id: String, success: Bool, details: [String: Any]) {
        guard let index = jobs.firstIndex(where: { $0["jobId"] as? String == id }) else { return }
        jobs[index]["state"] = success ? "completed" : "failed"
        jobs[index]["ok"] = success
        jobs[index].merge(details) { _, new in new }
    }

    private func handle(_ args: [String: String]) -> [String: Any] {
        guard let app, let operation = args["command"] else { return failure("invalid_request") }
        if operation == "ferret_job" {
            return jobs.last { args["jobId"] == nil || $0["jobId"] as? String == args["jobId"] }
                ?? failure("job_not_found")
        }
        if operation == "ferret_workspaces" {
            guard app.configLoadError == nil else { return failure("config_unavailable") }
            let servers = app.config.servers.map { ["name": $0.name, "host": $0.probeHost] }
            let mirrors = (app.config.workspaces ?? []).map {
                ["id": $0.id, "host": $0.probeHost, "remotePath": $0.remotePath,
                 "localPath": $0.localPath, "sandbox": $0.sandbox]
            }
            return ["ok": true, "servers": servers, "workspaces": mirrors,
                    "mirrorRoot": app.config.workspaceMirrorRoot]
        }
        guard jobs.last?["state"] as? String != "running" else { return failure("management_busy") }
        switch operation {
        case "ferret_switch_account":
            let coordinator = app.codexCoordinator
            guard let target = args["accountId"], target.count == 32, target.allSatisfy({ $0.isHexDigit })
            else { return failure("invalid_account") }
            guard !coordinator.busy, !coordinator.hasPaused, !coordinator.pendingRecovery else {
                return failure("switch_busy_or_recovery_required")
            }
            let id = begin(operation)
            coordinator.managementCompletion = { [weak self] success, message in
                self?.finish(id, success: success, details: ["accountId": target, "message": message])
            }
            coordinator.quickSwitch(to: target, onFailure: {})
        case "ferret_create_workspace":
            guard app.configLoadError == nil, !app.workspaceBusy, app.window.attachedSheet == nil
            else { return failure("workspace_busy_or_config_unavailable") }
            guard let host = args["host"], !host.isEmpty,
                  let server = app.config.servers.first(where: { $0.probeHost == host }),
                  let path = args["remotePath"], path.hasPrefix("/"), !path.hasPrefix("//"),
                  !path.utf8.contains(where: { $0 < 32 }),
                  !path.split(separator: "/").contains(where: { $0 == ".." || $0 == "." }),
                  let mode = args["sandbox"], ["read-only", "workspace-write"].contains(mode)
            else { return failure("invalid_server_path_or_mode") }
            let id = begin(operation)
            app.createWorkspace(server, root: app.config.workspaceMirrorRoot, path: path, sandbox: mode) {
                [weak self] result, code in
                guard let result else {
                    self?.finish(id, success: false, details: ["errorCode": code ?? "check_workspace_panel"])
                    return
                }
                self?.finish(id, success: true, details: [
                    "localPath": result.mirrorPath, "sandbox": result.sandbox, "reused": result.reused == true,
                    "docsWarning": result.docsError != nil,
                    "agentWarning": AppDelegate.agentSyncNote(result.agentSync) != nil
                ])
            }
        default:
            return failure("unknown_command")
        }
        return jobs.last ?? failure("job_not_found")
    }
}
