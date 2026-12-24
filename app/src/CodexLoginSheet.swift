import Cocoa

private struct CodexLoginEvent: Decodable {
    let event: String
    let authUrl: String?
    let ok: Bool?
    let errorCode: String?
}

/// 新账号手动复制链接，重新登录直接打开授权页。链接和进程输出都不写入配置或日志。
final class CodexLoginController: NSObject, NSWindowDelegate {
    typealias Factory = (URL, [String]) throws -> QuotaProcessHandle
    var onCompleted: (() -> Void)?
    var onCancelled: (() -> Void)?

    private let factory: Factory
    private let account: CodexQuotaAccount?
    private let openPage: (URL) -> Bool
    private let writeLink: (String) -> Bool
    private var window: NSPanel?
    private var handle: QuotaProcessHandle?
    private var buffer = Data()
    private var generation = 0
    private var closed = false
    private var feedback: DispatchWorkItem?
    private var cancelling = false

    let nameField = NSTextField()
    let linkField = NSTextField()
    let status = makeLabel("", color: Theme.mutedText)
    private(set) lazy var requestButton = makeTintButton(account == nil ? "获取登录链接" : "重新获取链接", target: self,
        action: #selector(requestLink), fill: Theme.primaryFill, label: .white, height: 30)
    private(set) lazy var copyButton = makeTintButton("复制链接", symbol: "doc.on.doc", target: self,
        action: #selector(copyLink), height: 30)
    private lazy var cancelButton = makeTintButton("取消", target: self, action: #selector(cancel))
    private lazy var linkRow = workspaceHorizontal([linkField, copyButton])
    private lazy var hint = makeLabel(account == nil ? "复制链接到浏览器完成授权" : "需要换浏览器？可复制链接，用原账号和工作区授权。",
                                      color: Theme.mutedText)
    private(set) lazy var content = buildContent()

    init(account: CodexQuotaAccount? = nil,
         openPage: @escaping (URL) -> Bool = { NSWorkspace.shared.open($0) },
         factory: @escaping Factory = { ProcessQuotaHandle(executable: $0, arguments: $1) },
         writeLink: @escaping (String) -> Bool = { CodexLoginController.copy($0, to: .general) }) {
        self.account = account
        self.openPage = openPage
        self.factory = factory
        self.writeLink = writeLink
        super.init()
    }

    func show() {
        guard !closed else { return }
        let firstShow = window == nil
        if window == nil {
            let panel = NSPanel(contentRect: content.bounds, styleMask: [.titled, .closable],
                                backing: .buffered, defer: false)
            panel.title = account == nil ? "登录新 Codex 账号" : "重新登录 Codex 账号"
            panel.isReleasedWhenClosed = false
            panel.hidesOnDeactivate = false
            panel.contentView = content
            panel.delegate = self
            if account == nil { panel.initialFirstResponder = nameField }
            panel.center()
            window = panel
        }
        NSApp.activate(ignoringOtherApps: true)
        window?.makeKeyAndOrderFront(nil)
        if firstShow && account != nil { requestLink() }
    }

    private func buildContent() -> NSView {
        let canvas = AdaptiveView(frame: NSRect(x: 0, y: 0, width: 496, height: 218))
        canvas.fillColor = Theme.windowWash
        nameField.placeholderString = "例如：备号 1"
        nameField.stringValue = account?.label ?? ""
        nameField.isEditable = account == nil
        nameField.setAccessibilityLabel("账号名称")
        nameField.target = self
        nameField.action = #selector(requestLink)
        nameField.maximumNumberOfLines = 1
        linkField.isEditable = false
        linkField.isSelectable = true
        linkField.maximumNumberOfLines = 1
        linkField.lineBreakMode = .byTruncatingTail
        linkField.setAccessibilityLabel("登录链接")
        for field in [nameField, linkField] {
            field.font = .systemFont(ofSize: 13)
            field.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
            field.setContentHuggingPriority(.defaultLow, for: .horizontal)
            field.cell?.usesSingleLineMode = true
            field.cell?.isScrollable = true
        }
        let nameRow = workspaceHorizontal([nameField, requestButton])
        let heading = makeLabel("账号名称", size: 13, weight: .semibold)
        cancelButton.keyEquivalent = "\u{1b}"
        let footer = workspaceHorizontal([status, NSView(), cancelButton])
        for view in [heading, nameRow, linkRow, hint, footer] {
            view.translatesAutoresizingMaskIntoConstraints = false
            canvas.addSubview(view)
            view.leadingAnchor.constraint(equalTo: canvas.leadingAnchor, constant: 20).isActive = true
            view.trailingAnchor.constraint(equalTo: canvas.trailingAnchor, constant: -20).isActive = true
        }
        NSLayoutConstraint.activate([
            heading.topAnchor.constraint(equalTo: canvas.topAnchor, constant: 18),
            nameRow.topAnchor.constraint(equalTo: heading.bottomAnchor, constant: 9),
            linkRow.topAnchor.constraint(equalTo: nameRow.bottomAnchor, constant: 14),
            hint.topAnchor.constraint(equalTo: linkRow.bottomAnchor, constant: 8),
            footer.bottomAnchor.constraint(equalTo: canvas.bottomAnchor, constant: -16),
        ])
        setLink(nil)
        setStatus("获取链接后，可在指定的浏览器中完成登录。")
        return canvas
    }

    private func setLink(_ link: String?) {
        feedback?.cancel()
        feedback = nil
        linkField.stringValue = link ?? ""
        linkRow.isHidden = link == nil
        hint.isHidden = link == nil
        copyButton.isEnabled = link != nil
        setCopyTitle("复制链接")
    }

    private func setCopyTitle(_ title: String) {
        copyButton.title = title
        copyButton.applyStyle()
        copyButton.setAccessibilityLabel(title)
    }

    private func setStatus(_ text: String, error: Bool = false) {
        status.stringValue = text
        status.textColor = error ? Theme.bad : Theme.mutedText
        let ready = handle == nil && !cancelling && !closed
        requestButton.isEnabled = ready
        nameField.isEnabled = account != nil || ready
    }

    @objc func requestLink() {
        guard !closed, !cancelling, handle == nil else { return }
        let label = nameField.stringValue.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !label.isEmpty else { return setStatus("请输入账号名称。", error: true) }
        let relative = "codex_switch/cli.py"
        let script = Bundle.main.resourceURL?.appendingPathComponent(relative)
        let cli = script.flatMap { FileManager.default.isReadableFile(atPath: $0.path) ? $0 : nil }
            ?? URL(fileURLWithPath: ROOT).appendingPathComponent("scripts/" + relative)
        generation += 1
        let request = generation
        setLink(nil)
        buffer.removeAll()
        do {
            let target = account.map { ["--id", $0.id] } ?? CodexSwitchClient.value("--label", label)
            let process = try factory(URL(fileURLWithPath: "/usr/bin/python3"),
                                      ["-B", cli.path, "accounts", "login"] + target)
            handle = process
            process.onStdout = { [weak self] bytes in
                DispatchQueue.main.async {
                    guard let self, request == self.generation else { return }
                    self.receive(bytes, request: request)
                }
            }
            process.onStderr = { _ in }
            process.onExit = { [weak self] _ in
                DispatchQueue.main.async {
                    guard let self, request == self.generation else { return }
                    if !self.buffer.isEmpty { self.receive(Data([10]), request: request) }
                    if request == self.generation { self.fail("登录进程提前结束，请重试。") }
                }
            }
            setStatus("正在获取登录链接…")
            try process.start()
        } catch {
            fail("无法启动登录服务，请检查安装后重试。")
        }
    }

    private func receive(_ bytes: Data, request: Int) {
        buffer.append(bytes)
        let limit = 256 * 1024
        while request == generation, let end = buffer.firstIndex(of: 10) {
            let line = buffer.prefix(upTo: end)
            buffer.removeSubrange(...end)
            if line.isEmpty { continue }
            guard line.count <= limit,
                  let event = try? JSONDecoder().decode(CodexLoginEvent.self, from: line) else {
                return fail("登录服务返回无效数据，请重试。", stop: true)
            }
            switch event.event {
            case "auth_url":
                guard linkField.stringValue.isEmpty, let link = event.authUrl,
                      let parts = URLComponents(string: link), parts.scheme?.lowercased() == "https",
                      parts.host?.lowercased() == "auth.openai.com", parts.user == nil, parts.password == nil,
                      parts.port == nil, parts.fragment == nil, let url = parts.url,
                      !link.contains(where: { $0.isWhitespace || $0.isNewline }) else {
                    return fail("授权链接无效，请重新获取。", stop: true)
                }
                setLink(link)
                if account != nil && !openPage(url) {
                    setStatus("无法打开浏览器，请复制链接完成授权。", error: true)
                } else {
                    setStatus("等待浏览器授权…")
                }
            case "completed":
                if event.ok == true {
                    finish(success: true)
                } else {
                    fail(Self.failureMessage(event.errorCode))
                }
            default:
                fail("登录服务返回未知事件，请重试。", stop: true)
            }
        }
        if request == generation && buffer.count > limit {
            fail("登录响应过长，请重试。", stop: true)
        }
    }

    private static func failureMessage(_ code: String?) -> String {
        switch code {
        case "account_mismatch": return "账号或工作区不匹配，请用原账号重试。"
        case "account_not_found": return "原账号已移除，请返回账号列表。"
        case "credentials_changed": return "凭据已变化，请返回账号列表刷新。"
        case "enroll_failed": return "无法保存登录凭据，请检查账号档案库后重试。"
        case "invalid_label": return "账号名称无效，请修改后重试。"
        case "timeout", "login_timeout": return "授权已超时，请重新获取链接。"
        case "pending_other_home": return "请先在原账号目录完成切换，再重新登录。"
        case "recovery_conflict": return "账号凭据发生变化，请先返回账号列表核对。"
        case "vault_busy": return "档案库正在使用，请稍后重试。"
        case "restart_pending", "recovery_pending": return "请先返回账号列表修复后台服务。"
        default: return "未能完成登录，请重新获取链接。"
        }
    }

    static func copy(_ link: String, to board: NSPasteboard) -> Bool {
        board.clearContents()
        return board.setString(link, forType: .string)
    }

    @objc func copyLink() {
        guard !closed, copyButton.isEnabled, !linkField.stringValue.isEmpty else { return }
        guard writeLink(linkField.stringValue) else {
            return setStatus("复制失败，请选中链接后手动复制。", error: true)
        }
        feedback?.cancel()
        setCopyTitle("已复制")
        setStatus("等待浏览器授权…")
        let reset = DispatchWorkItem { [weak self] in self?.setCopyTitle("复制链接") }
        feedback = reset
        DispatchQueue.main.asyncAfter(deadline: .now() + 1.5, execute: reset)
    }

    private func fail(_ message: String, stop: Bool = false) {
        generation += 1
        buffer.removeAll()
        let old = handle
        handle = nil
        setLink(nil)
        if stop, let old {
            cancelling = true
            DispatchQueue.global(qos: .utility).async { [weak self] in
                old.terminate()
                DispatchQueue.main.async {
                    guard let self, !self.closed else { return }
                    self.cancelling = false
                    self.setStatus(message, error: true)
                }
            }
        }
        setStatus(message, error: true)
    }

    @objc func cancel() { finish(success: false) }

    func windowShouldClose(_ sender: NSWindow) -> Bool {
        cancel()
        return false
    }

    private func finish(success: Bool) {
        guard !closed else { return }
        closed = true
        generation += 1
        buffer.removeAll()
        setLink(nil)
        let old = handle
        handle = nil
        window?.delegate = nil
        window?.close()
        window = nil
        if success {
            onCompleted?()
        } else if let old {
            // terminate 可能等待子进程退出，不能在 AppKit 主线程阻塞。
            let callback = onCancelled
            DispatchQueue.global(qos: .utility).async {
                old.terminate()
                DispatchQueue.main.async { callback?() }
            }
        } else {
            onCancelled?()
        }
    }
}
