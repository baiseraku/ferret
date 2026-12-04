import Foundation
import Darwin


enum ProxyMode: String, Codable, CaseIterable {
    case auto, tun, system, manual
}

enum ProxyStatusKind: Equatable {
    case checking, reachable, unreachable, notRunning, none
}

struct ProxyHealthResult: Equatable {
    let kind: ProxyStatusKind
    let modeLabel: String
    let summaryText: String
    let detailText: String
    let latencyMs: Int?
    let checkedAt: Date
}

enum ProxyConfigError: Error, LocalizedError, Equatable {
    case invalid(String)

    var errorDescription: String? {
        switch self {
        case .invalid(let message): return "代理地址无效：\(message)"
        }
    }
}

// MARK: - IPv4 路由

struct IPv4Route: Equatable {
    let destination: String   // 规范化网络地址，如 "1.0.0.0"
    let network: UInt32
    let prefixLength: Int
    let gateway: String
    let flags: String
    let netif: String

    var cidr: String { "\(destination)/\(prefixLength)" }
    var isEnabled: Bool { flags.contains("U") }

    func contains(_ address: UInt32) -> Bool {
        (address & ipv4Mask(prefixLength)) == network
    }
}

func ipv4Mask(_ prefix: Int) -> UInt32 {
    if prefix <= 0 { return 0 }
    if prefix >= 32 { return UInt32.max }
    return UInt32.max << (32 - prefix)
}

func parseIPv4Address(_ text: String) -> UInt32? {
    let parts = text.split(separator: ".", omittingEmptySubsequences: false)
    guard parts.count == 4 else { return nil }
    var value: UInt32 = 0
    for (index, part) in parts.enumerated() {
        guard part.count <= 3, let octet = UInt8(part) else { return nil }
        value |= UInt32(octet) << (24 - index * 8)
    }
    return value
}

func parseIPv4Destination(_ text: String) -> (network: UInt32, prefixLength: Int)? {
    let parts = text.split(separator: ".", omittingEmptySubsequences: false)
    guard (1...4).contains(parts.count) else { return nil }
    var value: UInt32 = 0
    for (index, part) in parts.enumerated() {
        guard part.count <= 3, let octet = UInt8(part) else { return nil }
        value |= UInt32(octet) << (24 - index * 8)
    }
    return (value, parts.count * 8)
}

func formatIPv4Address(_ value: UInt32) -> String {
    [24, 16, 8, 0].map { String((value >> $0) & 0xFF) }.joined(separator: ".")
}

func ipv4InPrefix(_ address: UInt32, base: UInt32, prefix: Int) -> Bool {
    (address & ipv4Mask(prefix)) == (base & ipv4Mask(prefix))
}

/// 解析 `/usr/sbin/netstat -rn -f inet`，兼容 BSD 简写前缀（1、2/7、64/2、128.0/1、default）。
func parseIPv4Routes(_ netstatOutput: String) -> [IPv4Route] {
    var routes: [IPv4Route] = []
    for rawLine in netstatOutput.split(whereSeparator: \.isNewline) {
        let fields = rawLine.split(whereSeparator: { $0 == " " || $0 == "\t" }).map(String.init)
        guard fields.count >= 4 else { continue }
        let flags = fields[2]
        let netif = fields[3]
        guard flags != "Flags", netif != "Netif" else { continue }
        let network: UInt32
        let prefixLength: Int
        if fields[0] == "default" {
            network = 0
            prefixLength = 0
        } else {
            let pieces = fields[0].split(separator: "/", omittingEmptySubsequences: false)
            guard pieces.count <= 2, !pieces[0].isEmpty,
                  let destination = parseIPv4Destination(String(pieces[0])) else { continue }
            if pieces.count == 2 {
                guard let prefix = Int(pieces[1]), (0...32).contains(prefix) else { continue }
                prefixLength = prefix
            } else {
                prefixLength = destination.prefixLength
            }
            network = destination.network & ipv4Mask(prefixLength)
        }
        routes.append(IPv4Route(destination: formatIPv4Address(network), network: network,
                                prefixLength: prefixLength, gateway: fields[1],
                                flags: flags, netif: netif))
    }
    return routes
}

