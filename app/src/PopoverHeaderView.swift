import Cocoa

/// 控制栏面板顶栏：雪貂矢量剪影 + Ferret 字标 + 紧凑 SF Symbol 图标操作。
final class PopoverHeaderView: NSView {
    var onRefresh: (() -> Void)?
    var onShowWindow: (() -> Void)?
    var onQuit: (() -> Void)?

    init() {
        super.init(frame: .zero)
        translatesAutoresizingMaskIntoConstraints = false
        let icon = NSImageView()
        icon.image = FerretIcon.statusBarImage()
        icon.contentTintColor = .labelColor
        icon.translatesAutoresizingMaskIntoConstraints = false
        let wordmark = NSTextField(labelWithString: "Ferret")
        wordmark.textColor = .labelColor
        wordmark.font = .systemFont(ofSize: 17, weight: .semibold)
        wordmark.setContentCompressionResistancePriority(.required, for: .horizontal)
        let refresh = makeIconButton("arrow.clockwise", tooltip: "刷新 SSH、代理和额度",
                                     target: self, action: #selector(refreshTapped))
        let open = makeIconButton("macwindow", tooltip: "打开主窗口",
                                  target: self, action: #selector(openTapped))
        let quit = makeIconButton("power", tooltip: "退出 Ferret",
                                  target: self, action: #selector(quitTapped), tint: Theme.menuRed)
        let actions = glassGroup([glassControl(refresh), glassControl(open), glassControl(quit)])
        let bar = NSStackView(views: [icon, wordmark, NSView(), actions])
        bar.orientation = .horizontal
        bar.alignment = .centerY
        bar.spacing = 2
        bar.setCustomSpacing(7, after: icon)
        bar.setCustomSpacing(4, after: wordmark)
        bar.translatesAutoresizingMaskIntoConstraints = false
        addSubview(bar)
        NSLayoutConstraint.activate([
            icon.widthAnchor.constraint(equalToConstant: 18),
            icon.heightAnchor.constraint(equalToConstant: 18),
            bar.leadingAnchor.constraint(equalTo: leadingAnchor),
            bar.trailingAnchor.constraint(equalTo: trailingAnchor),
            bar.topAnchor.constraint(equalTo: topAnchor),
            bar.bottomAnchor.constraint(equalTo: bottomAnchor),
        ])
    }

    required init?(coder: NSCoder) { fatalError() }

    @objc private func refreshTapped() { onRefresh?() }
    @objc private func openTapped() { onShowWindow?() }
    @objc private func quitTapped() { onQuit?() }
}
