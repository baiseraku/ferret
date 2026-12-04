import Foundation

@main
struct WorkspaceTests {
    private static var checks = 0

    private static func expect(_ condition: @autoclosure () -> Bool, _ message: String) {
        checks += 1
        guard condition() else { fatalError("FAIL: " + message) }
    }

    private static func decode<Value: Decodable>(_ type: Value.Type, _ json: String) throws -> Value {
        try WorkspaceClient.decode(type, output: .init(status: 0, stdout: Data(json.utf8), stderr: Data()))
    }

    static func main() throws {
        try checkConfiguration()
        checkPortForwardingStatus()
        try checkResponses()
        try checkProcess()
        print("PASS: \(checks) workspace checks")
    }

    private static func checkConfiguration() throws {
        var config = try decode(AppConfig.self, """
        {"servers":[{"name":"Lab","sshHost":"tunnel","probeHost":"lab",
          "remoteModelPort":3425,"remoteProxyPort":58922,"localMagpiePort":3425,"localClashPort":7897,
          "hostName":"","port":22,"userName":"","identityFile":"~/.ssh/id_ed25519","lastUsed":0}],
          "selected":0,"compression":{"tunnel":true}}
        """)
        expect(config.servers.first?.probeHost == "lab" && config.compression?["tunnel"] == true, "preserve existing server config")
        expect(config.workspaces == nil && config.mirrorRoot == nil && config.magpieScope == nil, "old config omits workspace keys")
        expect(config.workspaceMirrorRoot == NSHomeDirectory() + "/FerretWorkspaces", "default mirror root")
        expect(config.workspaceMagpieScope == "global", "default Magpie scope")
        let legacy = config.servers[0]
        expect(legacy.portForwardingEnabled == nil && legacy.isPortForwardingEnabled,
               "legacy servers default to port forwarding enabled")
        let disabled = try decode(SavedServer.self, """
        {"name":"Mirror","sshHost":"mirror-tunnel","probeHost":"mirror",
         "remoteModelPort":3425,"remoteProxyPort":58922,"localMagpiePort":3425,"localClashPort":7897,
         "hostName":"","port":22,"userName":"","identityFile":"~/.ssh/id_ed25519","lastUsed":0,
         "portForwardingEnabled":false}
        """)
        expect(!disabled.isPortForwardingEnabled, "decode an explicit port forwarding opt-out")
        var toggled = legacy
        toggled.portForwardingEnabled = false
        expect(toggled.healthKey != legacy.healthKey, "SSH-only health has a different cache key")
        toggled.portForwardingEnabled = true
        expect(toggled.healthKey == legacy.healthKey, "implicit and explicit port forwarding share the same health mode")
        config.servers.append(disabled)
        expect(config.portForwardingHosts == ["tunnel"], "collect only hosts with enabled port forwarding")
        expect(AppConfig(servers: [disabled]).portForwardingHosts.isEmpty, "skip sampling when every server is disabled")

        let oldMirror = try decode(RemoteWorkspace.self, """
        {"id":"lab-1","name":"remote-lab-data","serverName":"Lab","probeHost":"lab",
         "remotePath":"/data","localPath":"/mirrors/remote-lab-data"}
        """)
        expect(oldMirror.sandbox == "workspace-write" && oldMirror.createdAt.isEmpty, "workspace defaults decode")
        var mirror = oldMirror
        mirror.sandbox = "read-only"
        mirror.createdAt = "2026-11-25T12:00:00+00:00"
        config.workspaces = [mirror]
        config.mirrorRoot = "~/Mirrors"
        config.magpieScope = "project"
        let saved = try JSONDecoder().decode(AppConfig.self, from: JSONEncoder().encode(config))
        expect(saved.workspaces == [mirror], "workspace config round trips")
        expect(saved.servers[1].portForwardingEnabled == false, "round trip preserves port forwarding opt-out")
        expect(saved.workspaceMirrorRoot == NSHomeDirectory() + "/Mirrors", "explicit mirror root expands tilde")
        expect(saved.workspaceMagpieScope == "project", "project scope round trips")
    }

