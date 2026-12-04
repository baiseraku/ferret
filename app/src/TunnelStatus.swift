import Foundation

struct TunnelHealth {
    var ok: Bool?
    var text: String
    var checkedAt = Date()
}

enum TunnelStatus {
    static let checkingSSH = "端口映射已关闭 · 检查 SSH 中…"

    static func disabledPortForwardingStatus(sshReachable: Bool, probeHost: String) -> (ok: Bool, text: String, detail: String) {
        if sshReachable {
            return (true, "端口映射已关闭 · SSH 正常", "常驻反向隧道已停用；远程工作区 SSH 连接正常")
        }
        return (false, "端口映射已关闭 · SSH 不可达", "常驻反向隧道已停用；无法通过 \(probeHost) 连接服务器")
    }

    static func menuStatus(hasServer: Bool, portForwardingEnabled: Bool, health: TunnelHealth?,
                           trafficState: TunnelConnectionState?, now: Date = Date()) -> (ok: Bool?, text: String) {
        guard hasServer else { return (nil, "未配置服务器") }
        let recentHealth = health.flatMap { now.timeIntervalSince($0.checkedAt) < 65 ? $0 : nil }
        if !portForwardingEnabled {
            return (recentHealth?.ok, recentHealth?.text ?? checkingSSH)
        }
        switch trafficState {
        case .stopped: return (false, "未连接 · 隧道未启动")
        case .connecting: return (nil, "连接中 · 等待 SSH 隧道")
        default: break
        }
        if let health = recentHealth { return (health.ok, health.text) }
        switch trafficState {
        case .running: return (nil, "SSH 运行中 · 等待网关检查")
        case .unavailable: return (nil, "连接状态暂不可用")
        default: return (nil, "检查连接中…")
        }
    }
}