// 只有本机、点对点、私网、组播等特殊用途前缀不算“外网前缀”。
func isPublicIPv4Destination(_ address: UInt32, prefixLength: Int) -> Bool {
    let special: [(UInt32, Int)] = [
        (0x00000000, 8), (0x0A000000, 8), (0x7F000000, 8), (0xA9FE0000, 16),
        (0xAC100000, 12), (0xC0A80000, 16), (0xC6120000, 15), (0xE0000000, 4)
    ]
    let probe = address & ipv4Mask(prefixLength)
    return !special.contains { ipv4InPrefix(probe, base: $0.0, prefix: $0.1) }
}

func isTUNInterfaceName(_ name: String) -> Bool {
    guard name.hasPrefix("utun") else { return false }
    let digits = name.dropFirst(4)
    return !digits.isEmpty && digits.allSatisfy { $0 >= "0" && $0 <= "9" }
}

func tunInterfaceNumber(_ name: String) -> Int {
    Int(name.dropFirst(4)) ?? Int.max
}

/// 识别承担代理转发的 utun：假网关、0/1+128/1、64/2+128/1 或默认路由。
func detectTUNInterfaces(_ routes: [IPv4Route]) -> [String] {
    var grouped: [String: [IPv4Route]] = [:]
    for route in routes where route.isEnabled && isTUNInterfaceName(route.netif) {
        grouped[route.netif, default: []].append(route)
    }
    let detected = grouped.keys.filter { name in
        guard let list = grouped[name] else { return false }
        var hasLowHalf = false, hasHighHalf = false, hasDefault = false
        var hasQuarter = false, hasProxyGateway = false
        for route in list {
            if route.prefixLength == 0 {
                hasDefault = true
            } else if route.prefixLength == 1 && route.network == 0 {
                hasLowHalf = true
            } else if route.prefixLength == 1 && route.network == 0x80000000 {
                hasHighHalf = true
            } else if route.prefixLength == 2 && route.network == 0x40000000 {
                hasQuarter = true
            }
            if route.prefixLength < 32,
               isPublicIPv4Destination(route.network, prefixLength: route.prefixLength),
               let gateway = parseIPv4Address(route.gateway),
               ipv4InPrefix(gateway, base: 0xC6120000, prefix: 15) {
                hasProxyGateway = true
            }
        }
        return hasDefault || (hasLowHalf && hasHighHalf) || (hasQuarter && hasHighHalf) || hasProxyGateway
    }
    return detected.sorted { tunInterfaceNumber($0) < tunInterfaceNumber($1) }
}

enum RouteMatchResult: Equatable {
    case matched(IPv4Route)
    case none
    case conflict([IPv4Route])
}

/// 最长前缀匹配；同长度命中不同接口时报冲突。
func matchIPv4Route(ip: String, routes: [IPv4Route]) -> RouteMatchResult {
    guard let address = parseIPv4Address(ip) else { return .none }
    let hits = routes.filter { $0.isEnabled && $0.contains(address) }
    guard let longest = hits.map(\.prefixLength).max() else { return .none }
    let top = hits.filter { $0.prefixLength == longest }
    var seen = Set<String>()
    var interfaces: [String] = []
    for route in top where seen.insert(route.netif).inserted { interfaces.append(route.netif) }
    if interfaces.count > 1 { return .conflict(top) }
    return .matched(top[0])
}

// MARK: - 系统代理与手动代理

struct SystemProxyInspection: Equatable {
    enum Kind: String, Equatable { case https, http, socks }

    let kind: Kind?
    let host: String?
    let port: Int?
    let pacEnabled: Bool
    let pacURL: String?

    static let empty = SystemProxyInspection(kind: nil, host: nil, port: nil, pacEnabled: false, pacURL: nil)

    var isEnabled: Bool { proxyURL != nil }

    var proxyURL: String? {
        guard let kind, let host, let port else { return nil }
        let scheme = kind == .socks ? "socks5h" : "http"
        return scheme + "://" + bracketedHost(host) + ":" + String(port)
    }

