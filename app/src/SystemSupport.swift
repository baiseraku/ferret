import Cocoa
import Darwin

let ROOT = ProcessInfo.processInfo.environment["FERRET_ROOT"]
    ?? (NSHomeDirectory() + "/Documents/DSH/ferret")
let SSH_CONFIG = NSHomeDirectory() + "/.ssh/config"
let SUPPORT = NSHomeDirectory() + "/Library/Application Support/Ferret"
let CONFIG_FILE = SUPPORT + "/config.json"

enum SSHCheck {
    static let executable = "/usr/bin/ssh"
    static let timeout: TimeInterval = 12

    // 参数化调用，避免经过 shell；测试与 AppHealth 共用同一份参数。
    static func arguments(for host: String) -> [String] {
        ["-o", "BatchMode=yes", "-o", "ConnectTimeout=8",
         "-o", "ClearAllForwardings=yes", "-o", "ControlMaster=no", "-o", "ControlPath=none",
         "--", host, "true"]
    }
}

struct SSHConfigPreview: Equatable {
    var hostName: String
    var user: String
    var port: Int
    var identityFile: String

    var target: String {
        let account = user.isEmpty ? "" : user + "@"
        return "\(account)\(hostName):\(port)"
    }
}

// 解析 `ssh -G <alias>` 的稳定输出；不建立连接，也不读取或修改 ~/.ssh/config。
func parseSSHConfigPreview(_ output: String) -> SSHConfigPreview? {
    var hostName = ""
    var user = ""
    var port = 22
    var identity = ""
    for raw in output.split(separator: "\n") {
        let parts = raw.split(separator: " ", maxSplits: 1, omittingEmptySubsequences: true)
        guard parts.count == 2 else { continue }
        let value = String(parts[1]).trimmingCharacters(in: .whitespaces)
        switch parts[0].lowercased() {
        case "hostname" where hostName.isEmpty: hostName = value
        case "user" where user.isEmpty: user = value
        case "port" where port == 22: port = Int(value) ?? 22
        case "identityfile" where identity.isEmpty: identity = value
        default: break
        }
    }
    guard !hostName.isEmpty else { return nil }
    return SSHConfigPreview(hostName: hostName, user: user, port: port,
                            identityFile: identity.isEmpty ? "默认密钥" : identity)
}
