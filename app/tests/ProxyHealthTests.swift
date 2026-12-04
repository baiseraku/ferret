import Foundation

private var proxyCheckCount = 0

func expect(_ condition: @autoclosure () -> Bool, _ message: String) {
    proxyCheckCount += 1
    guard condition() else { fatalError("FAIL: " + message) }
}

private let fullTable = """
Routing tables

Internet:
Destination Gateway Flags Netif Expire
default 192.168.0.1 UGScg en0
1 198.18.0.1 UGSc utun1024
2/7 198.18.0.1 UGSc utun1024
8/5 198.18.0.1 UGSc utun1024
64/2 198.18.0.1 UGSc utun1024
127 127.0.0.1 UCS lo0
128.0/1 198.18.0.1 UGSc utun1024
192.168.0 link#11 UCS en0 !
192.168.0.1/32 link#11 UCS en0 !
198.18.0.1 198.18.0.1 UH utun1024
"""

private let plainTable = "default 192.168.0.1 UGScg en0\n192.168 link#11 UCS en0\n"
private let httpsProxy = "HTTPSEnable : 1\nHTTPSPort : 7897\nHTTPSProxy : 127.0.0.1\nHTTPEnable : 0\nSOCKSEnable : 0\n"

private func route(_ cidr: String, _ routes: [IPv4Route]) -> IPv4Route? {
    routes.first { $0.cidr == cidr }
}

private func matched(_ ip: String, _ routes: [IPv4Route]) -> String? {
    if case .matched(let route) = matchIPv4Route(ip: ip, routes: routes) {
        return route.cidr + " " + route.netif
    }
    return nil
}

private func conflict(_ ip: String, _ routes: [IPv4Route]) -> Set<String>? {
    if case .conflict(let list) = matchIPv4Route(ip: ip, routes: routes) {
        return Set(list.map(\.netif))
    }
    return nil
}

private func detect(_ table: String, _ system: SystemProxyInspection = .empty,
                    routesError: String? = nil, systemError: String? = nil) -> ProxyDetection {
    ProxyDetection(routes: parseIPv4Routes(table), routesError: routesError, system: system, systemError: systemError)
}

private func selection(_ mode: ProxyMode, _ manual: String? = nil,
                       _ detection: ProxyDetection = ProxyDetection()) -> ProxySelection {
    selectProxySource(mode: mode, manualURL: manual, detection: detection)
}

private func sourceSummary(_ selection: ProxySelection) -> String {
    switch selection.source {
    case .tun(let interface)?: return "tun:" + interface
    case .system(let inspection)?: return "system:" + (inspection.endpoint ?? "")
    case .manual(let url)?: return "manual:" + url
    case nil: return "none"
    }
}

private func accepted(_ raw: String, _ normalized: String) {
    switch validateManualProxyURL(raw) {
    case .success(let value): expect(value == normalized, "\(raw)：得到 \(value)，预期 \(normalized)")
    case .failure(let error): fatalError("FAIL: \(raw) 应接受，得到 \(error.localizedDescription)")
    }
}

private func rejected(_ raw: String, _ fragment: String) {
    switch validateManualProxyURL(raw) {
    case .success(let value): fatalError("FAIL: \(raw) 应拒绝，得到 \(value)")
    case .failure(let error):
        let text = error.errorDescription ?? ""
        expect(text.contains(fragment), "\(raw)：应含“\(fragment)”，实际“\(text)”")
    }
}

private func curl(_ httpCode: Int?, _ timeTotal: Double?, _ remoteIP: String? = nil, _ errorText: String = "") -> CurlProbeOutput {
    CurlProbeOutput(httpCode: httpCode, timeTotal: timeTotal, remoteIP: remoteIP, errorText: errorText)
}

private func tunProbe(_ routes: [IPv4Route], _ code: Int? = 204, _ remote: String? = "104.16.132.229",
                      exit: Int32 = 0, time: Double = 0.1) -> ProbeOutcome {
    evaluateTUNProbe(exitCode: exit, output: curl(code, time, remote),
                     routes: routes, candidateInterfaces: detectTUNInterfaces(routes))
}