    var endpoint: String? {
        guard let host, let port else { return nil }
        return bracketedHost(host) + ":" + String(port)
    }

    var kindLabel: String {
        switch kind {
        case .https?: return "HTTPS 静态代理（HTTP CONNECT）"
        case .http?: return "HTTP 静态代理（HTTP CONNECT）"
        case .socks?: return "SOCKS 静态代理"
        case nil: return "系统代理"
        }
    }
}

func bracketedHost(_ host: String) -> String {
    host.contains(":") && !host.hasPrefix("[") ? "[\(host)]" : host
}

func isValidIPv6Address(_ text: String) -> Bool {
    guard !text.isEmpty, !text.contains("%") else { return false }
    var address = in6_addr()
    return text.withCString { inet_pton(AF_INET6, $0, &address) == 1 }
}

func isValidHostname(_ text: String) -> Bool {
    guard !text.isEmpty, text.count <= 253 else { return false }
    let allowed = CharacterSet(charactersIn: "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_")
    let labels = text.split(separator: ".", omittingEmptySubsequences: false)
    guard !labels.isEmpty else { return false }
    for label in labels {
        guard (1...63).contains(label.count),
              label.unicodeScalars.allSatisfy({ allowed.contains($0) }),
              label.first != "-", label.last != "-" else { return false }
    }
    return true
}

func isValidIPv4OrHostname(_ text: String) -> Bool {
    if text.allSatisfy({ ($0 >= "0" && $0 <= "9") || $0 == "." }) {
        return parseIPv4Address(text) != nil
    }
    return isValidHostname(text)
}

func normalizedProxyHost(_ text: String) -> String? {
    var host = text.trimmingCharacters(in: .whitespacesAndNewlines)
    if host.hasPrefix("["), host.hasSuffix("]") { host = String(host.dropFirst().dropLast()) }
    guard !host.isEmpty else { return nil }
    if host.contains(":") { return isValidIPv6Address(host) ? host : nil }
    return isValidIPv4OrHostname(host) ? host : nil
}

/// 解析 `/usr/sbin/scutil --proxy`，按 HTTPS > HTTP > SOCKS 选静态代理。
/// 只读取顶层静态键，忽略 `__SCOPED__` 等子字典里的接口专属代理。
func parseSystemProxy(_ scutilOutput: String) -> SystemProxyInspection {
    let topKeys: Set<String> = [
        "HTTPEnable", "HTTPProxy", "HTTPPort",
        "HTTPSEnable", "HTTPSProxy", "HTTPSPort",
        "SOCKSEnable", "SOCKSProxy", "SOCKSPort",
        "ProxyAutoConfigEnable", "ProxyAutoConfigURLString",
    ]
    var values: [String: String] = [:]
    var depth = scutilOutput.contains("<dictionary>") ? 0 : 1
    for rawLine in scutilOutput.split(whereSeparator: \.isNewline) {
        let line = rawLine.trimmingCharacters(in: .whitespaces)
        if !line.isEmpty, depth == 1, let colon = line.firstIndex(of: ":") {
            let key = String(line[..<colon]).trimmingCharacters(in: .whitespaces)
            if topKeys.contains(key) {
                values[key] = String(line[line.index(after: colon)...])
                    .trimmingCharacters(in: .whitespaces)
            }
        }
        depth += line.filter { $0 == "{" }.count
        depth -= line.filter { $0 == "}" }.count
        if depth < 0 { depth = 0 }
    }
    let pacEnabled = values["ProxyAutoConfigEnable"] == "1"
    let pacURL = (values["ProxyAutoConfigURLString"]?.isEmpty == false) ? values["ProxyAutoConfigURLString"] : nil
    let candidates: [(SystemProxyInspection.Kind, String, String, String)] = [
        (.https, "HTTPSEnable", "HTTPSProxy", "HTTPSPort"),
        (.http, "HTTPEnable", "HTTPProxy", "HTTPPort"),
        (.socks, "SOCKSEnable", "SOCKSProxy", "SOCKSPort")
    ]
    for (kind, enableKey, hostKey, portKey) in candidates {
        guard values[enableKey] == "1",
              let rawHost = values[hostKey], let host = normalizedProxyHost(rawHost),
              let rawPort = values[portKey], let port = Int(rawPort), (1...65535).contains(port) else { continue }
        return SystemProxyInspection(kind: kind, host: host, port: port, pacEnabled: pacEnabled, pacURL: pacURL)
    }
    return SystemProxyInspection(kind: nil, host: nil, port: nil, pacEnabled: pacEnabled, pacURL: pacURL)
}