    private static func checkPortForwardingStatus() {
        let up = TunnelStatus.disabledPortForwardingStatus(sshReachable: true, probeHost: "lab")
        let down = TunnelStatus.disabledPortForwardingStatus(sshReachable: false, probeHost: "lab")
        expect(up.ok && up.text == "端口映射已关闭 · SSH 正常" && up.detail.contains("远程工作区 SSH 连接正常"),
               "reachable SSH is healthy with forwarding disabled")
        expect(!down.ok && down.text == "端口映射已关闭 · SSH 不可达" && down.detail.contains("通过 lab 连接"),
               "failed SSH probe reports the probe alias")

        for status in [up, down] {
            let health = TunnelHealth(ok: status.ok, text: status.text)
            let menu = TunnelStatus.menuStatus(hasServer: true, portForwardingEnabled: false, health: health, trafficState: .stopped)
            expect(menu.ok == status.ok && menu.text == status.text, "disabled menu status follows SSH health")
        }
        let pending = TunnelStatus.menuStatus(hasServer: true, portForwardingEnabled: false, health: nil, trafficState: nil)
        expect(pending.ok == nil && pending.text == "端口映射已关闭 · 检查 SSH 中…", "pending SSH checks use neutral menu status")
        let enabled = TunnelStatus.menuStatus(hasServer: true, portForwardingEnabled: true, health: nil, trafficState: .stopped)
        expect(enabled.ok == false && enabled.text == "未连接 · 隧道未启动", "enabled menu keeps its stopped tunnel warning")
        let health = TunnelHealth(ok: true, text: "正常 · 模型 200")
        let running = TunnelStatus.menuStatus(hasServer: true, portForwardingEnabled: true, health: health, trafficState: .running)
        expect(running.ok == true && running.text == health.text, "enabled menu displays the tunnel health result")
    }