private func proxyProbe(_ check: ProxyPortCheck, _ exit: Int32? = nil,
                        _ output: CurlProbeOutput? = nil) -> ProbeOutcome {
    evaluateExplicitProxyProbe(portCheck: check, exitCode: exit, output: output)
}

private func outcome(_ kind: ProxyStatusKind, _ summary: String, _ latency: Int? = nil,
                     _ reason: String? = nil) -> ProbeOutcome {
    ProbeOutcome(kind: kind, summaryText: summary, reasonText: reason, latencyMs: latency)
}

func runProxyHealthTests() {
    proxyCheckCount = 0
    testRouteParsing()
    testTUNDetection()
    testRouteMatching()
    testSystemProxyParsing()
    testManualProxyValidation()
    testSourceSelection()
    testCurlParsing()
    testTUNEvaluation()
    testExplicitProxyEvaluation()
    testResultFormatting()
    runProxyHealthRouteReviewTests()
    runProxyHealthProbeReviewTests()
    print("PASS: \(proxyCheckCount) proxy health checks")
}

private func testRouteParsing() {
    let routes = parseIPv4Routes(fullTable)
    expect(routes.count == 10, "路由条数 \(routes.count)")
    expect(routes[0].cidr == "0.0.0.0/0" && routes[0].gateway == "192.168.0.1"
           && routes[0].flags == "UGScg" && routes[0].netif == "en0", "default 字段")
    for cidr in ["1.0.0.0/8", "2.0.0.0/7", "64.0.0.0/2", "128.0.0.0/1", "127.0.0.0/8",
                 "192.168.0.0/24", "192.168.0.1/32"] {
        expect(route(cidr, routes) != nil, "缺少 " + cidr)
    }
    expect(parseIPv4Routes("128.0.1/1 198.18.0.1 UGSc utun9\n").first?.cidr == "128.0.0.0/1", "掩掉前缀外的位")
    expect(parseIPv4Routes("Destination Gateway Flags Netif\n999.1.2.3 1.2.3.4 U en0\n10/33 1.2.3.4 U en0\nnonsense\n").isEmpty,
           "跳过表头与非法前缀")
}

private func testTUNDetection() {
    let cases: [(String, [String])] = [
        (fullTable, ["utun1024"]),
        ("default 192.168.0.1 UGScg en0\n0/1 link#5 UGSc utun7\n128/1 link#5 UGSc utun7\n", ["utun7"]),
        ("64/2 10.0.0.1 UGSc utun9\n128/1 10.0.0.1 UGSc utun9\n", ["utun9"]),
        ("default 10.8.0.1 UGSc utun11\n", ["utun11"]),
        ("10 10.8.0.1 UGS utun5\n192.168 10.8.0.1 UGS utun5\n172.16 10.8.0.1 UGS utun5\n", []),
        ("198.18.0.1 198.18.0.1 UH utun9\n", []),
        ("10 198.18.0.1 UGSc utun3\n", []),
        ("8/5 198.18.0.1 GSc utun4\n", []),
        ("1 198.18.0.1 UGSc en5\n", []),
        ("default 192.168.0.1 UGScg en0\n1 198.18.0.1 UGSc utun10\n1 198.18.0.1 UGSc utun2\n", ["utun2", "utun10"])
    ]
    for (table, expected) in cases {
        expect(detectTUNInterfaces(parseIPv4Routes(table)) == expected, "TUN 识别：\(table.prefix(32))")
    }
}

