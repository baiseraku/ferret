import Cocoa

func runProxySettingsTests() {
    let sheet = ProxySettingsSheet(mode: .manual, address: "", titles: ["自动", "TUN", "系统代理", "手动代理"])
    var saved = false
    sheet.onSave = { mode, url in
        saved = mode == .manual && url != nil
        return nil
    }
    sheet.saveSettings()
    sheet.layoutIfNeeded()
    precondition(!saved && !sheet.feedback.stringValue.isEmpty)
    let root = sheet.contentView!
    let buttons = uiDescendants(root).compactMap { $0 as? NSButton }.filter { ["保存", "取消"].contains($0.title) }
    precondition(buttons.count == 2)
    for item in [sheet.popup, sheet.field, sheet.feedback] {
        let rect = item.convert(item.bounds, to: root)
        precondition(rect.width >= 360 && rect.height > 0 && root.bounds.contains(rect))
        for button in buttons {
            precondition(!button.convert(button.bounds, to: root).intersects(rect))
        }
    }
    sheet.field.stringValue = "http://127.0.0.1:7897"
    sheet.saveSettings()
    precondition(saved)
}
