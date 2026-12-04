import Foundation

func runServerPruneTests() {
    var checks = 0
    func expect(_ condition: @autoclosure () -> Bool, _ message: String) {
        checks += 1
        guard condition() else { fatalError("FAIL server: " + message) }
    }
    let folder = FileManager.default.temporaryDirectory
        .appendingPathComponent("ferret-server-\(UUID().uuidString)", isDirectory: true)
    try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
    defer { try? FileManager.default.removeItem(at: folder) }
    let path = folder.appendingPathComponent("config.json").path

    // 混合格式：保留旧服务器 + workspaces / mirrorRoot / magpieScope。
    let mixed = #"""
    {"sshHost":"tunnel","desktopHost":"lab","mirrorRoot":"~/Mirrors","magpieScope":"project",
     "workspaces":[{"id":"w1","name":"remote-lab","serverName":"Lab","probeHost":"lab",
                    "remotePath":"/data","localPath":"/tmp/remote-lab","sandbox":"workspace-write"}]}
    """#
    try? mixed.write(toFile: path, atomically: true, encoding: .utf8)
    let loaded = loadConfigResult(at: path)
    expect(loaded.error == nil && loaded.config.servers.count == 1, "mixed config keeps legacy server")
    expect(loaded.config.servers[0].probeHost == "lab" && loaded.config.servers[0].sshHost == "tunnel",
           "mixed config keeps both aliases")
    expect(loaded.config.workspaces?.count == 1 && loaded.config.mirrorRoot == "~/Mirrors"
           && loaded.config.magpieScope == "project", "mixed config keeps modern records")
    try? writeConfig(loaded.config, to: path)
    let roundTrip = loadConfigResult(at: path)
    expect(roundTrip.error == nil && roundTrip.config.workspaces?.count == 1
           && roundTrip.config.servers.count == 1, "mixed config round trips")

    // 缺 servers 但有现代记录：暂停保存且不丢记录。
    let orphan = #"""
    {"workspaces":[{"id":"w2","name":"remote-other","serverName":"Lab","probeHost":"lab",
                    "remotePath":"/other","localPath":"/tmp/remote-other"}]}
    """#
    try? orphan.write(toFile: path, atomically: true, encoding: .utf8)
    let orphanResult = loadConfigResult(at: path)
    expect(orphanResult.error != nil && orphanResult.config.workspaces?.count == 1
           && orphanResult.config.servers.isEmpty, "orphan modern config is read-only")

    // 同一 probeHost 的两条旧记录：按索引编辑/删除，不误伤另一条。
    let first = SavedServer(name: "A", sshHost: "tunnel-a", probeHost: "same")
    let second = SavedServer(name: "B", sshHost: "tunnel-b", probeHost: "same")
    let duplicate = AppConfig(servers: [first, second], selected: 1)
    var renamed = second
    renamed.name = "B2"
    switch ServerConfigPlan.saving(config: duplicate, server: renamed, editingIndex: 1,
                                   original: second, creatingHost: nil) {
    case .failure(let error): expect(false, "rename failed: \(error.message)")
    case .success(let candidate):
        expect(candidate.servers.count == 2 && candidate.servers[1].name == "B2"
               && candidate.servers[1].sshHost == "tunnel-b"
               && candidate.servers[0].name == "A" && candidate.servers[0].sshHost == "tunnel-a",
               "rename by index preserves the other duplicate")
    }
    switch ServerConfigPlan.removing(config: duplicate, at: 0, original: first) {
    case .failure(let error): expect(false, "remove failed: \(error.message)")
    case .success(let candidate):
        expect(candidate.servers.count == 1 && candidate.servers[0].name == "B"
               && candidate.servers[0].sshHost == "tunnel-b", "remove only the selected duplicate")
    }
    if case .success = ServerConfigPlan.removing(config: duplicate, at: 1, original: first) {
        expect(false, "stale identity must not delete")
    } else {
        expect(true, "stale identity rejected")
    }

    // 创建镜像与编辑交错：旧别名有绑定或正在创建时禁止修改。
    let workspace = RemoteWorkspace(id: "w1", name: "remote-lab", serverName: "A",
                                    probeHost: "same", remotePath: "/data", localPath: "/tmp/a")
    var boundConfig = duplicate
    boundConfig.workspaces = [workspace]
    expect(ServerConfigPlan.lockedHost(config: boundConfig, index: 0, creatingHost: nil),
           "workspace binding locks host")
    expect(ServerConfigPlan.hostChangeError(config: boundConfig, index: 0, newHost: "other",
                                            creatingHost: nil) != nil, "bound host change rejected")
    expect(ServerConfigPlan.lockedHost(config: duplicate, index: 0, creatingHost: "same"),
           "in-flight create locks host")
    expect(ServerConfigPlan.hostChangeError(config: duplicate, index: 0, newHost: "other",
                                            creatingHost: "same") != nil, "in-flight host change rejected")
    expect(ServerConfigPlan.hostChangeError(config: duplicate, index: 0, newHost: "same",
                                            creatingHost: nil) == nil, "same host remains editable")
    var changed = first
    changed.probeHost = "other"
    if case .success = ServerConfigPlan.saving(config: boundConfig, server: changed, editingIndex: 0,
                                               original: first, creatingHost: nil) {
        expect(false, "late workspace binding must block save")
    } else {
        expect(true, "late workspace binding rejected")
    }
    if case .success = ServerConfigPlan.saving(config: duplicate, server: changed, editingIndex: 0,
                                               original: first, creatingHost: "same") {
        expect(false, "in-flight create must block save")
    } else {
        expect(true, "in-flight create rejected")
    }
    var nameOnly = first
    nameOnly.name = "A2"
    switch ServerConfigPlan.saving(config: duplicate, server: nameOnly, editingIndex: 0,
                                   original: first, creatingHost: nil) {
    case .failure(let error): expect(false, "name-only failed: \(error.message)")
    case .success(let candidate):
        expect(candidate.servers[0].sshHost == "tunnel-a", "name-only keeps compat sshHost")
    }

    // 保存成功/失败只提交一次（生产提交包装）。
    var submissions = 0
    expect(ServerConfigPlan.submitting(first, save: { _ in submissions += 1; return nil }) == nil
           && submissions == 1, "successful save returns nil once")
    submissions = 0
    expect(ServerConfigPlan.submitting(first, save: { _ in submissions += 1; return "错误" }) == "错误"
           && submissions == 1, "failed save returns error once")

    print("PASS: \(checks) server prune checks")
}
