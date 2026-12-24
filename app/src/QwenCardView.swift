import Cocoa

final class QwenCardView: GlassPlate {
    private let dot = AdaptiveView()
    private let state = NSTextField(labelWithString: "")
    private let detail = NSTextField(labelWithString: "")
    private let button = NSButton(title: "", target: nil, action: nil)
    private var timer: Timer?
    private var query: Task<Void, Never>?
    private var changing = false
    private var running: Bool?
    var send: (QwenOperation) async throws -> QwenReply = QwenControl.send

    init() {
        super.init()
        let title = NSTextField(labelWithString: "本地模型")
        title.font = .systemFont(ofSize: 13, weight: .semibold)
        state.font = .systemFont(ofSize: 12, weight: .medium)
        detail.font = .systemFont(ofSize: 12)
        detail.lineBreakMode = .byTruncatingTail
        detail.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        dot.radius = 3.5
        button.target = self
        button.action = #selector(toggleModel)
        button.controlSize = .small
        button.bezelStyle = .rounded
        let top = NSStackView(views: [title, BadgeView("Qwen4-35B-A3B"), NSView(), dot, state])
        let bottom = NSStackView(views: [detail, NSView(), button])
        for row in [top, bottom] {
            row.orientation = .horizontal
            row.alignment = .centerY
            row.spacing = 6
            row.translatesAutoresizingMaskIntoConstraints = false
            addSubview(row)
            row.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 12).isActive = true
            row.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -12).isActive = true
        }
        NSLayoutConstraint.activate([
            heightAnchor.constraint(equalToConstant: 70),
            top.centerYAnchor.constraint(equalTo: topAnchor, constant: 20),
            bottom.centerYAnchor.constraint(equalTo: bottomAnchor, constant: -21),
            dot.widthAnchor.constraint(equalToConstant: 7),
            dot.heightAnchor.constraint(equalToConstant: 7),
            button.widthAnchor.constraint(equalToConstant: 60)
        ])
        displayState("查询中…", "正在连接控制服务", "查询", enabled: false)
    }

    required init?(coder: NSCoder) { fatalError() }

    private func displayState(_ text: String, _ info: String, _ action: String,
                              enabled: Bool = true, error: Bool = false) {
        state.stringValue = text
        detail.stringValue = info
        detail.textColor = error ? Theme.menuOrange : Theme.mutedText
        dot.fillColor = error ? Theme.bad : (running == true ? Theme.accent : .tertiaryLabelColor)
        dot.applyColors()
        button.title = action
        button.isEnabled = enabled
        button.setAccessibilityLabel(action + "本地模型")
        button.toolTip = action == "停止" ? "停止模型服务并释放显存，会中断正在生成的请求" : nil
    }

    func setVisible(_ visible: Bool) {
        timer?.invalidate()
        timer = nil
        query?.cancel()
        query = nil
        guard visible else { return }
        if !changing {
            running = nil
            displayState("查询中…", "正在连接控制服务", "查询", enabled: false)
        }
        refresh()
        let poll = Timer(timeInterval: 15, repeats: true) { [weak self] _ in self?.refresh() }
        RunLoop.main.add(poll, forMode: .common)
        timer = poll
    }

    func refresh() {
        guard !changing, query == nil else { return }
        query = Task { [weak self] in
            guard let self else { return }
            do {
                let reply = try await send(.status)
                guard !Task.isCancelled else { return }
                show(reply)
            } catch {
                guard !Task.isCancelled else { return }
                failed(error)
            }
            query = nil
        }
    }

    private func show(_ reply: QwenReply) {
        running = reply.model_running
        displayState(reply.stateText, reply.metrics, running == true ? "停止" : "启动")
    }

    private func failed(_ error: Error) {
        running = nil
        let message: String
        switch (error as? URLError)?.code {
        case .appTransportSecurityRequiresSecureConnection: message = "macOS 已拦截 HTTP 连接"
        case .timedOut: message = "控制接口超时，请重试"
        case .notConnectedToInternet: message = "网络未连接"
        default: message = ((error as? QwenFailure) ?? .offline).rawValue
        }
        displayState("状态未知", message, "重试", error: true)
    }

    @objc private func toggleModel() {
        guard !changing else { return }
        guard let running else { refresh(); return }
        query?.cancel()
        query = nil
        changing = true
        let target = !running
        displayState(target ? "启动中…" : "停止中…", "等待服务确认", target ? "启动" : "停止", enabled: false)
        // 关闭浮窗只暂停定时查询，已提交的操作仍需确认结果。
        Task {
            defer { changing = false }
            do {
                _ = try await send(target ? .start : .stop)
                let deadline = Date().addingTimeInterval(45)
                repeat {
                    try await Task.sleep(nanoseconds: 1_500_000_000)
                    let reply = try await send(.status)
                    if reply.model_running == target {
                        show(reply)
                        return
                    }
                } while Date() < deadline
                throw QwenFailure.timeout
            } catch { failed(error) }
        }
    }
}
