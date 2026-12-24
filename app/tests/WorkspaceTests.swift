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
        let arguments = CommandLine.arguments
        if arguments.count == 3 && arguments[1] == "--capture-menubar-frames" {
            try captureMenubarFrames(to: URL(fileURLWithPath: arguments[2]))
            return
        }
        if arguments.count == 3,
           ["--capture-liquid-glass", "--preview-liquid-glass"].contains(arguments[1]) {
            do {
                try LiquidGlassCapture.run(to: URL(fileURLWithPath: arguments[2]),
                                           offscreen: arguments[1] == "--preview-liquid-glass")
            } catch {
                FileHandle.standardError.write(Data((error.localizedDescription + "\n").utf8))
                exit(1)
            }
            return
        }
        if arguments.count == 3 && arguments[1] == "--preview-settings" {
            try LiquidGlassCapture.settingsPreview(to: URL(fileURLWithPath: arguments[2]))
            return
        }
        try checkConfiguration()
        checkSSHHelpers()
        try checkResponses()
        try checkProcess()
        try runReviewRegressionTests()
        runProxyHealthTests()
        runQuotaTests()
        runQuotaReviewTests()
        runServerPruneTests()
        runPopoverLayoutTests()
        try runUnifiedQuotaTests()
        try runQuotaPaceTests()
        try runQuotaScrollTests()
        try runQwenTests()
        runProxySettingsTests()
        try runLiquidGlassTests()
        try runManagementTests()
        runCollaborationViewTests()
        try runCodexQuickSwitchTests()
        try runDesktopTests()
        try runQuotaReuseTests()
        try runCodexDeferredSwitchTests()
        try runCodexParentNotifyTests()
        try runPreviewTests()
        try runPreviewAnnotationTests()
        try runStatusBarIconTests()
        runMiniMaxQuotaTests()
        try runCodexSwitchTests()
        try runCodexLoginTests()
        print("PASS: \(checks) workspace checks")
    }

    private static func checkConfiguration() throws {
        let folder = URL(fileURLWithPath: NSTemporaryDirectory())
            .appendingPathComponent("ferret-config-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: folder) }
        let path = folder.appendingPathComponent("config.json").path

        try #"{"servers":[],"selected":0}"#.write(toFile: path, atomically: true, encoding: .utf8)
        let empty = loadConfigResult(at: path)
        expect(empty.error == nil && empty.config.servers.isEmpty, "empty servers list is valid modern config")
        expect(empty.config.workspaceMirrorRoot == NSHomeDirectory() + "/FerretWorkspaces", "default mirror root")
        expect(empty.config.agentScope == .project && empty.config.proxyMode == nil, "default proxy and scope")

        let modern = try decode(AppConfig.self, """
        {"servers":[{"name":"Lab","sshHost":"tunnel","probeHost":"lab",
          "remoteModelPort":3425,"remoteProxyPort":58922,"localMagpiePort":3425,"localClashPort":7897,
          "hostName":"","port":22,"userName":"","identityFile":"~/.ssh/id_ed25519","lastUsed":0,
          "portForwardingEnabled":false}],
          "selected":0,"proxyMode":"manual","proxyURL":"http://127.0.0.1:7897"}
        """)
        expect(modern.servers.first?.probeHost == "lab" && modern.servers.first?.sshHost == "tunnel",
               "preserve old SSH fields")
        expect(modern.servers.first?.portForwardingEnabled == false, "decode legacy port forwarding switch")
        expect(modern.proxyMode == "manual" && modern.proxyURL == "http://127.0.0.1:7897", "decode proxy settings")
        expect(modern.workspaces == nil && modern.compression == nil, "missing optional keys stay nil")

        let fallback = try decode(SavedServer.self, """
        {"name":"Old","sshHost":"legacy","desktopHost":"old-key","remoteModelPort":4000}
        """)
        expect(fallback.probeHost == "old-key" && fallback.sshHost == "legacy", "legacy probe alias falls back to desktopHost")
        expect(fallback.remoteModelPort == 4000 && fallback.remoteProxyPort == 58922, "old ports keep defaults")

        let onlyProbe = try decode(SavedServer.self, #"{"name":"P","probeHost":"key-only"}"#)
        expect(onlyProbe.sshHost == "key-only" && onlyProbe.port == 22, "compat key mirrors probe host")

        try #"{"sshHost":"tunnel","desktopHost":"lab","remoteModelPort":3425}"#
            .write(toFile: path, atomically: true, encoding: .utf8)
        let legacy = loadConfigResult(at: path)
        expect(legacy.error == nil && legacy.config.servers.count == 1, "legacy single-server config migrates")
        expect(legacy.config.servers.first?.probeHost == "lab", "legacy uses desktopHost as SSH target")

        try #"{"servers":["#.write(toFile: path, atomically: true, encoding: .utf8)
        let broken = loadConfigResult(at: path)
        expect(broken.error != nil && broken.config.servers.isEmpty, "corrupt config reports an error")

        var saved = AppConfig(servers: [fallback], selected: 0)
        saved.proxyMode = "auto"
        let firstPath = folder.appendingPathComponent("roundtrip.json").path
        try writeConfig(saved, to: firstPath)
        expect(!FileManager.default.fileExists(atPath: firstPath + ".bak"), "first write creates no backup")
        var changed = saved
        changed.selected = 0
        changed.proxyMode = "tun"
        try writeConfig(changed, to: firstPath)
        let backup = try Data(contentsOf: URL(fileURLWithPath: firstPath + ".bak"))
        let restored = try JSONDecoder().decode(AppConfig.self, from: backup)
        expect(restored.proxyMode == "auto", "first successful change backs up the original")
        let roundTrip = loadConfigResult(at: firstPath)
        expect(roundTrip.error == nil && roundTrip.config.proxyMode == "tun", "atomic write round trips")

        var workspaces = AppConfig(servers: [])
        workspaces.mirrorRoot = "~/Mirrors"
        workspaces.agentScope = .global
        workspaces.agentIntegrations["next-agent"] = AgentIntegration(enabled: true, scope: .project)
        workspaces.agentFeatures["preview"] = ["codex": AgentIntegration(enabled: true, scope: .global)]
        let encoded = try JSONDecoder().decode(AppConfig.self, from: JSONEncoder().encode(workspaces))
        expect(encoded.workspaceMirrorRoot == NSHomeDirectory() + "/Mirrors", "explicit mirror root expands tilde")
        expect(encoded.agentScope == .global && encoded.agentIntegrations == workspaces.agentIntegrations,
               "scope and arbitrary Agent IDs round trip")
        expect(encoded.agentFeatures == workspaces.agentFeatures, "feature preferences round trip")
        let legacyScope = try decode(AppConfig.self, #"{"servers":[],"magpieScope":"global"}"#)
        expect(legacyScope.agentScope == .global && legacyScope.agentIntegrations.isEmpty,
               "legacy scope preserves preference without enabling any Agent")
        let migrated = try JSONEncoder().encode(legacyScope)
        let migratedObject = try JSONSerialization.jsonObject(with: migrated) as? [String: Any]
        expect(migratedObject?["magpieScope"] == nil && migratedObject?["agentScope"] as? String == "global",
               "save writes only the new scope key")
        let preferred = try decode(AppConfig.self, #"{"servers":[],"magpieScope":"global","agentScope":"project"}"#)
        expect(preferred.agentScope == .project, "new project scope takes precedence")
        let invalid = try decode(AppConfig.self, #"{"servers":[],"magpieScope":"unknown","agentScope":"unknown"}"#)
        expect(invalid.agentScope == .project, "invalid scope falls back to project")
        let agentPath = folder.appendingPathComponent("agent-state.json").path
        workspaces.collaborationMode = "t3code"
        try writeConfig(workspaces, to: agentPath)
        let merged = try saveConfigPreservingAgents(changed, to: agentPath)
        expect(merged.servers.map(\.probeHost) == changed.servers.map(\.probeHost) && merged.proxyMode == "tun",
               "preserve the App's settings edit")
        expect(merged.agentScope == .global && merged.agentIntegrations == workspaces.agentIntegrations,
               "ordinary App saves retain the current CLI-owned Agent preferences")

        expect(merged.collaborationMode == "t3code", "preserve the selected collaboration mode")
        expect(merged.agentFeatures == workspaces.agentFeatures, "App saves retain CLI-owned MCP preferences")

        let oldMirror = try decode(RemoteWorkspace.self, """
        {"id":"lab-1","name":"remote-lab","serverName":"Lab","probeHost":"lab",
         "remotePath":"/data","localPath":"/mirrors/remote-lab"}
        """)
        expect(oldMirror.sandbox == "workspace-write" && oldMirror.createdAt.isEmpty, "workspace defaults decode")
    }

    private static func checkSSHHelpers() {
        let args = SSHCheck.arguments(for: "lab-key")
        expect(Array(args.prefix(2)) == ["-o", "BatchMode=yes"], "SSH starts with BatchMode option")
        expect(args.contains("ClearAllForwardings=yes") && args.contains("ControlMaster=no")
               && args.contains("ControlPath=none"), "SSH disables forwarding and multiplexing")
        expect(Array(args.suffix(2)) == ["lab-key", "true"], "SSH target is passed as one argument")
        expect(args.filter { $0 == "lab-key" }.count == 1, "SSH host is not interpolated into a shell string")
        expect(SSHCheck.timeout == 12, "outer SSH timeout stays 12 seconds")

        let preview = parseSSHConfigPreview("""
        user seraku
        hostname 10.0.0.5
        port 2222
        identityfile ~/.ssh/id_ed25519
        """)
        expect(preview?.target == "seraku@10.0.0.5:2222", "parse resolved SSH target")
        expect(preview?.identityFile == "~/.ssh/id_ed25519", "parse identity file")
        expect(parseSSHConfigPreview("port 22\nuser nobody") == nil, "missing hostname is not a preview")

        expect(validateSSHHost("lab-key") == nil && validateSSHHost("user@host") == nil, "accept alias and login target")
        expect(validateSSHHost("") != nil && validateSSHHost("-bad") != nil && validateSSHHost("bad host") != nil,
               "reject empty, option-like and spaced hosts")
        expect(validateSSHHost("a@b@c") != nil && validateSSHHost("user@-bad") != nil, "reject ambiguous login targets")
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
        let invalid = try decode(WorkspaceBusyResult.self, """
        {"processes":[],"bindingIssue":{"code":"INVALID_MIRROR","message":"Missing binding"}}
        """)
        expect(invalid.bindingIssue?.code == "INVALID_MIRROR", "bad bindings offer record-only removal")
        let agentJSON = """
        {"schemaVersion":1,"ok":false,"defaultScope":"project","legacyMagpieDetected":true,
         "agents":[{"id":"next-agent","name":"Next Agent","installed":true,"supportedScopes":["global"],
           "defaultScope":null,"mcpScope":null,"hookScope":null,"enabled":false,"syncedMirrors":0,
           "totalMirrors":1,"detail":{"code":"NEEDS_SCOPE","message":"Choose global"},"legacyMagpieDetected":false}],
         "results":[{"agentId":"next-agent","mirrorPath":null,"outcome":"failed",
           "detail":{"code":"UNSUPPORTED_SCOPE","message":"Project unsupported"}}],
         "mirrorIssues":[{"agentId":null,"mirrorPath":"/mirrors/broken","outcome":"skipped",
           "detail":{"code":"INVALID_MIRROR","message":"Missing binding"}}]}
        """
        let status = try WorkspaceClient.decode(AgentStatusReply.self, output: .init(
            status: 1, stdout: Data(agentJSON.utf8), stderr: Data()))
        let first = status.agents.first
        expect(first?.id == "next-agent" && first?.supportedScopes == [.global], "decode unlisted Agent and scopes")
        expect(first?.preferredScope(integration: nil) == nil,
               "global only requires an explicit choice with project default")
        expect(first?.preferredScope(integration: .init(enabled: false, scope: .global)) == .global,
               "honor the recorded per-Agent scope")
        expect(status.legacyMagpieDetected && status.issues == ["Project unsupported"], "keep partial Agent status and errors")
        expect(status.mirrorWarnings == ["/mirrors/broken · Missing binding"], "mirror warnings stay separate from failures")
        let created = try decode(WorkspaceCreateResult.self, """
        {"version":1,"id":"x","name":"remote-lab-data","serverName":"Lab","probeHost":"lab","remotePath":"/data",
         "mirrorPath":"/mirrors/data","cachePath":"/mirrors/data/cache","sandbox":"read-only","createdAt":"today",
         "docsError":"SSH unavailable","agentSync":\(agentJSON)}
        """)
        expect(created.workspace.localPath == "/mirrors/data" && created.workspace.sandbox == "read-only",
               "map CLI mirror path to saved config")
        expect(created.docsError == "SSH unavailable" && created.agentSync?.issues == ["Project unsupported"],
               "retain both nonfatal create results")
        let detached = try decode(WorkspaceOperationResult.self, """
        {"mirrorPath":"/mirrors/data","freedBytes":140,"agentDetach":\(agentJSON)}
        """)
        expect(detached.agentDetach?.schemaVersion == 1 && detached.freedBytes == 140, "decode nested detach report")
        let lifecycleError = """
        {"ok":false,"error":{"code":"CONFIG_IO","message":"Unable to access Agent config"}}
        """
        let refreshed = try decode(WorkspaceOperationResult.self, """
        {"mirrorPath":"/mirrors/data","agentSync":\(lifecycleError)}
        """)
        expect(refreshed.agentSync?.issues == ["Unable to access Agent config"],
               "lifecycle errors still decode alongside a successful mirror operation")
        do {
            let output = WorkspaceProcess.Output(status: 1, stdout: Data("""
            {"ok":false,"error":"Detach failed","agentDetach":\(lifecycleError)}
            """.utf8), stderr: Data())
            _ = try WorkspaceClient.decode(WorkspaceOperationResult.self, output: output)
            expect(false, "failed detach should stop deletion")
        } catch {
            expect(error.localizedDescription == "Detach failed · Unable to access Agent config",
                   "show the reason deletion was stopped")
        }
        do {
            let output = WorkspaceProcess.Output(status: 1, stdout: Data(
                #"{"error":{"code":"BAD_ARGUMENT","message":"Unknown agent"}}"#.utf8), stderr: Data())
            _ = try WorkspaceClient.decode(AgentStatusReply.self, output: output)
            expect(false, "invalid Agent command should throw")
        } catch {
            expect(error.localizedDescription == "Unknown agent", "use structured Agent CLI error")
        }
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
