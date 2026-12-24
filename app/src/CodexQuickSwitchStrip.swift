import Cocoa

final class CodexQuickSwitchStrip: AdaptiveView {
    private let rows = NSStackView()
    private let coordinator: CodexSwitchCoordinator
    private let open: (Bool) -> Void

    init(coordinator: CodexSwitchCoordinator, open: @escaping (Bool) -> Void) {
        self.coordinator = coordinator
        self.open = open
        super.init(frame: .zero)
        fillColor = Theme.raisedBG
        radius = 8
        rows.orientation = .vertical
        rows.alignment = .leading
        rows.spacing = 4
        pinView(rows, in: self, horizontal: 10, vertical: 6)
        reload()
    }

    required init?(coder: NSCoder) { fatalError() }

    func reload() {
        for row in rows.arrangedSubviews {
            rows.removeArrangedSubview(row)
            row.removeFromSuperview()
        }
        let accounts = coordinator.registeredAccounts
        let current = accounts.first { $0.id == coordinator.currentID }
        let blocked = coordinator.pendingRecovery || coordinator.hasPaused || coordinator.sessions?.accountBlocker != nil
        let dot = codexStatusDot(blocked ? Theme.bad : (current == nil ? .tertiaryLabelColor : Theme.accent))
        let name = makeLabel(current.map { "当前：" + $0.label } ?? "当前未登记", weight: .medium)
        name.toolTip = name.stringValue
        let manage = makeTintButton("账号与重启", symbol: "chevron.right", target: self,
                                    action: #selector(manageAccounts), fill: Theme.hover, height: 24, inset: 8)
        manage.toolTip = "查看额度、切换账号或仅重启 Codex"
        addRow(workspaceHorizontal([dot, name, NSView(), manage], spacing: 6))
        if blocked || coordinator.busy || coordinator.deferredCount > 0 {
            let text = coordinator.switchHint.isEmpty ? "有对话尚未恢复，请打开面板。" : coordinator.switchHint
            let hint = makeLabel(text, size: 11.5, color: blocked ? Theme.menuOrange : Theme.mutedText)
            hint.toolTip = text
            addRow(hint)
        }
    }

    private func addRow(_ row: NSView) {
        rows.addArrangedSubview(row)
        row.widthAnchor.constraint(equalTo: rows.widthAnchor).isActive = true
    }

    @objc private func manageAccounts() { open(true) }

}
