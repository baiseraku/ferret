import Foundation

struct ServerPlanFailure: Error, LocalizedError {
    let message: String
    var errorDescription: String? { message }
}

enum ServerConfigPlan {
    static func submitting(_ server: SavedServer, save: (SavedServer) -> String?) -> String? {
        save(server)
    }

    static func lockedHost(config: AppConfig, index: Int, creatingHost: String?) -> Bool {
        guard config.servers.indices.contains(index) else { return false }
        let server = config.servers[index]
        if creatingHost == server.probeHost { return true }
        return (config.workspaces ?? []).contains { $0.probeHost == server.probeHost }
    }

    static func hostChangeError(config: AppConfig, index: Int, newHost: String,
                                creatingHost: String?) -> String? {
        guard config.servers.indices.contains(index) else { return "服务器已变更，请刷新后重试" }
        let server = config.servers[index]
        guard newHost != server.probeHost else { return nil }
        if creatingHost == server.probeHost { return "正在创建该服务器的镜像，暂不能修改登录目标" }
        if (config.workspaces ?? []).contains(where: { $0.probeHost == server.probeHost }) {
            return "该服务器已有工作区绑定，不能修改登录目标"
        }
        return nil
    }

    static func saving(config: AppConfig, server: SavedServer, editingIndex: Int?,
                       original expected: SavedServer?,
                       creatingHost: String?) -> Result<AppConfig, ServerPlanFailure> {
        let host = server.probeHost.trimmingCharacters(in: .whitespacesAndNewlines)
        if let error = validateSSHHost(host) { return .failure(ServerPlanFailure(message: error)) }
        var candidate = config
        var saved = server
        saved.probeHost = host
        if let index = editingIndex {
            guard candidate.servers.indices.contains(index) else {
                return .failure(ServerPlanFailure(message: "服务器已变更，请刷新后重试"))
            }
            let original = candidate.servers[index]
            if let expected, (expected.name != original.name || expected.sshHost != original.sshHost
                              || expected.probeHost != original.probeHost) {
                return .failure(ServerPlanFailure(message: "服务器已变更，请刷新后重试"))
            }
            if let error = hostChangeError(config: candidate, index: index, newHost: host,
                                           creatingHost: creatingHost) {
                return .failure(ServerPlanFailure(message: error))
            }
            if host != original.probeHost {
                for (otherIndex, other) in candidate.servers.enumerated()
                where otherIndex != index && other.probeHost == host {
                    return .failure(ServerPlanFailure(message: "已有服务器使用登录目标 \(host)"))
                }
            }
            saved.sshHost = host == original.probeHost ? original.sshHost : host
            candidate.servers[index] = saved
            candidate.selected = index
        } else {
            for other in candidate.servers where other.probeHost == host {
                return .failure(ServerPlanFailure(message: "已有服务器使用登录目标 \(host)"))
            }
            saved.sshHost = host
            candidate.servers.append(saved)
            candidate.selected = candidate.servers.count - 1
        }
        return .success(candidate)
    }

    static func removing(config: AppConfig, at index: Int,
                         original expected: SavedServer?) -> Result<AppConfig, ServerPlanFailure> {
        guard config.servers.indices.contains(index) else {
            return .failure(ServerPlanFailure(message: "服务器已变更，请刷新后重试"))
        }
        if let expected {
            let current = config.servers[index]
            if expected.name != current.name || expected.sshHost != current.sshHost
                || expected.probeHost != current.probeHost {
                return .failure(ServerPlanFailure(message: "服务器已变更，请刷新后重试"))
            }
        }
        var candidate = config
        candidate.servers.remove(at: index)
        candidate.selected = candidate.servers.isEmpty ? 0 : min(index > 0 ? index - 1 : 0,
                                                               candidate.servers.count - 1)
        return .success(candidate)
    }
}
