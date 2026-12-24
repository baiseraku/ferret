import Cocoa
import Darwin

struct SavedServer: Codable {
    var name: String
    var sshHost: String
    var probeHost: String
    var remoteModelPort: Int = 3425
    var remoteProxyPort: Int = 58922
    var localMagpiePort: Int = 3425
    var localClashPort: Int = 7897
    var hostName: String = ""
    var port: Int = 22
    var userName: String = ""
    var identityFile: String = "~/.ssh/id_ed25519"
    var lastUsed: Double = 0
    var portForwardingEnabled: Bool? = nil

    private enum CodingKeys: String, CodingKey {
        case name, sshHost, probeHost, remoteModelPort, remoteProxyPort
        case localMagpiePort, localClashPort, hostName, port, userName, identityFile, lastUsed
        case portForwardingEnabled
    }

    private enum LegacyKeys: String, CodingKey { case desktopHost }
}

extension SavedServer {
    // 旧字段全部用 decodeIfPresent 兜底，且不把属性初值当成解码结果。
    init(from decoder: Decoder) throws {
        let values = try decoder.container(keyedBy: CodingKeys.self)
        func text(_ key: CodingKeys) throws -> String {
            ((try values.decodeIfPresent(String.self, forKey: key)) ?? "")
                .trimmingCharacters(in: .whitespacesAndNewlines)
        }
        var storedSSH = try text(.sshHost)
        var storedProbe = try text(.probeHost)
        if storedProbe.isEmpty {
            let legacy = try decoder.container(keyedBy: LegacyKeys.self)
            storedProbe = ((try legacy.decodeIfPresent(String.self, forKey: .desktopHost)) ?? "")
                .trimmingCharacters(in: .whitespacesAndNewlines)
        }
        if storedProbe.isEmpty { storedProbe = storedSSH }
        if storedSSH.isEmpty { storedSSH = storedProbe }
        let storedName = try text(.name)
        name = storedName.isEmpty ? storedProbe : storedName
        sshHost = storedSSH
        probeHost = storedProbe
        remoteModelPort = try values.decodeIfPresent(Int.self, forKey: .remoteModelPort) ?? 3425
        remoteProxyPort = try values.decodeIfPresent(Int.self, forKey: .remoteProxyPort) ?? 58922
        localMagpiePort = try values.decodeIfPresent(Int.self, forKey: .localMagpiePort) ?? 3425
        localClashPort = try values.decodeIfPresent(Int.self, forKey: .localClashPort) ?? 7897
        hostName = try text(.hostName)
        port = try values.decodeIfPresent(Int.self, forKey: .port) ?? 22
        userName = try text(.userName)
        identityFile = try text(.identityFile)
        if identityFile.isEmpty { identityFile = "~/.ssh/id_ed25519" }
        lastUsed = try values.decodeIfPresent(Double.self, forKey: .lastUsed) ?? 0
        portForwardingEnabled = try values.decodeIfPresent(Bool.self, forKey: .portForwardingEnabled)
    }
}

struct SyncPaths: Codable {
    var skillsSrc: String = "~/.agents/skills"
    var skillsDest: String = "~/.codex/skills"
    var modelsSrc: String = "~/.codex/magpie-models.json"
    var modelsDest: String = "~/.codex/magpie-models.json"
    var agentsSrc: String = "~/.codex/AGENTS.md"
    var agentsDest: String = "~/.codex/AGENTS.md"
    var mirror: Bool = true
}

struct RemoteWorkspace: Codable, Equatable {
    var id: String
    var name: String
    var serverName: String
    var probeHost: String
    var remotePath: String
    var localPath: String
    var sandbox: String = "workspace-write"
    var createdAt: String = ""

    private enum CodingKeys: String, CodingKey {
        case id, name, serverName, probeHost, remotePath, localPath, sandbox, createdAt
    }
}

extension RemoteWorkspace {
    init(from decoder: Decoder) throws {
        let values = try decoder.container(keyedBy: CodingKeys.self)
        id = try values.decode(String.self, forKey: .id)
        name = try values.decode(String.self, forKey: .name)
        serverName = try values.decode(String.self, forKey: .serverName)
        probeHost = try values.decode(String.self, forKey: .probeHost)
        remotePath = try values.decode(String.self, forKey: .remotePath)
        localPath = try values.decode(String.self, forKey: .localPath)
        sandbox = try values.decodeIfPresent(String.self, forKey: .sandbox) ?? "workspace-write"
        createdAt = try values.decodeIfPresent(String.self, forKey: .createdAt) ?? ""
    }
}

enum AgentScope: String, Codable, CaseIterable {
    case project, global

