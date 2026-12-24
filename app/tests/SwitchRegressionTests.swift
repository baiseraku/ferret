import Foundation

func runSwitchRegressionTests() throws {
    let mock = CodexMockCLI()
    let panel = CodexSwitchCoordinator(client: mock.client())
    mock.state = "paused"
    panel.refreshState()
    try codexWait { !panel.busy }
    precondition(panel.hasPaused)
    mock.state = "idle"
    mock.hcAvailable = false
    panel.refreshState()
    try codexWait { !panel.busy }
    precondition(panel.hasPaused)
    mock.hcAvailable = true
    panel.retryResumePaused()
    try codexWait { !panel.busy }
    precondition(!panel.hasPaused && !mock.calls.contains { $0[1] == "resume" })

    var switched = 0
    panel.onSwitched = { switched += 1 }
    for status in ["rolled_back", "not_running"] {
        mock.pending = true
        mock.switchJSON = status == "rolled_back"
            ? #"{"ok":true,"activeId":"current","fromId":"current","toId":"current","daemonStatus":"rolled_back","daemonRestarted":false}"#
            : #"{"ok":true,"activeId":"next","toId":"next","daemonStatus":"not_running","daemonRestarted":false}"#
        panel.refreshState()
        try codexWait { !panel.busy }
        panel.retryPendingRecovery()
        try codexWait { !panel.busy }
        precondition(!panel.pendingRecovery && switched == (status == "rolled_back" ? 0 : 1))
    }
    let sample = panel.quota!
    panel.executeSwitch(to: "next", confirmedAllIdle: true)
    try codexWait { !panel.busy }
    precondition(panel.quota == nil && panel.displayAccounts.filter(\.isActive).map(\.id) == ["next"])
    var updates = 0
    panel.onChange = { updates += 1 }
    panel.cacheAccounts(sample)
    precondition(updates == 1 && panel.displayAccounts.filter(\.isActive).map(\.id) == ["current"])
}
