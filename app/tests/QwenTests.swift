import Cocoa

func runQwenTests() throws {
    let defaults = UserDefaults.standard
    let prior = defaults.object(forKey: LocalModelPreference.key)
    defer { defaults.set(prior, forKey: LocalModelPreference.key) }
    defaults.removeObject(forKey: LocalModelPreference.key)
    let panel = QuotaPopoverViewController()
    _ = panel.view
    let preferences = BalancePreferences()
    precondition(panel.modelCard.superview != nil && preferences.control.state == .on)
    preferences.control.state = .off
    preferences.control.sendAction(preferences.control.action, to: preferences.control.target)
    precondition(panel.modelCard.superview == nil && BalancePreferences().control.state == .off)
    panel.modelCard.send = { _ in fatalError("disabled local model polled") }
    panel.setPanelVisible(true)
    RunLoop.current.run(until: Date(timeIntervalSinceNow: 0.03))
    panel.setPanelVisible(false)
    let reopened = QuotaPopoverViewController()
    _ = reopened.view
    precondition(reopened.modelCard.superview == nil)
    LocalModelPreference.enabled = true
    precondition(panel.modelCard.superview != nil && reopened.modelCard.superview != nil)
    let control = QwenControl(url: URL(string: "http://localhost:18081")!, token: "test")
    for operation in [QwenOperation.status, .start, .stop] {
        let request = control.request(operation)
        precondition(request.url?.path == "/" + operation.rawValue)
        precondition(request.url?.query == nil && request.value(forHTTPHeaderField: "X-Auth-Token") == "test")
        precondition(request.httpMethod == (operation == .status ? "GET" : "POST"))
    }
    let ack = Data(#"{"ok":true}"#.utf8)
    do {
        _ = try QwenControl.decode(ack, code: 401, operation: .status)
        fatalError("401 accepted")
    } catch QwenFailure.auth {}
    do {
        _ = try QwenControl.decode(ack, code: 200, operation: .status)
        fatalError("missing status accepted")
    } catch QwenFailure.response {}

    let card = QwenCardView()
    let button = uiDescendants(card).compactMap { $0 as? NSButton }.first!
    var calls = [QwenOperation]()
    var running = false
    card.send = { op in
        calls.append(op)
        if op == .status {
            let json = #"{"ok":true,"model_running":\#(running),"model_loaded":false}"#
            return try QwenControl.decode(Data(json.utf8), code: 200, operation: op)
        }
        running = op == .start
        return try QwenControl.decode(ack, code: 200, operation: op)
    }
    func waitFor(_ title: String) {
        let end = Date().addingTimeInterval(4)
        while !button.isEnabled || button.title != title {
            precondition(Date() < end, "timeout awaiting " + title)
            RunLoop.current.run(until: Date().addingTimeInterval(0.02))
        }
    }
    card.setVisible(true)
    waitFor("启动")
    button.performClick(nil)
    precondition(!button.isEnabled)
    waitFor("停止")
    precondition(uiDescendants(card).contains { ($0 as? NSTextField)?.stringValue == "运行中 · 待命" })
    button.performClick(nil)
    card.setVisible(false)
    waitFor("启动")
    precondition(calls == [.status, .start, .status, .stop, .status])
    print("Qwen control tests passed")
}