private func testRouteMatching() {
    let routes = parseIPv4Routes("default 192.168.0.1 UGScg en0\n8/5 198.18.0.1 UGSc utun1024\n8.8.8.0/24 link#11 UCS en0\n1 198.18.0.1 UGSc utun1024\n")
    expect(matched("8.8.8.8", routes) == "8.8.8.0/24 en0", "最长前缀 /24")
    expect(matched("9.9.9.9", routes) == "8.0.0.0/5 utun1024", "命中更短前缀")
    expect(matched("223.5.5.5", routes) == "0.0.0.0/0 en0", "回退默认路由")
    expect(matchIPv4Route(ip: "8.8.8.8", routes: parseIPv4Routes("127 127.0.0.1 UCS lo0\n")) == .none, "无命中")
    expect(matchIPv4Route(ip: "not-an-ip", routes: routes) == .none, "非法 IP 无命中")
    let conflicts = parseIPv4Routes("default 192.168.0.1 UGScg en0\n8.8.8.0/24 link#11 UCS en0\n8.8.8.0/24 198.18.0.1 UGSc utun1024\n")
    expect(conflict("8.8.8.8", conflicts) == ["en0", "utun1024"], "同长度不同接口冲突")
    let duplicate = parseIPv4Routes("8.8.8.0/24 link#11 UCS en0\n8.8.8.0/24 link#12 UCS en0\n")
    expect(matched("8.8.8.8", duplicate) == "8.8.8.0/24 en0", "同接口重复不算冲突")
}

private func testSystemProxyParsing() {
    let disabled = parseSystemProxy("<dictionary> {\nHTTPEnable : 0\nHTTPSEnable : 0\nProxyAutoConfigEnable : 0\nSOCKSEnable : 0\n}\n")
    expect(!disabled.isEnabled && disabled.kind == nil && !disabled.pacEnabled, "全部关闭")
    let https = parseSystemProxy(httpsProxy)
    expect(https.kind == .https && https.proxyURL == "http://127.0.0.1:7897" && https.endpoint == "127.0.0.1:7897", "HTTPS 静态代理")
    let http = parseSystemProxy("HTTPEnable : 1\nHTTPProxy : 10.0.0.2\nHTTPPort : 8080\nHTTPSEnable : 0\n")
    expect(http.kind == .http && http.proxyURL == "http://10.0.0.2:8080", "回退 HTTP")
    let socks = parseSystemProxy("HTTPSEnable : 0\nSOCKSEnable : 1\nSOCKSProxy : 127.0.0.1\nSOCKSPort : 1080\n")
    expect(socks.kind == .socks && socks.proxyURL == "socks5h://127.0.0.1:1080", "SOCKS 用 socks5h")
    let ipv6 = parseSystemProxy("HTTPSEnable : 1\nHTTPSProxy : ::1\nHTTPSPort : 7897\n")
    expect(ipv6.proxyURL == "http://[::1]:7897" && ipv6.endpoint == "[::1]:7897", "IPv6 方括号")
    let priority = parseSystemProxy("HTTPEnable : 1\nHTTPProxy : 127.0.0.1\nHTTPPort : 8080\nHTTPSEnable : 1\nHTTPSProxy : 127.0.0.1\nHTTPSPort : 7897\nSOCKSEnable : 1\nSOCKSProxy : 127.0.0.1\nSOCKSPort : 1080\n")
    expect(priority.kind == .https && priority.port == 7897, "HTTPS 优先")
    expect(!parseSystemProxy("HTTPSEnable : 1\nHTTPSProxy :\nHTTPSPort : 7897\n").isEnabled
           && !parseSystemProxy("HTTPEnable : 1\nHTTPProxy : 127.0.0.1\nHTTPPort : 0\n").isEnabled, "空主机或端口 0 忽略")
    let pac = parseSystemProxy("HTTPEnable : 0\nProxyAutoConfigEnable : 1\nProxyAutoConfigURLString : http://example.com/proxy.pac\n")
    expect(pac.pacEnabled && pac.pacURL == "http://example.com/proxy.pac" && !pac.isEnabled, "PAC 不算静态代理")
}