    private static func checkResponses() throws {
        let stats = try decode([MirrorStats].self, """
        [
          {"mirrorPath":"/a","exists":true,"logicalBytes":142800000,"allocatedBytes":142802944,
           "cacheBytes":142700000,"cacheFileCount":23,"metaBytes":100000,"totalFileCount":28},
          {"mirrorPath":"/b","exists":true,"logicalBytes":43600000,"allocatedBytes":43597824,
           "cacheBytes":0,"cacheFileCount":0,"metaBytes":16000,"totalFileCount":5},
          {"mirrorPath":"/removed","exists":false,"logicalBytes":0,"allocatedBytes":0,
           "cacheBytes":0,"cacheFileCount":0,"metaBytes":0,"totalFileCount":0}
        ]
        """)
        expect(stats[0].metaBytes == 100_000 && stats[0].totalFileCount == 28, "decode mirror metadata and file count")
        expect(stats[0].allocatedBytes == 142_802_944 && stats[0].logicalBytes == 142_800_000, "distinguish disk and logical bytes")
        let size = WorkspaceSizeFormatting.bytes(142_700_000)
        expect(size == ByteCountFormatter.string(fromByteCount: 142_700_000, countStyle: .file), "use native file size formatting")
        expect(WorkspaceSizeFormatting.cache(stats[0]) == "缓存 \(size) · 23 个文件", "render cache bytes and member count")
        expect(WorkspaceSizeFormatting.cache(stats[1]) == "无缓存", "render no cache")
        expect(WorkspaceSizeFormatting.cache(stats[2]) == "本地目录已缺失", "render missing directory")
        let total = WorkspaceSizeFormatting.bytes(186_400_000)
        expect(WorkspaceSizeFormatting.total(stats) == "共 2 个镜像 · 总占用 \(total)", "exclude missing mirrors from totals")
        expect(WorkspaceSizeFormatting.total([]) == "共 0 个镜像 · 总占用 \(WorkspaceSizeFormatting.bytes(0))", "empty summary")

        let entries = try decode([RemoteDirEntry].self, """
        [{"name":"project","type":"directory","mtime":1760000000.25,"size":4096},
         {"name":"notes","type":"file","mtime":1760000000,"size":128},
         {"name":"current","type":"symlink"}]
        """)
        expect(entries[0].type == "directory" && entries[0].mtime == 1_760_000_000.25, "decode fractional modification time")
        expect(entries[1].name == "notes" && entries[1].size == 128, "decode regular file")
        expect(entries[2].type == "symlink" && entries[2].size == nil, "accept Phase 1A symlinks without size or mtime")
        let busy = try decode(WorkspaceBusyResult.self, """
        {"processes":[{"pid":123,"command":"zsh"}],"detail":"partial scan"}
        """)
        expect(busy.processes.first?.pid == 123 && busy.processes.first?.command == "zsh", "decode lsof processes")
        expect(busy.detail == "partial scan", "keep partial lsof diagnostics")
        let status = try decode(MagpieStatus.self, """
        {"available":true,"binary":"/Applications/magpie.app/Contents/MacOS/magpie",
         "version":"1.0","mcpRegistered":true,"pluginRegistered":false,"detail":{"plugin":"missing"}}
        """)
        expect(status.available && status.version == "1.0" && status.mcpRegistered, "decode Magpie version and registration")
        expect(!status.pluginRegistered && status.detail["plugin"] == "missing", "preserve Magpie status detail")
        expect(status.mcpAgents == nil && status.mcpRegistrationLabel == "已注册 (direct)", "display legacy Magpie status")
        let bound = try decode(MagpieStatus.self, """
        {"available":true,"mcpRegistered":true,"mcpAgents":["antigravity","codex"],"mcpHub":"direct",
         "pluginRegistered":true,"detail":{}}
        """)
        expect(bound.mcpAgents == ["antigravity", "codex"] && bound.mcpHub == "direct", "decode Magpie agents and hub")
        expect(bound.mcpRegistrationLabel == "已注册 (direct · 2 个 Agent)", "display bound Magpie agent count")
        let unbound = try decode(MagpieStatus.self, """
        {"available":true,"mcpRegistered":true,"mcpAgents":[],"mcpHub":"direct",
         "pluginRegistered":true,"detail":{}}
        """)
        expect(unbound.mcpRegistrationLabel == "已注册 (direct · 未绑定 Agent)", "display empty Magpie binding")
        let unavailable = try decode(MagpieStatus.self, """
        {"available":false,"binary":null,"version":null,
         "mcpRegistered":false,"pluginRegistered":false,"detail":{"cli":"not found"}}
        """)
        expect(!unavailable.available && unavailable.binary == nil && unavailable.version == nil, "decode missing Magpie CLI")
        let created = try decode(WorkspaceCreateResult.self, """
        {"version":1,"id":"x","name":"remote-lab-data","serverName":"Lab","probeHost":"lab","remotePath":"/data",
         "mirrorPath":"/mirrors/data","cachePath":"/mirrors/data/cache","sandbox":"read-only","createdAt":"today",
         "docsError":"SSH unavailable","magpie":{"ok":false,"detail":{"mcp":{"ok":false,"detail":"attach failed"}}}}
        """)
        expect(created.workspace.localPath == "/mirrors/data" && created.workspace.sandbox == "read-only", "map CLI mirror path to saved config")
        expect(created.docsError == "SSH unavailable" && created.magpie?.detail.message == "attach failed", "retain nonfatal create errors")
        let removed = try decode(MagpieOperationResult.self, """
        {"ok":true,"mcpRemoved":true,"pluginRemoved":null,"detail":{"mcp":{"ok":true,"detail":""},
         "plugin":{"ok":null,"detail":"unsupported"}}}
        """)
        expect(removed.pluginRemoved == nil && removed.detail.message == "unsupported", "preserve unavailable plugin removal")
        do {
            _ = try WorkspaceClient.decode(MirrorStats.self, output: .init(
                status: 1, stdout: Data(#"{"error":"invalid mirror"}"#.utf8), stderr: Data("diagnostic".utf8)))
            expect(false, "failed CLI should throw")
        } catch {
            expect(error.localizedDescription == "invalid mirror", "prefer CLI JSON error")
        }
    }

    private static func checkProcess() throws {
        let sent = "spaces, quotes ' and $(shell)"
        let output = try WorkspaceProcess.run("/usr/bin/python3", ["-B", "-c",
            "import sys; sys.stderr.write('x'*200000); sys.stdout.write(sys.argv[1]*10000)", sent], timeout: 8)
        expect(output.status == 0 && output.stderr.count == 200_000, "drain large stderr without blocking")
        expect(String(decoding: output.stdout, as: UTF8.self) == String(repeating: sent, count: 10_000),
               "preserve literal arguments and keep stderr separate")
        let start = ProcessInfo.processInfo.systemUptime
        do {
            _ = try WorkspaceProcess.run("/bin/sleep", ["10"], timeout: 0.25)
            expect(false, "long command should time out")
        } catch {
            expect(ProcessInfo.processInfo.systemUptime - start < 3, "bound subprocess runtime")
        }
        expect(WorkspaceClient.shellArgument("a'b") == "'a'\\''b'", "escape single quotes for the terminal command")
    }
}
