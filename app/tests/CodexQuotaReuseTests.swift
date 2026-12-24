import Foundation

func runQuotaReuseTests() throws {
    let now = Date()
    func sample(age: Double = 0, local: Bool = false, revision: String = "1",
                reset: Double = 600) -> CodexQuotaCheckReply {
        let window = CodexQuotaWindow(windowId: "five", durationSeconds: 18000, label: "5h",
            remainingPercent: 65, rawRemainingPercent: 65, resetsAt: nil,
            resetsAtEpoch: now.timeIntervalSince1970 + reset, isLow: false)
        var account = CodexQuotaAccount(id: "a", label: "A", accountKey: "id", isActive: true,
            status: local ? "local" : "fresh", errorCode: nil, plan: nil, windows: local ? [] : [window])
        account.credentialRevision = revision
        let magpie = CodexMagpieState(openaiBaseUrl: nil, pointsToMagpie3425: false,
                                      mcpCountOn3425: 0, conflictWarning: nil)
        return CodexQuotaCheckReply(ok: true, thresholdPercent: 10,
            sampledAt: ISO8601DateFormatter().string(from: now.addingTimeInterval(-age)),
            activeAccountKey: "id", magpieState: magpie, accounts: [account], lowAlerts: [])
    }
    let local = sample(local: true)
    precondition(sample().matchesLocal(local, now: now))
    precondition(!sample(age: 301).matchesLocal(local, now: now))
    precondition(!sample(revision: "2").matchesLocal(local, now: now))
    precondition(!sample(reset: -1).matchesLocal(local, now: now))
    for mode in ["reuse", "expired", "force"] {
        var calls: [Bool] = []
        let client = CodexSwitchClient(runner: { args in
            let localOnly = args.contains("--local-only")
            calls.append(localOnly)
            return try JSONEncoder().encode(localOnly ? local : sample())
        })
        var done = false
        var preview = false
        client.loadPanelQuota(reuse: mode != "force", cached: sample(age: mode == "expired" ? 301 : 1),
                              preview: { _ in preview = true }) { result in
            precondition((try? result.get().accounts.first?.status) == "fresh")
            done = true
        }
        try codexWait { done }
        precondition(preview == (mode == "expired"))
        precondition(calls == (mode == "reuse" ? [true] : mode == "expired" ? [true, false] : [false]))
    }
    print("PASS: local account preview, quota reuse and forced refresh")
}
