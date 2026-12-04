import Foundation
import Darwin
import Network

// MARK: - 探测结果

struct CurlProbeOutput: Equatable {
    var httpCode: Int?
    var timeTotal: Double?
    var remoteIP: String?
    var errorText: String = ""

    var latencyMs: Int? { timeTotal.map { Int(($0 * 1000).rounded()) } }
}

func parseCurlProbeOutput(_ raw: String) -> CurlProbeOutput {
    var output = CurlProbeOutput()
    var other: [String] = []
    for rawLine in raw.split(whereSeparator: \.isNewline) {
        let line = String(rawLine).trimmingCharacters(in: .whitespaces)
        guard line.hasPrefix("FERRET|") else {
            if !line.isEmpty { other.append(line) }
            continue
        }
        let parts = line.split(separator: "|", omittingEmptySubsequences: false).map(String.init)
        guard parts.count >= 4 else { continue }
        if parts[1] != "000", let code = Int(parts[1]) { output.httpCode = code }
        if let time = Double(parts[2]), time >= 0 { output.timeTotal = time }
        if !parts[3].isEmpty { output.remoteIP = parts[3] }
    }
    output.errorText = other.joined(separator: "\n")
    return output
}

func curlFailureReason(_ exitCode: Int32, _ errorText: String) -> String {
    let base: String
    switch exitCode {
    case 6: base = "无法解析探测地址"
    case 7: base = "连接失败"
    case 28: base = "请求超时（5 秒）"
    case 35: base = "TLS 握手失败"
    case 52, 56: base = "连接被重置或未返回数据"
    case 60: base = "证书校验失败"
    default: base = "curl 退出码 \(exitCode)"
    }
    let detail = errorText.trimmingCharacters(in: .whitespacesAndNewlines)
    return detail.isEmpty ? base : base + "：" + detail
}

/// 仅当退出码 0、HTTP 204 且 remote_ip 最长前缀明确落到候选 utun 时判为通畅。
func evaluateTUNProbe(exitCode: Int32, output: CurlProbeOutput,
                      routes: [IPv4Route], candidateInterfaces: [String]) -> ProbeOutcome {
    if exitCode != 0 {
        return ProbeOutcome(kind: .unreachable, summaryText: "TUN 不通",
                            reasonText: curlFailureReason(exitCode, output.errorText), latencyMs: nil)
    }
    guard let code = output.httpCode else {
        return ProbeOutcome(kind: .unreachable, summaryText: "TUN 不通", reasonText: "未取得 HTTP 状态", latencyMs: nil)
    }
    guard code == 204 else {
        return ProbeOutcome(kind: .unreachable, summaryText: "TUN 不通",
                            reasonText: "HTTP 状态 \(code)（预期 204）", latencyMs: nil)
    }
    guard let remoteIP = output.remoteIP else {
        return ProbeOutcome(kind: .unreachable, summaryText: "TUN 不通", reasonText: "响应未返回 remote_ip", latencyMs: nil)
    }
    switch matchIPv4Route(ip: remoteIP, routes: routes) {
    case .none:
        return ProbeOutcome(kind: .unreachable, summaryText: "TUN 不通",
                            reasonText: "remote_ip \(remoteIP) 无匹配路由", latencyMs: nil)
    case .conflict(let conflicting):
        let names = conflicting.map(\.netif).joined(separator: " / ")
        return ProbeOutcome(kind: .unreachable, summaryText: "TUN 不通",
                            reasonText: "路由冲突：\(names)", latencyMs: nil)
    case .matched(let route):
        guard candidateInterfaces.contains(route.netif) else {
            let candidates = candidateInterfaces.joined(separator: ", ")
            return ProbeOutcome(kind: .unreachable, summaryText: "TUN 不通",
                                reasonText: "路径不匹配：remote_ip 经 \(route.netif)，候选 TUN 为 \(candidates)",
                                latencyMs: nil)
        }
        let latency = output.latencyMs ?? 0
        return ProbeOutcome(kind: .reachable, summaryText: "通畅 · \(latency) ms",
                            reasonText: nil, latencyMs: latency, matchedInterface: route.netif)
    }
}