/// 只接受 http、https、socks5h；host 和端口必填，拒绝账号、路径、查询和片段。
func validateManualProxyURL(_ raw: String) -> Result<String, ProxyConfigError> {
    validateManualProxyURLValue(raw)
}

func validateManualProxyURLValue(_ raw: String) -> Result<String, ProxyConfigError> {
    let text = raw.trimmingCharacters(in: .whitespacesAndNewlines)
    guard !text.isEmpty else { return .failure(.invalid("地址为空")) }
    guard !text.contains(where: { $0.isWhitespace }) else { return .failure(.invalid("不能包含空白字符")) }
    guard let schemeRange = text.range(of: "://") else {
        return .failure(.invalid("缺少协议前缀（示例：http://127.0.0.1:7897）"))
    }
    let scheme = text[..<schemeRange.lowerBound].lowercased()
    guard ["http", "https", "socks5h"].contains(scheme) else {
        return .failure(.invalid("只支持 http、https 和 socks5h 协议"))
    }
    var rest = String(text[schemeRange.upperBound...])
    if rest.hasSuffix("/") { rest.removeLast() }
    guard !rest.contains("/"), !rest.contains("?"), !rest.contains("#") else {
        return .failure(.invalid("不能包含路径、查询参数或片段"))
    }
    guard !rest.contains("@") else { return .failure(.invalid("不能包含账号或密码")) }

    let host: String
    let portText: String
    if rest.hasPrefix("[") {
        guard let close = rest.firstIndex(of: "]") else { return .failure(.invalid("IPv6 地址缺少右方括号")) }
        let inner = String(rest[rest.index(after: rest.startIndex)..<close])
        guard isValidIPv6Address(inner) else { return .failure(.invalid("IPv6 地址无效")) }
        let tail = String(rest[rest.index(after: close)...])
        guard tail.hasPrefix(":") else { return .failure(.invalid("缺少端口")) }
        host = "[" + inner.lowercased() + "]"
        portText = String(tail.dropFirst())
    } else {
        guard let colon = rest.lastIndex(of: ":") else { return .failure(.invalid("缺少端口")) }
        let name = String(rest[..<colon])
        guard !name.contains(":") else { return .failure(.invalid("IPv6 地址需要方括号")) }
        guard !name.isEmpty else { return .failure(.invalid("缺少主机")) }
        guard isValidIPv4OrHostname(name) else { return .failure(.invalid("主机无效")) }
        host = name.lowercased()
        portText = String(rest[rest.index(after: colon)...])
    }
    guard portText.range(of: "^[0-9]{1,5}$", options: .regularExpression) != nil,
          let port = Int(portText), (1...65535).contains(port) else {
        return .failure(.invalid("端口需在 1–65535"))
    }
    return .success("\(scheme)://\(host):\(port)")
}

// MARK: - 来源选择

struct ProxyDetection: Equatable {
    var routes: [IPv4Route] = []
    var routesError: String? = nil
    var system: SystemProxyInspection = .empty
    var systemError: String? = nil
}

enum ProxySource: Equatable {
    case tun(interface: String)
    case system(SystemProxyInspection)
    case manual(url: String)
}

struct ProxySelection: Equatable {
    let source: ProxySource?
    let reason: String
    let failed: Bool

    static func found(_ source: ProxySource) -> ProxySelection {
        ProxySelection(source: source, reason: "", failed: false)
    }

    static func missing(_ reason: String, failed: Bool) -> ProxySelection {
        ProxySelection(source: nil, reason: reason, failed: failed)
    }
}

