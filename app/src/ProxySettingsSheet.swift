import Cocoa

final class ProxySettingsSheet: NSWindow {
    let popup = NSPopUpButton(frame: .zero, pullsDown: false)
    let field = NSTextField(string: "")
    let feedback = NSTextField(wrappingLabelWithString: "")
    var onSave: ((ProxyMode, String?) -> String?)?

    init(mode: ProxyMode, address: String, titles: [String]) {
        super.init(contentRect: NSRect(x: 0, y: 0, width: 420, height: 306),
                   styleMask: [.titled], backing: .buffered, defer: false)
        title = "网络代理设置"
        let content = installWindowMaterial(in: self, material: .sheet)
        let heading = NSTextField(labelWithString: "网络代理设置")
        heading.font = .systemFont(ofSize: 16, weight: .semibold)
        let note = NSTextField(labelWithString: "仅用于 Ferret 的连通性检查，不会修改系统代理。")
        let hint = NSTextField(wrappingLabelWithString:
            "支持 http、https 和 socks5h，需填写端口。\n请勿包含账号、密码、路径或查询参数。")
        for text in [note, hint, feedback] {
            text.font = .systemFont(ofSize: 12)
            text.textColor = Theme.mutedText
            text.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        }
        feedback.textColor = Theme.bad
        feedback.maximumNumberOfLines = 2
        popup.addItems(withTitles: titles)
        popup.selectItem(at: ProxyMode.allCases.firstIndex(of: mode) ?? 0)
        popup.setAccessibilityLabel("代理模式")
        field.placeholderString = "http://127.0.0.1:7897"
        field.stringValue = address
        field.setAccessibilityLabel("手动代理 URL")
        field.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        let save = NSButton(title: "保存", target: self, action: #selector(saveSettings))
        let cancel = NSButton(title: "取消", target: self, action: #selector(dismissSettings))
        save.keyEquivalent = "\r"
        cancel.keyEquivalent = "\u{1b}"
        [cancel, save].forEach(styleSheetButton)
        let buttons = NSStackView(views: [NSView(), cancel, save])
        let stack = NSStackView(views: [heading, note, NSTextField(labelWithString: "代理模式"),
                                        popup, NSTextField(labelWithString: "手动代理 URL"),
                                        field, hint, feedback])
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.spacing = 6
        stack.setCustomSpacing(14, after: note)
        stack.setCustomSpacing(10, after: popup)
        for row in [stack, buttons] {
            row.translatesAutoresizingMaskIntoConstraints = false
            content.addSubview(row)
            row.leadingAnchor.constraint(equalTo: content.leadingAnchor, constant: 20).isActive = true
            row.trailingAnchor.constraint(equalTo: content.trailingAnchor, constant: -20).isActive = true
        }
        for view in [popup, field, hint, feedback] {
            view.widthAnchor.constraint(equalTo: stack.widthAnchor).isActive = true
        }
        NSLayoutConstraint.activate([
            stack.topAnchor.constraint(equalTo: content.topAnchor, constant: 18),
            field.heightAnchor.constraint(equalToConstant: 24),
            buttons.topAnchor.constraint(greaterThanOrEqualTo: stack.bottomAnchor, constant: 6),
            buttons.bottomAnchor.constraint(equalTo: content.bottomAnchor, constant: -16)
        ])
        initialFirstResponder = popup
    }

    @objc func dismissSettings() { sheetParent?.endSheet(self) }

    @objc func saveSettings() {
        guard ProxyMode.allCases.indices.contains(popup.indexOfSelectedItem) else { return }
        let mode = ProxyMode.allCases[popup.indexOfSelectedItem]
        let raw = field.stringValue.trimmingCharacters(in: .whitespacesAndNewlines)
        var address: String?
        if raw.isEmpty {
            if mode == .manual {
                feedback.stringValue = "手动模式需要有效的代理地址和端口。"
                makeFirstResponder(field)
                return
            }
        } else {
            switch ProxyHealth.validateManualProxyURL(raw) {
            case .success(let value): address = value
            case .failure(let error):
                feedback.stringValue = error.localizedDescription
                makeFirstResponder(field)
                return
            }
        }
        if let error = onSave?(mode, address) {
            feedback.stringValue = error
            return
        }
        dismissSettings()
    }
}