let proxyProbeBudgetSeconds: TimeInterval = 5.0

/// 单调时钟预算；nil 表示 5 秒已耗尽。
func remainingProxyBudget(started: TimeInterval, now: TimeInterval) -> TimeInterval? {
    let remaining = proxyProbeBudgetSeconds - (now - started)
    return remaining > 0 ? remaining : nil
}

enum ProxyPortCheck: Equatable {
    case connected
    case refusedLoopback
    case refused
    case timedOut
    case budgetExhausted
    case failed(String)
}

func evaluateExplicitProxyProbe(portCheck: ProxyPortCheck, exitCode: Int32?, output: CurlProbeOutput?) -> ProbeOutcome {
    switch portCheck {
    case .refusedLoopback:
        return ProbeOutcome(kind: .notRunning, summaryText: "代理未启动",
                            reasonText: "代理端口拒绝连接", latencyMs: nil)
    case .refused:
        return ProbeOutcome(kind: .unreachable, summaryText: "代理不通",
                            reasonText: "代理端口拒绝连接", latencyMs: nil)
    case .timedOut:
        return ProbeOutcome(kind: .unreachable, summaryText: "代理不通",
                            reasonText: "连接代理端口超时（1 秒）", latencyMs: nil)
    case .budgetExhausted:
        return ProbeOutcome(kind: .unreachable, summaryText: "代理不通",
                            reasonText: "探测预算已用完（5 秒）", latencyMs: nil)
    case .failed(let message):
        return ProbeOutcome(kind: .unreachable, summaryText: "代理不通",
                            reasonText: "连接代理端口失败：\(message)", latencyMs: nil)
    case .connected:
        break
    }
    guard let exitCode, let output else {
        return ProbeOutcome(kind: .unreachable, summaryText: "代理不通",
                            reasonText: "代理连通后未执行探测", latencyMs: nil)
    }
    if exitCode != 0 {
        return ProbeOutcome(kind: .unreachable, summaryText: "代理不通",
                            reasonText: curlFailureReason(exitCode, output.errorText), latencyMs: nil)
    }
    guard let code = output.httpCode else {
        return ProbeOutcome(kind: .unreachable, summaryText: "代理不通", reasonText: "未取得 HTTP 状态", latencyMs: nil)
    }
    guard code == 204 else {
        return ProbeOutcome(kind: .unreachable, summaryText: "代理不通",
                            reasonText: "HTTP 状态 \(code)（预期 204）", latencyMs: nil)
    }
    let latency = output.latencyMs ?? 0
    return ProbeOutcome(kind: .reachable, summaryText: "通畅 · \(latency) ms", reasonText: nil, latencyMs: latency)
}

extension ProxyHealth {
    /// 全部探测在后台串行执行；completion 固定回到主线程，可直接更新 UI。
    static func probe(mode: ProxyMode, manualURL: String?, completion: @escaping (ProxyHealthResult) -> Void) {
        probeQueue.async {
            let result = autoreleasepool { runProbe(mode: mode, manualURL: manualURL) }
            DispatchQueue.main.async { completion(result) }
        }
    }