    var label: String {
        switch self {
        case .project: return "仅镜像项目"
        case .global: return "全局（所有项目）"
        }
    }
}

struct AgentIntegration: Codable, Equatable {
    var enabled: Bool
    var scope: AgentScope
}

struct AppConfig: Codable {
    var servers: [SavedServer] = []
    var selected: Int = 0
    var compression: [String: Bool]? = nil
    var syncPaths: SyncPaths? = nil
    var mirrorRoot: String? = nil
    var workspaces: [RemoteWorkspace]? = nil
    var agentScope: AgentScope = .project
    var agentIntegrations: [String: AgentIntegration] = [:]
    var collaborationMode: String? = nil
    var agentFeatures: [String: [String: AgentIntegration]] = [:]
    var proxyMode: String? = nil
    var proxyURL: String? = nil

    var workspaceMirrorRoot: String {
        let path = mirrorRoot ?? (NSHomeDirectory() + "/FerretWorkspaces")
        return (path as NSString).expandingTildeInPath
    }
}

extension AppConfig {
    private enum LegacyAgentKeys: String, CodingKey {
        case magpieScope
    }

    init(from decoder: Decoder) throws {
        let values = try decoder.container(keyedBy: CodingKeys.self)
        servers = try values.decodeIfPresent([SavedServer].self, forKey: .servers) ?? []
        selected = try values.decodeIfPresent(Int.self, forKey: .selected) ?? 0
        compression = try values.decodeIfPresent([String: Bool].self, forKey: .compression)
        syncPaths = try values.decodeIfPresent(SyncPaths.self, forKey: .syncPaths)
        mirrorRoot = try values.decodeIfPresent(String.self, forKey: .mirrorRoot)
        workspaces = try values.decodeIfPresent([RemoteWorkspace].self, forKey: .workspaces)
        let old = try decoder.container(keyedBy: LegacyAgentKeys.self)
        let preferredScope = try values.decodeIfPresent(String.self, forKey: .agentScope)
        let oldScope = try? old.decodeIfPresent(String.self, forKey: .magpieScope)
        agentScope = preferredScope.flatMap(AgentScope.init(rawValue:))
            ?? oldScope.flatMap(AgentScope.init(rawValue:)) ?? .project
        agentIntegrations = try values.decodeIfPresent([String: AgentIntegration].self, forKey: .agentIntegrations) ?? [:]
        collaborationMode = try values.decodeIfPresent(String.self, forKey: .collaborationMode)
        agentFeatures = try values.decodeIfPresent([String: [String: AgentIntegration]].self, forKey: .agentFeatures) ?? [:]
        proxyMode = try values.decodeIfPresent(String.self, forKey: .proxyMode)
        proxyURL = try values.decodeIfPresent(String.self, forKey: .proxyURL)
    }
}

struct LegacyConfig: Codable {
    var sshHost: String?
    var desktopHost: String?
    var remoteModelPort: Int?
    var remoteProxyPort: Int?
    var localMagpiePort: Int?
    var localClashPort: Int?
}

struct ConfigLoadResult {
    var config: AppConfig
    var error: String?
}

func validateSSHHost(_ raw: String) -> String? {
    let host = raw.trimmingCharacters(in: .whitespacesAndNewlines)
    guard !host.isEmpty else { return "请填写 SSH 别名或登录目标" }
    guard !host.hasPrefix("-") else { return "登录目标不能以 - 开头" }
    let allowed = CharacterSet(charactersIn: "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_.@:[]%-")
    guard host.unicodeScalars.allSatisfy({ allowed.contains($0) }) else {
        return "只能包含字母、数字以及 _ . @ : [ ] % -"
    }
    let parts = host.split(separator: "@", omittingEmptySubsequences: false)
    guard parts.count <= 2 else { return "登录目标最多包含一个 @" }
    if parts.count == 2, parts[1].hasPrefix("-") { return "@ 后的主机不能以 - 开头" }
    return nil
}

