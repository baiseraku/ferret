import Cocoa

final class HelperDashboard: NSView {
    override var isFlipped: Bool { true }
    private let title = NSTextField(labelWithString: "Agent 协作")
    private let recovery = NSTextField(labelWithString: "")
    var onModeChanged: (() -> Void)?
    private let mode = CollaborationSlider()
    private let placeholder = CollaborationPlaceholder()
    private var modeNotice: String?
    private let teams = NSPopUpButton()
    private let launch = NSButton(checkboxWithTitle: "自动启动 ChatGPT 桌面端", target: nil, action: nil)
    private let graph = HelperGraph()
    private let diagram = TimelineViewport()
    private let latest = NSButton(title: "回到现在", target: nil, action: nil)
    private let divider = NSBox()
    private let caption = NSTextField(labelWithString: "协作消息")
    private let status = NSTextField(labelWithString: "")
    private let history = NSScrollView()
    private let cards = MessageCards()
    private let recipients = NSPopUpButton()
    private let message = NSTextField()
    private lazy var send = makeTintButton("发送", symbol: "paperplane", target: self,
                                           action: #selector(post), height: 28, flexibleWidth: true)
    private var timer: Timer?
    private var pollDelay: TimeInterval = 5
    private var previousResponse: Data?

    static func nextDelay(previous: TimeInterval, unchanged: Bool, active: Bool) -> TimeInterval {
        active || !unchanged ? 5 : min(previous * 2, 30)
    }
    private var key: String?
    private var current: Collaboration?
    private var reading = false
    private var writing = false
    private var generation = 0
    private var drafts = [String: String]()
    private var draftKey: String { (key ?? "") + graph.selected }

    init() {
        super.init(frame: .zero)
        recovery.font = .systemFont(ofSize: 12)
        recovery.textColor = .secondaryLabelColor
        recovery.alignment = .right
        title.font = .systemFont(ofSize: 20, weight: .semibold)
        caption.font = .systemFont(ofSize: 13, weight: .semibold)
        launch.font = .systemFont(ofSize: 12)
        launch.target = self
        launch.action = #selector(toggle)
        mode.target = self
        mode.action = #selector(selectCollaborationMode)
        addSubview(placeholder)
        teams.target = self
        teams.action = #selector(pickTeam)
        recipients.target = self
        recipients.action = #selector(pickRecipient)
        graph.choose = { [weak self] id in
            guard let self, self.recipients.isEnabled else { return }
            self.recipients.select(self.recipients.itemArray.first { ($0.representedObject as? String) == id })
            self.pickRecipient()
        }
        graph.changeLink = { [weak self] a, b, existing in
            guard let self, let key = self.key, !self.writing, self.current?.key == key else { return }
            var args: [String: Any] = ["key": key, "pair": [a, b]]
            if let existing { args["disconnect"] = existing }
            self.submit(args, posting: false)
        }
        diagram.documentView = graph
        for scroll in [diagram, history] {
            scroll.drawsBackground = false
            scroll.borderType = .noBorder
            scroll.hasVerticalScroller = true
            scroll.autohidesScrollers = true
        }
        history.documentView = cards
        latest.controlSize = .small
        latest.target = self
        latest.action = #selector(goLive)
        latest.isHidden = true
        diagram.timeline.onChange = { [weak self] in
            guard let self else { return }
            self.graph.needsDisplay = true
            self.latest.isEnabled = self.diagram.timeline.pinnedEnd != nil
        }
        divider.boxType = .separator
        status.font = .systemFont(ofSize: 12)
        status.textColor = .secondaryLabelColor
        status.alignment = .right
        message.placeholderString = "留言，下次查收时可见"
        message.bezelStyle = .roundedBezel
        message.target = self
        message.action = #selector(post)
        message.usesSingleLineMode = true
        for view in [title, recovery, mode, teams, launch, diagram, diagram.timeline, latest, divider, caption, status, history, recipients, message, send] {
            view.translatesAutoresizingMaskIntoConstraints = true
            addSubview(view)
        }
        controls()
    }
    required init?(coder: NSCoder) { fatalError() }

    override func layout() {
        super.layout()
        let w = bounds.width - 20
        let h = bounds.height
        guard w > 300, h > 220 else { return }
        title.frame = NSRect(x: 10, y: 0, width: 170, height: 30)
        recovery.frame = NSRect(x: 164, y: 7, width: w - 375, height: 20)
        launch.frame = NSRect(x: w - 202, y: 4, width: 212, height: 22)
        let sliderWidth = min(318, max(260, w * 0.52))
        mode.frame = NSRect(x: 10, y: 39, width: sliderWidth, height: 30)
        teams.frame = NSRect(x: sliderWidth + 19, y: 41, width: w - sliderWidth - 7, height: 26)
        placeholder.frame = NSRect(x: 10, y: (h - 82) / 2, width: w, height: 130)
        let bar: CGFloat = diagram.timeline.hasHistory ? 24 : 0
        let available = min(h - 256 - bar, floor((h - 104) * 0.64))
        graph.spacing = h < 500 ? 48 : 52
        if graph.leader != nil && h < 500 { graph.spacing = 41 }
        let rows = floor((available - graph.headerHeight) / graph.spacing)
        let height = min(graph.requiredHeight, max(126, rows * graph.spacing + graph.headerHeight))
        diagram.frame = NSRect(x: 10, y: 76, width: w, height: height)
        graph.setFrameSize(NSSize(width: diagram.contentSize.width, height: graph.requiredHeight))
        diagram.timeline.frame = NSRect(x: 10, y: diagram.frame.maxY + 6, width: w - 84, height: 13)
        latest.frame = NSRect(x: w - 65, y: diagram.frame.maxY + 2, width: 78, height: 23)
        let y = diagram.frame.maxY + bar + 9
        divider.frame = NSRect(x: 10, y: y, width: w, height: 1)
        if !placeholder.isHidden {
            status.frame = NSRect(x: 10, y: h - 36, width: w, height: 20)
            return
        }
        caption.frame = NSRect(x: 10, y: y + 12, width: 100, height: 19)
        status.frame = NSRect(x: 110, y: y + 12, width: w - 100, height: 19)
        history.frame = NSRect(x: 10, y: y + 34, width: w, height: max(0, h - y - 82))
        cards.resize()
        recipients.frame = NSRect(x: 8, y: h - 38, width: 145, height: 26)
        message.frame = NSRect(x: 158, y: h - 38, width: w - 234, height: 26)
        send.frame = NSRect(x: w - 66, y: h - 39, width: 76, height: 28)
    }

    @objc private func goLive() { diagram.timeline.move(to: diagram.timeline.now) }

    func show() {
        timer?.invalidate()
        previousResponse = nil
        pollDelay = 5
        isHidden = false
        refresh()
        timer = Timer.scheduledTimer(withTimeInterval: 5, repeats: true) { [weak self] _ in
            if self?.current?.selection.managed != false, self?.window?.occlusionState.contains(.visible) == true { self?.refresh() }
        }
    }

    func hide() {
        timer?.invalidate()
        timer = nil
        previousResponse = nil
        isHidden = true
    }

    @objc private func selectCollaborationMode() {
        guard !writing else { return }
        status.stringValue = "正在应用协作模式…"
        graph.drag = nil
        submit(["mode": mode.selection.rawValue], posting: false)
    }

    private func controls() {
        mode.isEnabled = !writing
        launch.isEnabled = !writing && current != nil
        teams.isEnabled = !writing && key != nil
        let active = !writing && key != nil && key == current?.key
        graph.locked = !active
        recipients.isEnabled = active
        let item = ([graph.leader].compactMap { $0 } + graph.members).first { $0.id == graph.selected }
        let herdr = current?.core != nil
        let available = active && (!herdr || item?.canSend == true)
        if herdr {
            message.placeholderString = available ? "发送并启动一轮对话" : "仅可发送给空闲 Agent"
        } else { message.placeholderString = "留言，下次查收时可见" }
        message.isEnabled = available
        send.isEnabled = available
    }

    @objc private func pickTeam() {
        drafts[draftKey] = message.stringValue
        graph.drag = nil
        key = teams.selectedItem?.representedObject as? String
        status.stringValue = "读取中…"
        generation += 1
        controls()
        refresh()
    }

    @objc private func pickRecipient() {
        drafts[draftKey] = message.stringValue
        graph.selected = recipients.selectedItem?.representedObject as? String ?? "agy"
        message.stringValue = drafts[draftKey] ?? ""
        status.stringValue = ""
        controls()
        if message.isEnabled { window?.makeFirstResponder(message) }
    }

    @objc private func toggle() {
        submit([current?.core == nil ? "launch" : "autoKeep": launch.state == .on], posting: false)
    }

    @objc private func post() {
        guard let key, send.isEnabled else { return }
        let body = message.stringValue.trimmingCharacters(in: .whitespacesAndNewlines)
        guard (1...4000).contains(body.unicodeScalars.count) else {
            status.stringValue = "请输入 1 至 4000 字"
            return
        }
        submit(["key": key, "to": graph.selected, "text": body], posting: true)
    }

    private func submit(_ args: [String: Any], posting: Bool) {
        guard let request = try? JSONSerialization.data(withJSONObject: args) else { return }
        let switching = args["mode"] != nil
        let linking = args["pair"] != nil
        let disconnecting = args["disconnect"] != nil
        generation += 1
        previousResponse = nil
        writing = true
        controls()
        DispatchQueue.global(qos: .userInitiated).async {
            let result = Result { try HelperBridge.run(request, timeout: posting ? 80 : 25) }
            let response = try? result.get()
            let failure: String
            if case .failure(let error as HelperBridge.Failure) = result {
                failure = error.message
            } else {
                failure = "操作未确认，请核对"
            }
            let receipt = response.flatMap { try? JSONDecoder().decode([String: Bool].self, from: $0) }
            let ok = posting ? receipt?["sent"] == true : response != nil
            let delivered = receipt?["logged"] == false ? "已投递，记录未保存" : "已投递"
            DispatchQueue.main.async {
                self.writing = false
                if posting && ok {
                    self.drafts[self.draftKey] = nil
                    self.message.stringValue = ""
                }
                self.status.stringValue = ok ? (posting ? delivered : "") : failure
                if switching {
                    if ok {
                        self.modeNotice = self.mode.selection == .t3code
                            ? "T3 Code 启动设置将在下次启动 Agent 时生效"
                            : "已配置技能和 MCP，请重开 Agent 会话"
                        let result = response.flatMap { try? JSONDecoder().decode([String: String].self, from: $0) }
                        switch result?["coreStop"] {
                        case "stopped": self.modeNotice = "已切换模式并关闭 Herdr Core"
                        case "unconfirmed": self.modeNotice = "模式已切换，未确认 Herdr Core 关闭，请检查后重新点选"
                        default: break
                        }
                        self.onModeChanged?()
                        self.current = nil
                        self.drafts[self.draftKey] = self.message.stringValue
                        self.key = nil
                        self.status.stringValue = "正在加载协作页…"
                    } else {
                        self.mode.selection = self.current?.selection ?? .herdr
                        self.status.toolTip = failure
                    }
                }
                if linking && ok {
                    self.status.stringValue = !disconnecting ? "已连接，双方空闲时各通知一次" : "已断开，双方空闲时各通知一次"
                    PeerDelivery.drain()
                }
                self.controls()
                self.refresh()
            }
        }
    }

    private func refresh() {
        guard !reading, !writing else { return }
        reading = true
        let sequence = generation
        let request = try! JSONEncoder().encode(["key": key ?? ""])
        DispatchQueue.global(qos: .utility).async {
            let raw = try? HelperBridge.run(request)
            let data = raw.flatMap { try? JSONDecoder().decode(Collaboration.self, from: $0) }
            DispatchQueue.main.async {
                self.reading = false
                if sequence != self.generation { return self.refresh() }
                if let data {
                    let active = data.groups.contains { group in
                        ([group.leader].compactMap { $0 } + group.members).contains {
                            ["working", "running", "starting", "blocked"].contains($0.state)
                        }
                    }
                    self.pollDelay = Self.nextDelay(previous: self.pollDelay,
                                                    unchanged: self.previousResponse == raw, active: active)
                    self.previousResponse = raw
                    self.timer?.fireDate = Date(timeIntervalSinceNow: self.pollDelay)
                    self.display(data)
                }
                else { self.status.stringValue = "读取失败，稍后重试" }
            }
        }
    }

    func display(_ data: Collaboration) {
        let group = data.groups.first { $0.key == data.key }
        let members = group?.members ?? []
        let leader = group?.leader
        let changed = data.key != current?.key || members != graph.members || current == nil ||
            leader != graph.leader || data.core != current?.core
        let isHerdr = data.selection == .herdr
        mode.selection = data.selection
        placeholder.show(data.selection)
        for view in [recovery, launch, teams, diagram, divider, caption, history, recipients, message, send] {
            view.isHidden = !data.selection.managed
        }
        if current?.selection != data.selection { needsLayout = true }
        if current?.key != data.key { graph.drag = nil }
        let links = data.links ?? []
        if graph.peers != links || current?.key != data.key {
            graph.peers = links
            if let issue = links.first(where: { $0.state == "通知未确认" }) {
                status.stringValue = issue.state + "，点圆点核对连接"
            } else if !links.isEmpty {
                status.stringValue = links.contains { $0.state != "已连接" } ? "虚线表示等待空闲通知" : "自由通信已连接 · 点圆点管理"
            }
        }
        graph.linkable = data.key?.hasPrefix("workspace:") == true && !members.isEmpty
        graph.timelineNotes = (data.earlier ?? []) + data.notes
        let rows = [leader].compactMap { $0 } + members
        let hadHistory = diagram.timeline.hasHistory
        diagram.timeline.update(rows: isHerdr ? rows : [], notes: isHerdr ? graph.timelineNotes : [],
                                now: Date().timeIntervalSince1970, reset: current?.key != data.key)
        diagram.timeline.isHidden = !diagram.timeline.hasHistory
        latest.isHidden = !diagram.timeline.hasHistory
        if hadHistory != diagram.timeline.hasHistory { needsLayout = true }
        launch.title = isHerdr ? "自动保留活跃对话" : "自动启动 ChatGPT 桌面端"
        launch.toolTip = isHerdr ? "为活跃 Agent 开启 keep。仅上报续聊命令的程序能恢复对话。关闭后保留已开启的终端设置。" : nil
        launch.state = (data.autoKeep ?? data.launch) ? .on : .off
        recovery.stringValue = isHerdr ? (graph.peers.isEmpty ? "Herdr Core" : "自由通信 · \(graph.peers.count) 条") : "Codex 受管对话"
        graph.emptyLabel = data.core == "offline" ? "Herdr Core 未运行或不可用" :
            (isHerdr ? "Herdr 中暂无活跃 Agent" : "请在新会话中使用 ferret-helpers 创建 Codex 对话")
        let reload = data.groups.map { $0.key + $0.team } != current?.groups.map { $0.key + $0.team } || key != data.key || current?.key != data.key
        if reload {
            teams.removeAllItems()
            let titles = isHerdr ? Collaboration.workspaceTitles(data.groups) : data.groups.map(\.title)
            for (item, title) in zip(data.groups, titles) {
                let entry = NSMenuItem(title: title, action: nil, keyEquivalent: "")
                entry.representedObject = item.key
                entry.toolTip = item.project
                teams.menu?.addItem(entry)
            }
            if group == nil { teams.addItem(withTitle: "暂无协作组") }
            teams.select(teams.itemArray.first { ($0.representedObject as? String) == data.key })
            teams.toolTip = group?.project
        }
        if status.stringValue == "读取中…" || status.stringValue == "读取失败，稍后重试" {
            status.stringValue = ""
        }
        if changed {
            let parent = leader?.id ?? "agy"
            if current?.key != data.key || (graph.selected != parent && !members.contains { $0.id == graph.selected }) {
                if current?.key == key { drafts[draftKey] = message.stringValue }
                key = data.key
                graph.selected = parent
                message.stringValue = drafts[draftKey] ?? ""
                status.stringValue = ""
            }
            graph.members = members
            graph.leader = leader
            recipients.removeAllItems()
            recipients.addItem(withTitle: leader.map { $0.label + " · 主 Agent" } ?? "主 Agent")
            recipients.lastItem?.representedObject = parent
            for member in members {
                let role = isHerdr && member.parentID == nil ? "主 · " : ""
                let item = NSMenuItem(title: role + member.label + (member.address.map { " · " + $0 } ?? ""), action: nil, keyEquivalent: "")
                item.representedObject = member.id
                recipients.menu?.addItem(item)
            }
            recipients.select(recipients.itemArray.first { ($0.representedObject as? String) == graph.selected })
            graph.needsDisplay = true
            needsLayout = true
        }
        if current?.key != data.key {
            diagram.contentView.scroll(to: .zero)
        }
        if changed || current?.notes != data.notes {
            cards.update(data.notes, members: rows, reset: current?.key != data.key)
        }
        if let modeNotice {
            status.stringValue = modeNotice
            status.toolTip = modeNotice
            self.modeNotice = nil
        }
        current = data
        controls()
    }
}