    static func makeResult(source: ProxySource, outcome: ProbeOutcome, probeURL: String,
                           httpCode: Int?, remoteIP: String?, checkedAt: Date) -> ProxyHealthResult {
        let label = modeLabel(source)
        var lines = ["模式：\(label)"]
        switch source {
        case .tun(let interface):
            lines.append("接口：\(interface)")
        case .system(let inspection):
            lines.append("代理地址：\(inspection.proxyURL ?? "")（\(inspection.kindLabel)）")
            if inspection.pacEnabled {
                lines.append("PAC：已启用（\(inspection.pacURL ?? "未提供地址")），未执行")
            }
        case .manual(let url):
            lines.append("代理地址：\(url)")
        }
        lines.append("探测地址：\(probeURL)")
        if let httpCode { lines.append("HTTP 状态：\(httpCode)") }
        if let remoteIP { lines.append("remote_ip：\(remoteIP)") }
        if let latency = outcome.latencyMs { lines.append("延迟：\(latency) ms") }
        if let reason = outcome.reasonText, !reason.isEmpty { lines.append("原因：\(reason)") }
        lines.append("检查时间：\(timestamp(checkedAt))")
        return ProxyHealthResult(kind: outcome.kind, modeLabel: label, summaryText: outcome.summaryText,
                                 detailText: lines.joined(separator: "\n"), latencyMs: outcome.latencyMs,
                                 checkedAt: checkedAt)
    }

    static func missingResult(mode: ProxyMode, failed: Bool, reason: String, checkedAt: Date) -> ProxyHealthResult {
        let kind: ProxyStatusKind = failed ? .unreachable : .none
        let summary = failed ? "检测失败" : "未检测到代理"
        let label: String
        switch mode {
        case .auto: label = failed ? "本机代理" : "自动"
        case .tun: label = "TUN"
        case .system: label = "系统代理"
        case .manual: label = "手动代理"
        }
        let detail = ["模式：\(label)", "原因：\(reason)", "检查时间：\(timestamp(checkedAt))"].joined(separator: "\n")
        return ProxyHealthResult(kind: kind, modeLabel: label, summaryText: summary,
                                 detailText: detail, latencyMs: nil, checkedAt: checkedAt)
    }

    static func modeLabel(_ source: ProxySource) -> String {
        switch source {
        case .tun(let interface): return "TUN (\(interface))"
        case .system(let inspection): return "系统代理 \(inspection.endpoint ?? "")"
        case .manual(let url): return "手动代理 \(ProxyEndpoint(url: url)?.label ?? url)"
        }
    }

    static func timestamp(_ date: Date) -> String {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.timeZone = TimeZone.current
        formatter.dateFormat = "yyyy-MM-dd HH:mm:ss"
        return formatter.string(from: date)
    }

    // MARK: 后台执行

    private static let probeQueue = DispatchQueue(label: "local.ferret.proxy.health", qos: .utility)

    private static func runProbe(mode: ProxyMode, manualURL: String?) -> ProxyHealthResult {
        var detection = ProxyDetection()
        if mode == .auto || mode == .tun {
            let run = runTool("/usr/sbin/netstat", ["-rn", "-f", "inet"], timeout: 3)
            if let error = run.error { detection.routesError = error } else { detection.routes = parseIPv4Routes(run.output) }
        }
        if mode == .auto || mode == .system {
            let run = runTool("/usr/sbin/scutil", ["--proxy"], timeout: 3)
            if let error = run.error { detection.systemError = error } else { detection.system = parseSystemProxy(run.output) }
        }
        let selection = selectProxySource(mode: mode, manualURL: manualURL, detection: detection)
        guard let source = selection.source else {
            return missingResult(mode: mode, failed: selection.failed, reason: selection.reason, checkedAt: Date())
        }
        switch source {
        case .tun(let interface):
            return probeTUN(interface: interface, routes: detection.routes)
        case .system(let inspection):
            guard let endpoint = ProxyEndpoint(inspection: inspection) else {
                return missingResult(mode: mode, failed: true, reason: "系统代理地址无效", checkedAt: Date())
            }
            return probeProxy(source: source, endpoint: endpoint)
        case .manual(let url):
            guard let endpoint = ProxyEndpoint(url: url) else {
                return missingResult(mode: mode, failed: true, reason: "手动代理地址无效", checkedAt: Date())
            }
            return probeProxy(source: source, endpoint: endpoint)
        }
    }

