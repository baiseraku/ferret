import Cocoa

enum LocalModelPreference {
    static let key = "ferret.localModelManagement"
    static let changed = Notification.Name("FerretLocalModelManagementChanged")

    static var enabled: Bool {
        get { UserDefaults.standard.object(forKey: key) as? Bool ?? true }
        set {
            UserDefaults.standard.set(newValue, forKey: key)
            NotificationCenter.default.post(name: changed, object: nil)
        }
    }
}

final class BalancePreferences: GlassPlate {
    let control = NSSwitch()

    init() {
        super.init(radius: 12, fill: Theme.sheetRowBG, stroke: Theme.sheetRowBorder)
        let icon = NSImageView(image: NSImage(systemSymbolName: "cpu", accessibilityDescription: nil) ?? NSImage())
        icon.contentTintColor = Theme.accent
        let title = makeLabel("本地模型管理", size: 14, weight: .semibold)
        let detail = NSTextField(wrappingLabelWithString: "在余额弹窗中查看和启停本地模型。关闭后停止轮询，已运行的模型会继续运行。")
        detail.font = .systemFont(ofSize: 12)
        detail.textColor = Theme.mutedText
        let labels = NSStackView(views: [title, detail])
        labels.orientation = .vertical
        labels.alignment = .leading
        labels.spacing = 5
        control.state = LocalModelPreference.enabled ? .on : .off
        control.setAccessibilityLabel(title.stringValue)
        control.target = self
        control.action = #selector(toggle)
        let row = workspaceHorizontal([icon, labels, control], spacing: 12)
        row.translatesAutoresizingMaskIntoConstraints = false
        addSubview(row)
        NSLayoutConstraint.activate([
            icon.widthAnchor.constraint(equalToConstant: 26),
            detail.widthAnchor.constraint(equalTo: labels.widthAnchor),
            row.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 14),
            row.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -14),
            row.topAnchor.constraint(equalTo: topAnchor, constant: 16),
            row.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -16)
        ])
    }

    required init?(coder: NSCoder) { fatalError() }

    @objc private func toggle() {
        LocalModelPreference.enabled = control.state == .on
    }
}
