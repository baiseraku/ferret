import Cocoa

enum LiquidGlassFixture {
    static let now = Date(timeIntervalSince1970: 1_796_364_000)
    static let windowSizes = [NSSize(width: 1000, height: 700), NSSize(width: 780, height: 460)]
    static let agentPanelSize = NSSize(width: 560, height: 380)

    static func window(appearance: NSAppearance) -> AppDelegate {
        var config = AppConfig()
        config.servers = [
            SavedServer(name: "研究工作站", sshHost: "research-gpu", probeHost: "research-gpu"),
            SavedServer(name: "训练节点", sshHost: "lab-gpu-01", probeHost: "lab-gpu-01"),
            SavedServer(name: "备份服务器", sshHost: "lab-backup", probeHost: "lab-backup"),
        ]
        config.mirrorRoot = NSHomeDirectory() + "/FerretWorkspaces"
        let names = ["ferret", "research-tools", "single-cell-atlas"]
        config.workspaces = names.map { name in
            RemoteWorkspace(id: name, name: name, serverName: "研究工作站", probeHost: "research-gpu",
                            remotePath: "/home/research/projects/\(name)",
                            localPath: config.workspaceMirrorRoot + "/research-gpu/\(name)")
        }
        let target = AppDelegate(result: ConfigLoadResult(config: config, error: nil))
        target.window.appearance = appearance
        target.window.title = "Ferret"
        target.buildUI()
        target.sshReachable = true
        target.sshPreview = SSHConfigPreview(hostName: "research.example", user: "research", port: 22,
                                            identityFile: "~/.ssh/id_ed25519")
        target.proxyResult = proxy
        target.workspaceStats = config.workspaces?.enumerated().map { index, workspace in
            let bytes = Int64(5 - index) * 4_280_000_000
            return MirrorStats(mirrorPath: workspace.localPath, exists: true,
                               logicalBytes: bytes, allocatedBytes: bytes + 1_000_000,
                               cacheBytes: bytes / 16, cacheFileCount: 120 - index,
                               metaBytes: 40_000, totalFileCount: 380 - index)
        }
        target.workspaceAgentStatus = agentStatus
        target.reloadServerUI()
        target.updateSSHUI()
        target.updateProxyUI()
        target.showAction("已刷新 3 个镜像的大小")
        return target
    }

    static func agentPanel(appearance: NSAppearance, extraAgent: Bool = false) -> AgentManagementController {
        let panel = AgentManagementController()
        panel.window?.appearance = appearance
        panel.content.render(status: extraAgent ? makeAgentStatus(extraAgent: true) : agentStatus,
                             integrations: [:], busy: false)
        return panel
    }

    static func popover(appearance: NSAppearance, short: Bool) throws -> QuotaPopoverViewController {
        let content = QuotaPopoverViewController(now: { now })
        content.screenHeight = short ? 460 : 900
        content.view.appearance = appearance
        let connection = short
            ? ProxyHealthResult(kind: .unreachable, modeLabel: "手动代理 http://127.0.0.1:7897/long/example",
                                summaryText: "代理不通", detailText: "连接超时", latencyMs: nil, checkedAt: now)
            : proxy
        content.updateConnection(serverName: "研究工作站", sshText: "SSH 正常", sshOK: true, proxy: connection)
        content.apply(try JSONDecoder().decode(QuotaSnapshot.self, from: Data(quotaJSON.utf8)))
        content.testLayout()
        return content
    }

    private static let proxy = ProxyHealthResult(kind: .reachable, modeLabel: "系统代理",
        summaryText: "系统代理可用", detailText: "HTTP 200", latencyMs: 42, checkedAt: now)

    private static let agentStatus = makeAgentStatus()

    static func makeAgentStatus(extraAgent: Bool = false, agyManagement: Bool = false) -> AgentStatusReply {
        func row(_ id: String, _ name: String, installed: Bool = true, enabled: Bool = false,
                 project: Bool = true, message: String = "", legacy: Bool = false) -> [String: Any] {
            let scope: Any = enabled ? "project" as Any : NSNull()
            return ["id": id, "name": name, "installed": installed, "enabled": enabled,
                    "supportedScopes": project ? ["project", "global"] : ["global"],
                    "defaultScope": project ? "project" as Any : NSNull(),
                    "mcpScope": scope, "hookScope": scope,
                    "syncedMirrors": enabled ? 3 : 0, "totalMirrors": 3,
                    "detail": ["code": message.isEmpty ? "OK" : "TRUST_REQUIRED",
                               "message": message, "runtimeState": message.isEmpty ? "unknown" : "pendingTrust"],
                    "legacyMagpieDetected": legacy,
                    "features": ["manage": [
                        "name": "ferret-manage", "title": "本机管理", "enabled": id == "codex" || (id == "antigravity" && agyManagement),
                        "supportedScopes": ["global"], "defaultScope": "global",
                        "detail": ["code": "OK", "message": ""],
                    ], "preview": [
                        "name": "ferret-preview", "title": "文件预览 MCP", "enabled": id == "codex",
                        "supportedScopes": ["global"], "defaultScope": "global",
                        "detail": ["code": "OK", "message": ""],
                    ]]]
        }

        var agents = [row("antigravity", "Antigravity", enabled: true),
                      row("codex", "Codex", enabled: true, message: "待审核项目 Hook", legacy: true),
                      row("dsh", "DSH", project: false), row("minimax", "MiniMax Code"),
                      row("zcode", "ZCode", installed: false)]
        if extraAgent { agents.append(row("fixture-extra", "Workbench")) }
        let data = try! JSONSerialization.data(withJSONObject: [
            "schemaVersion": 1, "ok": true, "defaultScope": "project", "agents": agents,
            "legacyMagpieDetected": true, "results": [],
        ])
        return try! JSONDecoder().decode(AgentStatusReply.self, from: data)
    }