private func testManualProxyValidation() {
    let valid: [(String, String)] = [
        ("http://127.0.0.1:7897", "http://127.0.0.1:7897"),
        ("https://LOCALHOST:8080", "https://localhost:8080"),
        ("socks5h://127.0.0.1:1080", "socks5h://127.0.0.1:1080"),
        ("  http://127.0.0.1:7897  ", "http://127.0.0.1:7897"),
        ("HTTP://127.0.0.1:7897/", "http://127.0.0.1:7897"),
        ("http://[::1]:7897", "http://[::1]:7897"),
    ]
    for (raw, normalized) in valid { accepted(raw, normalized) }
    let invalid: [(String, String)] = [
        ("", "地址为空"), ("127.0.0.1:7897", "缺少协议前缀"),
        ("ftp://127.0.0.1:21", "只支持"), ("http://user:pass@127.0.0.1:7897", "账号或密码"),
        ("http://127.0.0.1:7897/path", "路径"), ("http://127.0.0.1:7897?x=1", "路径"),
        ("http://127.0.0.1", "缺少端口"), ("http://:7897", "缺少主机"), ("http://127.0.0.1:0", "端口需在"),
        ("http://999.1.1.1:7897", "主机无效"),
        ("http://::1:7897", "方括号"), ("http://bad host:7897", "空白"),
        ("http://[::1:7897", "缺少右方括号")
    ]
    for (raw, fragment) in invalid { rejected(raw, fragment) }
    switch ProxyHealth.validateManualProxyURL("http://127.0.0.1:7897") {
    case .success(let url): expect(url == "http://127.0.0.1:7897", "静态入口")
    case .failure(let error): fatalError("FAIL: 静态入口应接受，得到 \(error.localizedDescription)")
    }
    let errorText = ProxyConfigError.invalid("测试").errorDescription ?? ""
    expect(errorText.contains("代理地址无效") && errorText.contains("测试"), "错误描述")
}

private func testSourceSelection() {
    let tunDetection = detect(fullTable, parseSystemProxy(httpsProxy))
    expect(sourceSummary(selection(.auto, "http://127.0.0.1:7897", tunDetection)) == "tun:utun1024", "auto 优先 TUN")
    let plain = detect(plainTable, parseSystemProxy(httpsProxy))
    expect(sourceSummary(selection(.auto, "http://127.0.0.1:7897", plain)) == "system:127.0.0.1:7897", "auto 回退系统代理")
    expect(sourceSummary(selection(.auto, "HTTP://127.0.0.1:7897/", ProxyDetection())) == "manual:http://127.0.0.1:7897", "auto 回退手动代理")
    let nothing = selection(.auto)
    expect(nothing.source == nil && !nothing.failed
           && nothing.reason.contains("未检测到 TUN 接口") && nothing.reason.contains("未保存手动代理地址"), "auto 无来源")
    let allFailed = selection(.auto, nil, ProxyDetection(routesError: "netstat 不可用", systemError: "scutil 不可用"))
    expect(allFailed.source == nil && allFailed.failed
           && allFailed.reason.contains("读取路由表失败") && allFailed.reason.contains("读取系统代理失败"), "命令失败且无来源")
    expect(sourceSummary(selection(.tun, nil, detect(fullTable))) == "tun:utun1024", "显式 TUN")
    let noTUN = selection(.tun, nil, detect(plainTable))
    expect(noTUN.source == nil && !noTUN.failed && noTUN.reason.contains("TUN"), "显式 TUN 找不到接口")
    expect(selection(.tun, nil, ProxyDetection(routesError: "失败")).failed, "显式 TUN 读取失败")
    expect(sourceSummary(selection(.system, nil, detect("", parseSystemProxy(httpsProxy)))) == "system:127.0.0.1:7897", "显式系统代理")
    let systemOff = selection(.system, nil, ProxyDetection())
    expect(systemOff.source == nil && !systemOff.failed && systemOff.reason.contains("未启用"), "系统代理未启用")
    let pac = selection(.system, nil, detect("", parseSystemProxy("ProxyAutoConfigEnable : 1\nProxyAutoConfigURLString : http://x/p.pac\n")))
    expect(pac.source == nil && pac.reason.contains("PAC 已启用"), "PAC 未执行需说明")
    let manualBad = selection(.manual, "http://bad host:7897", ProxyDetection())
    expect(manualBad.source == nil && manualBad.failed && manualBad.reason.contains("无效"), "手动代理非法")
}

