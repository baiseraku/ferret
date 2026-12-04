import Cocoa

// MARK: - 连接遥测条

/// 一体化连接遥测条：左列是对象，右列是状态；右列状态永不被截断。
/// 内嵌框左右各留 12 pt、图标到文字 6 pt，服务器/地球图标不贴圆角框边线。
final class ConnectionBarView: AdaptiveView {
    let serverLabel = NSTextField(labelWithString: "未配置服务器")
    let sshDot = AdaptiveView()
    let sshLabel = NSTextField(labelWithString: "未配置服务器")
    let proxyDot = AdaptiveView()
    let proxyModeLabel = NSTextField(labelWithString: "")
    let proxyStatusLabel = NSTextField(labelWithString: "尚未检查")
    private let serverRow = NSStackView()
    private let proxyRow = NSStackView()

    init() {
        super.init(frame: .zero)
        fillColor = Theme.raisedBG
        radius = 8
        applyColors()
        translatesAutoresizingMaskIntoConstraints = false
        for label in [serverLabel, sshLabel, proxyModeLabel, proxyStatusLabel] {
            label.lineBreakMode = .byTruncatingTail
            label.maximumNumberOfLines = 1
            label.cell?.usesSingleLineMode = true
        }
        serverLabel.font = .systemFont(ofSize: 12, weight: .medium)
        serverLabel.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        sshLabel.font = .systemFont(ofSize: 12, weight: .medium)
        sshLabel.setContentCompressionResistancePriority(.required, for: .horizontal)
        proxyModeLabel.font = .systemFont(ofSize: 12)
        proxyModeLabel.textColor = Theme.mutedText
        proxyModeLabel.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        proxyStatusLabel.font = .systemFont(ofSize: 12, weight: .medium)
        proxyStatusLabel.setContentCompressionResistancePriority(.required, for: .horizontal)
        for dot in [sshDot, proxyDot] {
            dot.radius = 3
            dot.applyColors()
            dot.translatesAutoresizingMaskIntoConstraints = false
            dot.widthAnchor.constraint(equalToConstant: 6).isActive = true
            dot.heightAnchor.constraint(equalToConstant: 6).isActive = true
        }
        let stack = NSStackView(views: [
            row(serverRow, [makeSymbolView("server.rack"), serverLabel, NSView(), sshDot, sshLabel]),
            row(proxyRow, [makeSymbolView("network"), proxyModeLabel, NSView(), proxyDot, proxyStatusLabel]),
        ])
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.spacing = 3
        stack.translatesAutoresizingMaskIntoConstraints = false
        addSubview(stack)
        NSLayoutConstraint.activate([
            stack.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 12),
            stack.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -12),
            stack.topAnchor.constraint(equalTo: topAnchor, constant: 6),
            stack.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -6),
            serverRow.widthAnchor.constraint(equalTo: stack.widthAnchor),
            proxyRow.widthAnchor.constraint(equalTo: stack.widthAnchor),
        ])
    }

    required init?(coder: NSCoder) { fatalError() }

    private func row(_ stack: NSStackView, _ views: [NSView]) -> NSStackView {
        views.forEach { stack.addArrangedSubview($0) }
        stack.orientation = .horizontal
        stack.alignment = .centerY
        stack.spacing = 6
        return stack
    }
}