func manualProxyCandidate(_ raw: String?) -> (url: String?, problem: String?, invalid: Bool) {
    guard let raw, !raw.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else {
        return (nil, "未保存手动代理地址", false)
    }
    switch validateManualProxyURL(raw) {
    case .success(let url): return (url, nil, false)
    case .failure(let error): return (nil, error.errorDescription ?? "手动代理地址无效", true)
    }
}

func systemProxyProblem(_ detection: ProxyDetection) -> String {
    if let error = detection.systemError { return "读取系统代理失败：\(error)" }
    if detection.system.pacEnabled {
        return "系统静态代理未启用（PAC 已启用：\(detection.system.pacURL ?? "未提供地址")，未执行）"
    }
    return "系统静态代理未启用"
}

/// auto 依次回退 TUN、系统静态代理、已保存手动代理；显式模式只认指定来源。
func selectProxySource(mode: ProxyMode, manualURL: String?, detection: ProxyDetection) -> ProxySelection {
    let candidates = detection.routesError == nil ? detectTUNInterfaces(detection.routes) : []
    let manual = manualProxyCandidate(manualURL)
    switch mode {
    case .tun:
        if let interface = candidates.first { return .found(.tun(interface: interface)) }
        let reason = detection.routesError.map { "读取路由表失败：\($0)" } ?? "未检测到已启用的 TUN 接口"
        return .missing(reason, failed: detection.routesError != nil)
    case .system:
        if detection.system.isEnabled { return .found(.system(detection.system)) }
        return .missing(systemProxyProblem(detection), failed: detection.systemError != nil)
    case .manual:
        if let url = manual.url { return .found(.manual(url: url)) }
        return .missing(manual.problem ?? "未保存手动代理地址", failed: manual.invalid)
    case .auto:
        if let interface = candidates.first { return .found(.tun(interface: interface)) }
        if detection.system.isEnabled { return .found(.system(detection.system)) }
        if let url = manual.url { return .found(.manual(url: url)) }
        var reasons: [String] = []
        if let error = detection.routesError {
            reasons.append("读取路由表失败：\(error)")
        } else {
            reasons.append("未检测到 TUN 接口")
        }
        if detection.systemError != nil || !detection.system.isEnabled {
            reasons.append(systemProxyProblem(detection))
        }
        if let problem = manual.problem { reasons.append(problem) }
        let failed = detection.routesError != nil || detection.systemError != nil
        return .missing(reasons.joined(separator: "；"), failed: failed)
    }
}

struct ProxyEndpoint: Equatable {
    let url: String
    let host: String
    let port: Int

    var label: String { bracketedHost(host) + ":" + String(port) }

    init(url: String, host: String, port: Int) {
        self.url = url
        self.host = host
        self.port = port
    }

    init?(url: String) {
        guard let schemeEnd = url.range(of: "://") else { return nil }
        let rest = String(url[schemeEnd.upperBound...])
        var host: String
        var portText: String
        if rest.hasPrefix("["), let close = rest.firstIndex(of: "]") {
            host = String(rest[rest.index(after: rest.startIndex)..<close])
            let tail = rest[rest.index(after: close)...]
            guard tail.hasPrefix(":") else { return nil }
            portText = String(tail.dropFirst())
        } else if let colon = rest.lastIndex(of: ":") {
            host = String(rest[..<colon])
            portText = String(rest[rest.index(after: colon)...])
        } else {
            return nil
        }
        guard !host.isEmpty, let port = Int(portText), (1...65535).contains(port) else { return nil }
        self.init(url: url, host: host, port: port)
    }

    init?(inspection: SystemProxyInspection) {
        guard let url = inspection.proxyURL, let host = inspection.host, let port = inspection.port else {
            return nil
        }
        self.init(url: url, host: host, port: port)
    }
}

struct ProbeOutcome: Equatable {
    let kind: ProxyStatusKind
    let summaryText: String
    let reasonText: String?
    let latencyMs: Int?
    var matchedInterface: String? = nil
}

enum ProxyHealth {
    static let defaultProbeURL = "https://www.gstatic.com/generate_204"

    static func validateManualProxyURL(_ raw: String) -> Result<String, ProxyConfigError> {
        validateManualProxyURLValue(raw)
    }
}