    private static let quotaJSON = #"""
    {"schemaVersion":2,"generatedAt":"2026-12-04T06:00:00Z","cards":[
      {"id":"deepseek","agentId":"dsh","title":"DeepSeek","requireLiveVerification":false,"emptyMessage":"暂无余额数据","status":"fresh","source":"deepseekOfficial","sampledAt":"2026-12-04T05:58:00Z","checkedAt":"2026-12-04T05:58:00Z","payload":{"accountAvailable":true,"balances":[{"currency":"CNY","total":"61.93","details":[{"label":"充值","value":"59.63"},{"label":"赠金","value":"2.30"}]}],"subscription":null,"notices":[],"windowGroups":[]},"fromCache":false},
      {"id":"codex","agentId":"codex","title":"Codex","requireLiveVerification":false,"emptyMessage":"暂无额度数据","status":"fresh","source":"codexUsage","plan":"plus","sampledAt":"2026-12-04T05:58:00Z","checkedAt":"2026-12-04T05:58:00Z","payload":{"accountAvailable":null,"balances":[],"subscription":{"expiresAt":"2026-12-22T07:30:00Z","renewsAt":"2027-01-22T07:30:00Z","fromToken":null},"notices":[],"windowGroups":[{"id":"default","label":null,"layout":"stack","windows":[{"id":"w1","kind":"5h","label":"5 小时","durationSeconds":18000,"remainingPercent":40,"resetsAt":"2026-12-04T07:30:00Z","limitState":"limited","remainingCount":null,"totalCount":null,"countUnit":null,"statusText":null,"notes":[],"showDuration":true},{"id":"w2","kind":"weekly","label":"周","durationSeconds":604800,"remainingPercent":78,"resetsAt":"2026-12-09T07:30:00Z","limitState":"limited","remainingCount":null,"totalCount":null,"countUnit":null,"statusText":null,"notes":[],"showDuration":true}]}]},"fromCache":false},
      {"id":"agy","agentId":"antigravity","title":"Antigravity","requireLiveVerification":false,"emptyMessage":"暂无额度数据","status":"fresh","source":"agyUsage","sampledAt":"2026-12-04T05:58:00Z","checkedAt":"2026-12-04T05:58:00Z","payload":{"accountAvailable":null,"balances":[],"subscription":null,"notices":[],"windowGroups":[{"id":"gemini","label":"Gemini","layout":"columns","windows":[{"id":"g1","kind":"5h","label":"5 小时","durationSeconds":18000,"remainingPercent":85,"resetsAt":"2026-12-04T07:30:00Z","limitState":"limited","remainingCount":null,"totalCount":null,"countUnit":null,"statusText":null,"notes":[],"showDuration":true},{"id":"g2","kind":"weekly","label":"周","durationSeconds":604800,"remainingPercent":70,"resetsAt":"2027-12-31T23:59:00Z","limitState":"limited","remainingCount":null,"totalCount":null,"countUnit":null,"statusText":null,"notes":[],"showDuration":true}]},{"id":"claude-gpt","label":"Claude/GPT","layout":"columns","windows":[{"id":"c1","kind":"5h","label":"5 小时","durationSeconds":18000,"remainingPercent":42,"resetsAt":"2026-12-04T09:00:00Z","limitState":"limited","remainingCount":null,"totalCount":null,"countUnit":null,"statusText":null,"notes":[],"showDuration":true},{"id":"c2","kind":"weekly","label":"周","durationSeconds":604800,"remainingPercent":64,"resetsAt":"2026-12-09T07:30:00Z","limitState":"limited","remainingCount":null,"totalCount":null,"countUnit":null,"statusText":null,"notes":[],"showDuration":true}]}]},"fromCache":false},
      {"id":"minimax","agentId":"minimax","title":"MiniMax","requireLiveVerification":true,"emptyMessage":"暂无周额度","status":"fresh","source":"minimaxTokenPlan","sampledAt":"2026-12-04T05:58:00Z","checkedAt":"2026-12-04T05:58:00Z","payload":{"accountAvailable":null,"balances":[],"subscription":null,"notices":[{"text":"图像 · 当前套餐未包含","tone":"muted"}],"windowGroups":[{"id":"default","label":null,"layout":"stack","windows":[{"id":"group-1","kind":"weekly","label":"文本 · 周","durationSeconds":604800,"remainingPercent":70,"resetsAt":"2026-12-09T07:30:00Z","limitState":"limited","remainingCount":700,"totalCount":1000,"countUnit":"额度单位","statusText":null,"notes":["×1.5 周倍率"],"showDuration":false}]}]},"sampleStyle":"previousWhenCached","fromCache":false}
    ]}
    """#
}

func uiDescendants(_ view: NSView) -> [NSView] {
    [view] + view.subviews.flatMap(uiDescendants)
}

// Standalone harness for layout and appearance checks.
final class AgentManagementController: NSWindowController {
    let content = AgentManagementView()

    init() {
        let sheet = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 560, height: 380),
                             styleMask: [.titled], backing: .buffered, defer: false)
        sheet.title = "Agent 集成管理"
        super.init(window: sheet)
        let material = installWindowMaterial(in: sheet, material: .sheet)
        pinView(content, in: material, horizontal: 0, vertical: 0)
        content.onClose = { [weak sheet] in
            guard let sheet, let parent = sheet.sheetParent else { return }
            parent.endSheet(sheet)
        }
    }

    required init?(coder: NSCoder) { fatalError() }
}