    private static func probeTUN(interface: String, routes: [IPv4Route]) -> ProxyHealthResult {
        let arguments = ["-q", "--ipv4", "--noproxy", "*", "--silent", "--show-error", "--max-time", "5",
                         "-o", "/dev/null", "-w", "\nFERRET|%{http_code}|%{time_total}|%{remote_ip}",
                         defaultProbeURL]
        let run = runTool("/usr/bin/curl", arguments, timeout: 6.5)
        let output = parseCurlProbeOutput(run.output + "\n" + run.errorOutput)
        let exitCode: Int32 = run.timedOut ? 28 : run.status
        let outcome = evaluateTUNProbe(exitCode: exitCode, output: output, routes: routes,
                                       candidateInterfaces: detectTUNInterfaces(routes))
        let labelInterface = outcome.matchedInterface ?? interface
        return makeResult(source: .tun(interface: labelInterface), outcome: outcome, probeURL: defaultProbeURL,
                          httpCode: output.httpCode, remoteIP: output.remoteIP, checkedAt: Date())
    }

    private static func probeProxy(source: ProxySource, endpoint: ProxyEndpoint) -> ProxyHealthResult {
        let started = ProcessInfo.processInfo.systemUptime
        let portCheck = checkProxyPort(host: endpoint.host, port: endpoint.port, timeout: 1)
        var output = CurlProbeOutput()
        var exitCode: Int32?
        var finalCheck = portCheck
        if portCheck == .connected {
            if let remaining = remainingProxyBudget(started: started,
                                                    now: ProcessInfo.processInfo.systemUptime) {
                let arguments = ["-q", "--proxy", endpoint.url, "--noproxy", "", "--silent", "--show-error",
                                 "--max-time", String(format: "%.3f", remaining), "-o", "/dev/null",
                                 "-w", "\nFERRET|%{http_code}|%{time_total}|%{remote_ip}", defaultProbeURL]
                let run = runTool("/usr/bin/curl", arguments, timeout: remaining)
                output = parseCurlProbeOutput(run.output + "\n" + run.errorOutput)
                exitCode = run.timedOut ? 28 : run.status
            } else {
                finalCheck = .budgetExhausted
            }
        }
        let outcome = evaluateExplicitProxyProbe(portCheck: finalCheck,
                                                 exitCode: exitCode, output: exitCode == nil ? nil : output)
        return makeResult(source: source, outcome: outcome, probeURL: defaultProbeURL,
                          httpCode: output.httpCode, remoteIP: output.remoteIP, checkedAt: Date())
    }

    private static func checkProxyPort(host: String, port: Int, timeout: TimeInterval) -> ProxyPortCheck {
        guard let nwPort = NWEndpoint.Port(rawValue: UInt16(port)) else { return .failed("端口无效") }
        let queue = DispatchQueue(label: "local.ferret.proxy.port", qos: .utility)
        let connection = NWConnection(host: NWEndpoint.Host(host), port: nwPort, using: .tcp)
        let lock = NSLock()
        let semaphore = DispatchSemaphore(value: 0)
        var settled = false
        var check = ProxyPortCheck.timedOut

        func settle(_ value: ProxyPortCheck) {
            lock.lock()
            if settled { lock.unlock(); return }
            settled = true
            check = value
            lock.unlock()
            semaphore.signal()
        }

        connection.stateUpdateHandler = { state in
            switch state {
            case .ready:
                settle(.connected)
            case .waiting(let error):
                if case let .posix(code) = error, code == .ECONNREFUSED {
                    settle(isLoopbackHost(host) ? .refusedLoopback : .refused)
                }
            case .failed(let error):
                if case let .posix(code) = error, code == .ECONNREFUSED {
                    settle(isLoopbackHost(host) ? .refusedLoopback : .refused)
                } else {
                    settle(.failed(error.localizedDescription))
                }
            default:
                break
            }
        }
        connection.start(queue: queue)
        if semaphore.wait(timeout: .now() + timeout) == .timedOut { settle(.timedOut) }
        connection.cancel()
        lock.lock()
        let result = check
        lock.unlock()
        return result
    }

