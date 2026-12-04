import Foundation

func runProxyHealthProbeReviewTests() {
    let routes = parseIPv4Routes("""
    default 192.168.0.1 UGScg en0
    1 198.18.0.1 UGSc utun2
    1 198.18.0.1 UGSc utun10
    104.16.132.0/24 198.18.0.1 UGSc utun10
    """)
    let candidates = detectTUNInterfaces(routes)
    expect(candidates == ["utun2", "utun10"], "多个候选 TUN 按编号排序")
    let output = CurlProbeOutput(httpCode: 204, timeTotal: 0.123, remoteIP: "104.16.132.229")
    let outcome = evaluateTUNProbe(exitCode: 0, output: output, routes: routes,
                                   candidateInterfaces: candidates)
    expect(outcome.kind == .reachable, "多 TUN 命中判通畅")
    expect(outcome.matchedInterface == "utun10", "记录实际命中的 TUN 接口")
    let result = ProxyHealth.makeResult(
        source: .tun(interface: outcome.matchedInterface ?? "utun2"), outcome: outcome,
        probeURL: ProxyHealth.defaultProbeURL, httpCode: 204,
        remoteIP: "104.16.132.229", checkedAt: Date(timeIntervalSince1970: 1_800_000_000))
    expect(result.modeLabel == "TUN (utun10)", "结果标签使用实际命中的接口")

    let started = ProcessInfo.processInfo.systemUptime
    let remaining = remainingProxyBudget(started: started, now: started + 4.5)
    if let remaining {
        expect(abs(remaining - 0.5) < 0.0001, "单调预算扣减到 0.5 秒")
    } else {
        fatalError("FAIL: 5 秒内应保留剩余预算")
    }
    expect(remainingProxyBudget(started: started, now: started + 5) == nil, "5 秒整预算耗尽")
    expect(remainingProxyBudget(started: started, now: started + 6) == nil, "超过预算不再保底")

    let exhausted = evaluateExplicitProxyProbe(portCheck: .budgetExhausted,
                                               exitCode: nil, output: nil)
    expect(exhausted.kind == .unreachable, "预算耗尽判不通")
    expect(exhausted.summaryText == "代理不通", "预算耗尽使用代理不通文案")
    expect(exhausted.reasonText?.contains("预算") == true, "预算耗尽说明原因")

    let timed = runTool("/bin/sh", ["-c", "printf hello; exec sleep 5"], timeout: 0.5)
    expect(timed.timedOut, "runTool 超时标记")
    expect(timed.output.contains("hello"), "超时前输出已读取")
}