private func testCurlParsing() {
    let parsed = parseCurlProbeOutput("curl: (28) timed out\nFERRET|204|0.123456|104.16.132.229\n")
    expect(parsed.httpCode == 204 && parsed.remoteIP == "104.16.132.229" && parsed.latencyMs == 123, "解析状态、IP 和毫秒")
    expect(parsed.errorText == "curl: (28) timed out", "保留 stderr")
    let noStatus = parseCurlProbeOutput("FERRET|000|5.000123|")
    expect(noStatus.httpCode == nil && noStatus.remoteIP == nil, "000 与空 remote_ip")
}

private func testTUNEvaluation() {
    let routes = parseIPv4Routes(fullTable)
    let success = tunProbe(routes, 204, "104.16.132.229", exit: 0, time: 0.123)
    expect(success.kind == .reachable && success.summaryText == "通畅 · 123 ms" && success.latencyMs == 123, "TUN 通畅")
    let timeout = tunProbe(routes, nil, nil, exit: 28, time: 5)
    expect(timeout.kind == .unreachable && timeout.summaryText == "TUN 不通"
           && timeout.reasonText?.contains("超时") == true, "TUN 超时")
    let wrongStatus = tunProbe(routes, 200)
    expect(wrongStatus.kind == .unreachable && wrongStatus.reasonText?.contains("204") == true, "非 204 判不通")
    let mismatch = tunProbe(routes, 204, "20.1.2.3")
    expect(mismatch.kind == .unreachable && mismatch.reasonText?.contains("en0") == true, "路径不符提示实际接口")
    let conflictOutcome = tunProbe(parseIPv4Routes(fullTable + "\n104.16.132.0/24 198.18.0.1 UGSc utun1024\n104.16.132.0/24 link#11 UCS en0\n"))
    expect(conflictOutcome.kind == .unreachable && conflictOutcome.reasonText?.contains("冲突") == true, "路由冲突判不通")
    let noRoute = evaluateTUNProbe(exitCode: 0, output: curl(204, 0.1, "8.8.8.8"),
                                   routes: parseIPv4Routes("127 127.0.0.1 UCS lo0\n"), candidateInterfaces: ["utun1024"])
    expect(noRoute.kind == .unreachable && noRoute.reasonText?.contains("无匹配路由") == true, "无匹配路由")
    let noRemote = tunProbe(routes, 204, nil)
    expect(noRemote.kind == .unreachable && noRemote.reasonText?.contains("remote_ip") == true, "缺少 remote_ip")
}

private func testExplicitProxyEvaluation() {
    let success = proxyProbe(.connected, 0, curl(204, 0.045, "104.16.132.229"))
    expect(success.kind == .reachable && success.summaryText == "通畅 · 45 ms" && success.latencyMs == 45, "代理通畅")
    let refused = proxyProbe(.refusedLoopback)
    expect(refused.kind == .notRunning && refused.summaryText == "代理未启动", "环回拒绝判未启动")
    let remoteRefused = proxyProbe(.refused)
    expect(remoteRefused.kind == .unreachable && remoteRefused.summaryText == "代理不通", "非环回拒绝判不通")
    expect(proxyProbe(.timedOut).reasonText?.contains("超时") == true, "端口超时")
    let curlTimeout = proxyProbe(.connected, 28, curl(nil, 5, nil, "timed out"))
    expect(curlTimeout.kind == .unreachable && curlTimeout.reasonText?.contains("超时") == true, "请求超时")
    let non204 = proxyProbe(.connected, 0, curl(200, 0.2, "1.1.1.1"))
    expect(non204.kind == .unreachable && non204.reasonText?.contains("204") == true, "非 204")
}