    private static func isLoopbackHost(_ host: String) -> Bool {
        let text = host.lowercased()
        return text == "localhost" || text == "::1" || text == "0:0:0:0:0:0:0:1" || text.hasPrefix("127.")
    }
}

// MARK: - 进程调用

struct ToolRunResult {
    var status: Int32
    var output: String
    var errorOutput: String
    var timedOut: Bool
    var launchError: String?

    var error: String? {
        if let launchError { return launchError }
        if timedOut { return "命令超时" }
        guard status != 0 else { return nil }
        let text = (errorOutput.isEmpty ? output : errorOutput).trimmingCharacters(in: .whitespacesAndNewlines)
        return text.isEmpty ? "退出码 \(status)" : "退出码 \(status)：\(text)"
    }
}

func runTool(_ executable: String, _ arguments: [String], timeout: TimeInterval) -> ToolRunResult {
    let process = Process()
    process.executableURL = URL(fileURLWithPath: executable)
    process.arguments = arguments
    process.standardInput = FileHandle.nullDevice
    let outPipe = Pipe()
    let errPipe = Pipe()
    process.standardOutput = outPipe
    process.standardError = errPipe
    let outHandle = outPipe.fileHandleForReading
    let errHandle = errPipe.fileHandleForReading
    for handle in [outHandle, errHandle] {
        let flags = fcntl(handle.fileDescriptor, F_GETFL)
        guard flags >= 0, fcntl(handle.fileDescriptor, F_SETFL, flags | O_NONBLOCK) == 0 else {
            for pipe in [outHandle, errHandle, outPipe.fileHandleForWriting, errPipe.fileHandleForWriting] {
                try? pipe.close()
            }
            return ToolRunResult(status: -1, output: "", errorOutput: "", timedOut: false,
                                 launchError: "无法读取命令输出")
        }
    }
    do {
        try process.run()
    } catch {
        for pipe in [outHandle, errHandle, outPipe.fileHandleForWriting, errPipe.fileHandleForWriting] {
            try? pipe.close()
        }
        return ToolRunResult(status: -1, output: "", errorOutput: "", timedOut: false,
                             launchError: error.localizedDescription)
    }
    try? outPipe.fileHandleForWriting.close()
    try? errPipe.fileHandleForWriting.close()
    defer {
        try? outHandle.close()
        try? errHandle.close()
    }

    var output = Data()
    var errors = Data()
    var buffer = [UInt8](repeating: 0, count: 65_536)
    func drain(_ handle: FileHandle, into target: inout Data) -> Int {
        let count = read(handle.fileDescriptor, &buffer, buffer.count)
        if count > 0 { target.append(buffer, count: count) }
        return max(0, count)
    }

    let deadline = ProcessInfo.processInfo.systemUptime + max(0, timeout)
    var timedOut = false
    var killDeadline: TimeInterval?
    while true {
        let running = process.isRunning
        let outCount = drain(outHandle, into: &output)
        let errCount = drain(errHandle, into: &errors)
        let now = ProcessInfo.processInfo.systemUptime
        if !running && outCount == 0 && errCount == 0 { break }
        if !timedOut && now >= deadline {
            timedOut = true
            process.terminate()
            killDeadline = now + 0.5
        }
        if let limit = killDeadline, now >= limit, process.isRunning {
            kill(process.processIdentifier, SIGKILL)
            killDeadline = nil
        }
        if timedOut && now > deadline + 2.0 { break }
        if running && outCount == 0 && errCount == 0 {
            usleep(10_000)
        }
    }
    let status = process.isRunning ? -1 : process.terminationStatus
    return ToolRunResult(status: status,
                         output: String(data: output, encoding: .utf8) ?? "",
                         errorOutput: String(data: errors, encoding: .utf8) ?? "",
                         timedOut: timedOut, launchError: nil)
}
