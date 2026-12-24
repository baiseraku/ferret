import Cocoa

final class AppDelegate: NSObject, NSApplicationDelegate, NSWindowDelegate {
    let window = FerretWindow(contentRect: NSRect(x: 0, y: 0, width: 1000, height: 700),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView],
                          backing: .buffered, defer: false)
    var config: AppConfig
    var configLoadError: String?

    let serverListStack = NSStackView()
    let headerName = NSTextField(labelWithString: "")
    let headerHost = NSTextField(labelWithString: "")
    let headerHostChip = GlassSurface(radius: GlassRadius.badge, clear: true)
    let headerSub = NSTextField(labelWithString: "")
    let statusPill = GlassSurface(radius: 11, clear: true)
    let statusDot = AdaptiveView()
    let statusLabel = NSTextField(labelWithString: "检查 SSH…")
    let actionLabel = NSTextField(labelWithString: "")
    var serverActionButtons: [NSButton] = []

    let proxyDot = AdaptiveView()
    let proxySummary = NSTextField(labelWithString: "尚未检查")
    let proxyModeLabel = NSTextField(labelWithString: "自动")
    var proxyResult: ProxyHealthResult?
    var proxyInFlight = false
    var proxyPending = false
    var proxyVersion = 0
    var proxyTimer: Timer?

    var sshReachable: Bool?
    var sshDetail = ""
    var sshRequest = UUID()
    var sshPreview: SSHConfigPreview?
    var sshPreviewError = ""
    var sshPreviewRequest = UUID()
    var isSleeping = false

    var workspaceView: WorkspaceSettingsView?
    let workspaceClient = WorkspaceClient()
    var workspaceSizeRequest = UUID()
    var workspaceStats: [MirrorStats]?
    var workspaceStatsError: String?
    var workspaceAgentRequest = UUID()
    var workspaceAgentStatus: AgentStatusReply?
    var workspaceAgentError: String?
    var workspaceAgentLoading = false
    weak var helperPage: HelperDashboard?
    weak var helperButton: TintButton?
    var cleanupTimer: Timer?
    var maintainingHerdr = false
    weak var workspacePage: NSView?
    weak var mcpSettings: AgentManagementView?
    weak var settingsButton: NSButton?
    let annotationStore = PreviewAnnotationStore()
    lazy var previewPanel: PreviewPanelController = {
        let panel = PreviewPanelController(annotationStore: annotationStore)
        panel.onItemsChange = { [weak self] count in
            self?.statusBar?.setPreviewActive(count > 0, count: count)
        }
        return panel
    }()
    lazy var management = ManagementBridge(app: self)
    lazy var previewIPC = PreviewIPCServer { [weak self] request in
        self?.previewPanel.receive(request) ?? PreviewReply.failure("UNAVAILABLE", "预览面板不可用。").encoded
    }
    var workspaceBusy = false
    var workspaceCreatingHost: String?
    var remoteDirPicker: RemoteDirPickerController?
    var serverForm: ServerFormController?
    var statusBar: StatusBarController?
    let quotaClient = QuotaClient()
    var quotaRefreshTimer: Timer?
    private var quotaReader: Process?
    private var quotaBridge: Process?

    private func launchQuotaService(_ name: String, arguments: [String] = []) -> Process? {
        guard let script = Bundle.main.resourceURL?.appendingPathComponent("quota/\(name).py") else {
            return nil
        }
        let process = Process()
        process.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
        process.arguments = ["-I", "-B", script.path] + arguments
        process.standardInput = Pipe()
        do {
            try process.run()
            return process
        } catch {
            NSLog("Ferret quota %@: %@", name, error.localizedDescription)
            return nil
        }
    }

    func syncQuotaBridge() {
        (quotaBridge?.standardInput as? Pipe)?.fileHandleForWriting.closeFile()
        quotaBridge = nil
        if loadConfigResult().config.collaborationMode == "t3code" {
            quotaBridge = launchQuotaService("t3_bridge")
        }
    }

    let codexSwitchClient = CodexSwitchClient()
    lazy var codexMonitor = CodexQuotaMonitor(client: codexSwitchClient)
    lazy var codexCoordinator = CodexSwitchCoordinator(client: codexSwitchClient)
    lazy var codexAlertPanel: CodexAlertPanel = {
        let panel = CodexAlertPanel(coordinator: codexCoordinator)
        panel.onDismiss = { [weak self] alerts in
            self?.codexMonitor.ledger.dismiss(alerts)
        }
        return panel
    }()
    var presentingWindow = false
    var hideDockWhenWindowHidden: Bool {
        get { UserDefaults.standard.bool(forKey: "hideDockWhenWindowHidden") }
        set { UserDefaults.standard.set(newValue, forKey: "hideDockWhenWindowHidden") }
    }
    var dockMenuItem: NSMenuItem?

    var currentServerIndex: Int? {
        guard !config.servers.isEmpty else { return nil }
        return min(max(config.selected, 0), config.servers.count - 1)
    }

    var current: SavedServer? {
        currentServerIndex.map { config.servers[$0] }
    }

    init(result: ConfigLoadResult = loadConfigResult()) {
        config = result.config
        configLoadError = result.error
        super.init()
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        UserDefaults.standard.register(defaults: ["hideDockWhenWindowHidden": true])
        let previewBackground = CommandLine.arguments.contains("--preview-background")
        NSApp.setActivationPolicy(previewBackground && hideDockWhenWindowHidden ? .accessory : .regular)
        switch ProcessInfo.processInfo.environment["FERRET_APPEARANCE"] {
        case "light": NSApp.appearance = NSAppearance(named: .aqua)
        case "dark": NSApp.appearance = NSAppearance(named: .darkAqua)
        default: break
        }
        scheduleHelperCleanup()
        buildMenu()
        buildUI()
        window.delegate = self
        window.title = "Ferret"
        window.isRestorable = false
        window.center()
        fitOnScreen()
        if !previewBackground {
            window.makeKeyAndOrderFront(nil)
            window.orderFrontRegardless()
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.6) { [weak self] in self?.fitOnScreen() }
        buildStatusBar()
        wireCodexSwitch()
        startQuotaRefresh()
        quotaReader = launchQuotaService("reader", arguments: ["--serve"])
        syncQuotaBridge()
        do { try management.listener.start() }
        catch { NSLog("Ferret management socket: %@", error.localizedDescription) }
        do { try previewIPC.start() }
        catch { NSLog("Ferret preview socket: %@", error.localizedDescription) }
        reloadServerUI()
        refreshSSHPreview()
        refreshSSHStatus()
        refreshWorkspaceSizes()
        refreshWorkspaceAgentStatus()
        refreshProxy()
        updateProxyTimer()

        let center = NSWorkspace.shared.notificationCenter
        center.addObserver(self, selector: #selector(onSystemSleep), name: NSWorkspace.willSleepNotification, object: nil)
        center.addObserver(self, selector: #selector(onSystemWake), name: NSWorkspace.didWakeNotification, object: nil)

        if let error = configLoadError, !previewBackground {
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) { [weak self] in
                guard let self else { return }
                self.showAction("配置文件损坏，已暂停保存", detail: error)
                let alert = NSAlert()
                alert.alertStyle = .warning
                alert.messageText = "无法读取 Ferret 配置"
                alert.informativeText = error
                alert.addButton(withTitle: "好")
                alert.runModal()
            }
        }
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        onShowWindow()
        return true
    }

    @discardableResult
    func persistConfig(_ candidate: AppConfig) -> String? {
        if let error = configLoadError { return "配置不可写：\(error)" }
        do {
            config = try saveConfigPreservingAgents(candidate)
            return nil
        } catch {
            return "无法保存配置：\(error.localizedDescription)"
        }
    }

    func fitOnScreen() {
        let window = self.window
        guard let screen = NSScreen.screens.first(where: { $0.visibleFrame.intersects(window.frame) }) ?? NSScreen.main else { return }
        let visible = screen.visibleFrame
        var frame = window.frame
        let minimum = window.frameRect(forContentRect: NSRect(origin: .zero, size: window.contentMinSize)).size
        frame.size.width = min(frame.width, max(minimum.width, visible.width - 40))
        frame.size.height = min(frame.height, max(minimum.height, visible.height - 40))
        if frame.maxX > visible.maxX - 20 { frame.origin.x = visible.maxX - frame.width - 20 }
        if frame.minX < visible.minX + 20 { frame.origin.x = visible.minX + 20 }
        if frame.maxY > visible.maxY - 20 { frame.origin.y = visible.maxY - frame.height - 20 }
        if frame.minY < visible.minY + 20 { frame.origin.y = visible.minY + 20 }
        window.setFrame(frame, display: true)
    }
}