private func testResultFormatting() {
    expect(ProxyHealth.defaultProbeURL == "https://www.gstatic.com/generate_204", "默认探测地址")
    let checkedAt = Date(timeIntervalSince1970: 1_800_000_000)
    let ok = outcome(.reachable, "通畅 · 123 ms", 123)
    let tun = ProxyHealth.makeResult(source: .tun(interface: "utun1024"), outcome: ok,
                                     probeURL: ProxyHealth.defaultProbeURL, httpCode: 204,
                                     remoteIP: "104.16.132.229", checkedAt: checkedAt)
    expect(tun.kind == .reachable && tun.modeLabel == "TUN (utun1024)" && tun.latencyMs == 123
           && tun.checkedAt == checkedAt, "TUN 标签与延迟")
    expect(tun.detailText.contains("接口：utun1024") && tun.detailText.contains("HTTP 状态：204")
           && tun.detailText.contains("remote_ip：104.16.132.229") && tun.detailText.contains("延迟：123 ms")
           && tun.detailText.contains("检查时间："), "TUN tooltip 字段")
    let system = ProxyHealth.makeResult(source: .system(parseSystemProxy(httpsProxy)), outcome: ok,
                                        probeURL: ProxyHealth.defaultProbeURL, httpCode: 204,
                                        remoteIP: nil, checkedAt: checkedAt)
    expect(system.modeLabel == "系统代理 127.0.0.1:7897"
           && system.detailText.contains("代理地址：http://127.0.0.1:7897")
           && system.detailText.contains("HTTP CONNECT"), "系统代理标签与 tooltip")
    let pac = parseSystemProxy("HTTPSEnable : 1\nHTTPSProxy : 127.0.0.1\nHTTPSPort : 7897\nProxyAutoConfigEnable : 1\nProxyAutoConfigURLString : http://example.com/p.pac\n")
    let pacResult = ProxyHealth.makeResult(source: .system(pac), outcome: ok,
                                           probeURL: ProxyHealth.defaultProbeURL, httpCode: 204,
                                           remoteIP: nil, checkedAt: checkedAt)
    expect(pacResult.detailText.contains("PAC：已启用") && pacResult.detailText.contains("未执行"), "PAC tooltip")
    let manual = ProxyHealth.makeResult(source: .manual(url: "socks5h://127.0.0.1:1080"), outcome: ok,
                                        probeURL: ProxyHealth.defaultProbeURL, httpCode: 204,
                                        remoteIP: nil, checkedAt: checkedAt)
    expect(manual.modeLabel == "手动代理 127.0.0.1:1080"
           && manual.detailText.contains("代理地址：socks5h://127.0.0.1:1080"), "手动代理标签与 tooltip")
    let failure = ProxyHealth.makeResult(source: .tun(interface: "utun1024"),
                                         outcome: outcome(.unreachable, "TUN 不通", nil, "路径不匹配：remote_ip 经 en0"),
                                         probeURL: ProxyHealth.defaultProbeURL, httpCode: 204,
                                         remoteIP: "20.1.2.3", checkedAt: checkedAt)
    expect(failure.kind == .unreachable && failure.latencyMs == nil
           && failure.detailText.contains("原因：路径不匹配"), "失败结果")
    let none = ProxyHealth.missingResult(mode: .auto, failed: false, reason: "未检测到 TUN 接口", checkedAt: checkedAt)
    expect(none.kind == .none && none.modeLabel == "自动" && none.summaryText == "未检测到代理"
           && none.detailText.contains("原因：未检测到 TUN 接口"), "无代理结果")
    let failed = ProxyHealth.missingResult(mode: .auto, failed: true, reason: "scutil 不可用", checkedAt: checkedAt)
    expect(failed.kind == .unreachable && failed.summaryText == "检测失败", "检测失败结果")
    expect(ProxyMode.allCases.map(\.rawValue) == ["auto", "tun", "system", "manual"]
           && (try? JSONDecoder().decode(ProxyMode.self, from: Data("\"tun\"".utf8))) == .tun, "模式枚举与 Codable")
}
