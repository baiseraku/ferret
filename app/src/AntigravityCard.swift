import Cocoa

extension AppDelegate {
    func makeSidebarLaunchers() -> NSView {
        let chatSplit = makeChatGPTSplitButton()

        antigravityStatusLabel.font = .systemFont(ofSize: 12, weight: .medium)
        antigravityStatusLabel.textColor = .secondaryLabelColor
        antigravityStatusLabel.lineBreakMode = .byTruncatingTail
        antigravityStatusLabel.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)

        let antiBtn = fullWidthPill("启动 Antigravity", #selector(onLaunchAntigravity), primary: false, height: 28)
        antiBtn.toolTip = "以当前 Clash 端口启动 Antigravity 桌面端；不改系统代理"
        antigravityLaunchButton = antiBtn

        let stack = NSStackView(views: [chatSplit, antiBtn, antigravityStatusLabel])
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.spacing = 6
        stack.setCustomSpacing(4, after: antiBtn)
        stack.translatesAutoresizingMaskIntoConstraints = false

        NSLayoutConstraint.activate([
            chatSplit.widthAnchor.constraint(equalTo: stack.widthAnchor),
            antiBtn.widthAnchor.constraint(equalTo: stack.widthAnchor),
            antigravityStatusLabel.widthAnchor.constraint(equalTo: stack.widthAnchor),
        ])
        refreshChatGPTCLIButton()
        syncLauncherButtons()
        return stack
    }

    private func makeChatGPTSplitButton() -> NSView {
        let box = AdaptiveView()
        box.fillColor = Theme.hover
        box.radius = 7
        box.applyColors()
        box.translatesAutoresizingMaskIntoConstraints = false

        let mainBtn = SplitSegmentButton(title: "启动 ChatGPT", target: self,
                                         action: #selector(onLaunchChatGPT))
        mainBtn.labelColor = .labelColor
        mainBtn.fontForTitle = .systemFont(ofSize: 12, weight: .medium)
        mainBtn.toolTip = "以代理模式启动 ChatGPT"
        mainBtn.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        mainBtn.applyStyle()
        chatLaunchButton = mainBtn

        let sep = AdaptiveView()
        sep.fillColor = Theme.border
        sep.applyColors()
        sep.translatesAutoresizingMaskIntoConstraints = false

        let menuBtn = SplitSegmentButton(title: "CLI 关 ▾", target: self,
                                         action: #selector(onChatGPTMenu(_:)))
        menuBtn.labelColor = .secondaryLabelColor
        menuBtn.fontForTitle = .systemFont(ofSize: 12, weight: .medium)
        menuBtn.toolTip = "查看 Codex CLI 代理设置"
        menuBtn.setContentHuggingPriority(.required, for: .horizontal)
        menuBtn.setContentCompressionResistancePriority(.required, for: .horizontal)
        menuBtn.applyStyle()
        chatCLIMenuButton = menuBtn

        for v in [mainBtn, sep, menuBtn] { box.addSubview(v) }
        NSLayoutConstraint.activate([
            box.heightAnchor.constraint(equalToConstant: 28),
            mainBtn.leadingAnchor.constraint(equalTo: box.leadingAnchor, constant: 6),
            mainBtn.topAnchor.constraint(equalTo: box.topAnchor),
            mainBtn.bottomAnchor.constraint(equalTo: box.bottomAnchor),
            sep.leadingAnchor.constraint(equalTo: mainBtn.trailingAnchor, constant: 4),
            sep.centerYAnchor.constraint(equalTo: box.centerYAnchor),
            sep.widthAnchor.constraint(equalToConstant: 1),
            sep.heightAnchor.constraint(equalToConstant: 16),
            menuBtn.leadingAnchor.constraint(equalTo: sep.trailingAnchor, constant: 6),
            menuBtn.trailingAnchor.constraint(equalTo: box.trailingAnchor, constant: -6),
            menuBtn.topAnchor.constraint(equalTo: box.topAnchor),
            menuBtn.bottomAnchor.constraint(equalTo: box.bottomAnchor),
        ])
        return box
    }

    func refreshChatGPTCLIButton() {
        guard let menuBtn = chatCLIMenuButton else { return }
        let enabled = CodexCLIProxy.currentUser.isEnabled
        menuBtn.title = enabled ? "CLI 开 ▾" : "CLI 关 ▾"
        menuBtn.labelColor = enabled ? Theme.menuGreen : .secondaryLabelColor
        menuBtn.setAccessibilityLabel("Codex CLI 代理选项，当前已\(enabled ? "开启" : "关闭")")
        menuBtn.applyStyle()
    }

    func syncLauncherButtons() {
        if let chatBtn = chatLaunchButton {
            chatBtn.isEnabled = !busy
            chatBtn.title = (busy && activeLauncher == "chatgpt") ? "启动中…" : "启动 ChatGPT"
            chatBtn.alphaValue = chatBtn.isEnabled ? 1 : 0.55
            chatBtn.applyStyle()
        }
        if let antiBtn = antigravityLaunchButton {
            antiBtn.isEnabled = !busy
            antiBtn.title = (busy && activeLauncher == "antigravity") ? "启动中…" : "启动 Antigravity"
            antiBtn.alphaValue = antiBtn.isEnabled ? 1 : 0.55
            antiBtn.applyStyle()
        }
    }

    func fullWidthPill(_ title: String, _ sel: Selector, primary: Bool = false, height: CGFloat = 28) -> PillButton {
        let b = PillButton(title: title, target: self, action: sel)
        b.isBordered = false
        b.focusRingType = .default
        b.fontForTitle = .systemFont(ofSize: 12, weight: .medium)
        b.fill = primary ? Theme.accent : Theme.hover
        b.labelColor = primary ? NSColor.white : NSColor.labelColor
        b.applyStyle()
        b.translatesAutoresizingMaskIntoConstraints = false
        b.heightAnchor.constraint(equalToConstant: height).isActive = true
        return b
    }
}

final class SplitSegmentButton: NSButton {
    var labelColor: NSColor = .labelColor
    var fontForTitle: NSFont = .systemFont(ofSize: 12, weight: .medium)

    override init(frame frameRect: NSRect) {
        super.init(frame: frameRect)
        isBordered = false
        focusRingType = .default
        translatesAutoresizingMaskIntoConstraints = false
    }
    required init?(coder: NSCoder) { fatalError() }

    override func viewDidChangeEffectiveAppearance() {
        super.viewDidChangeEffectiveAppearance()
        applyStyle()
    }

    func applyStyle() {
        effectiveAppearance.performAsCurrentDrawingAppearance {
            attributedTitle = NSAttributedString(string: title, attributes: [
                .font: fontForTitle,
                .foregroundColor: labelColor,
            ])
        }
    }
}