func loadConfigResult(at path: String = CONFIG_FILE) -> ConfigLoadResult {
    let fm = FileManager.default
    let folder = (path as NSString).deletingLastPathComponent
    try? fm.createDirectory(atPath: folder, withIntermediateDirectories: true)
    guard fm.fileExists(atPath: path) else { return ConfigLoadResult(config: AppConfig(), error: nil) }

    func broken(_ message: String, config: AppConfig = AppConfig()) -> ConfigLoadResult {
        ConfigLoadResult(config: config, error: "配置文件 \(path) 不可用：\(message)\n已暂停保存，修复或移走该文件后重启 Ferret。")
    }

    do {
        let data = try Data(contentsOf: URL(fileURLWithPath: path))
        guard let object = try JSONSerialization.jsonObject(with: data) as? [String: Any] else {
            return broken("根节点不是 JSON 对象")
        }
        let hasServers = object.keys.contains("servers")
        let legacyKeys = ["sshHost", "desktopHost"]
        let hasLegacy = legacyKeys.contains { object.keys.contains($0) }
        let modernKeys = ["selected", "compression", "syncPaths", "mirrorRoot", "workspaces",
                          "agentScope", "agentIntegrations", "agentFeatures", "collaborationMode", "magpieScope", "proxyMode", "proxyURL"]
        let hasModern = modernKeys.contains { object.keys.contains($0) }

        // 无 servers、无旧登录键，但含现代字段：保留记录并暂停写入。
        if !hasServers && !hasLegacy {
            if hasModern, let config = try? JSONDecoder().decode(AppConfig.self, from: data) {
                return broken("缺少 servers 字段", config: config)
            }
            return broken("缺少 servers 字段")
        }

        var config = try JSONDecoder().decode(AppConfig.self, from: data)
        if !hasServers && hasLegacy {
            let legacy = try JSONDecoder().decode(LegacyConfig.self, from: data)
            let probe = [legacy.desktopHost, legacy.sshHost]
                .compactMap { $0?.trimmingCharacters(in: .whitespacesAndNewlines) }
                .first { validateSSHHost($0) == nil } ?? ""
            guard !probe.isEmpty else {
                return broken("旧格式缺少有效的登录目标", config: config)
            }
            let compat = [legacy.sshHost]
                .compactMap { $0?.trimmingCharacters(in: .whitespacesAndNewlines) }
                .first { validateSSHHost($0) == nil } ?? probe
            config.servers = [SavedServer(name: "默认服务器", sshHost: compat, probeHost: probe,
                                          remoteModelPort: legacy.remoteModelPort ?? 3425,
                                          remoteProxyPort: legacy.remoteProxyPort ?? 58922,
                                          localMagpiePort: legacy.localMagpiePort ?? 3425,
                                          localClashPort: legacy.localClashPort ?? 7897)]
            config.selected = 0
        }
        config.selected = min(max(config.selected, 0), max(config.servers.count - 1, 0))
        return ConfigLoadResult(config: config, error: nil)
    } catch {
        return broken("读取失败：\(error.localizedDescription)")
    }
}


func writeConfig(_ config: AppConfig, to path: String = CONFIG_FILE) throws {
    let fm = FileManager.default
    let folder = (path as NSString).deletingLastPathComponent
    try fm.createDirectory(atPath: folder, withIntermediateDirectories: true)
    let backup = path + ".bak"
    if fm.fileExists(atPath: path), !fm.fileExists(atPath: backup) {
        try fm.copyItem(atPath: path, toPath: backup)
    }
    let encoder = JSONEncoder()
    encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
    let data = try encoder.encode(config)
    try data.write(to: URL(fileURLWithPath: path), options: .atomic)
}

func saveConfigPreservingAgents(_ candidate: AppConfig, to path: String = CONFIG_FILE) throws -> AppConfig {
    let parent = URL(fileURLWithPath: path).deletingLastPathComponent()
    let lock = parent.appendingPathComponent(".agent-integrations.lock").path
    try FileManager.default.createDirectory(at: parent, withIntermediateDirectories: true)
    // Shared with the CLI so concurrent server edits retain the newest Agent preferences.
    let descriptor = open(lock, O_CREAT | O_RDWR | O_NONBLOCK | O_NOFOLLOW, 0o600)
    guard descriptor >= 0 else { throw POSIXError(POSIXErrorCode(rawValue: errno) ?? .EIO) }
    defer { close(descriptor) }
    var info = stat()
    guard fstat(descriptor, &info) == 0, info.st_mode & S_IFMT == S_IFREG else {
        throw POSIXError(.EINVAL)
    }
    guard flock(descriptor, LOCK_EX | LOCK_NB) == 0 else {
        throw NSError(domain: "Ferret.Configuration", code: Int(errno),
                      userInfo: [NSLocalizedDescriptionKey: "Agent 配置正在更新，请重试"])
    }

    var merged = candidate
    if FileManager.default.fileExists(atPath: path) {
        let current = loadConfigResult(at: path)
        if let error = current.error {
            throw NSError(domain: "Ferret.Configuration", code: 1, userInfo: [NSLocalizedDescriptionKey: error])
        }
        merged.agentScope = current.config.agentScope
        merged.agentIntegrations = current.config.agentIntegrations
        merged.collaborationMode = current.config.collaborationMode
        merged.agentFeatures = current.config.agentFeatures
    }
    try writeConfig(merged, to: path)
    return merged
}
