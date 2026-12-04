import Foundation

/// Antigravity 的进程级代理参数：只影响该进程及其子进程，不改系统代理。
///
/// Electron/Chromium 读 `--proxy-server`；Go 写的 `language_server`
/// （登录、模型、流式对话）只读 HTTP(S)_PROXY，且忽略 ALL_PROXY。
struct AntigravityProxy {
    static let appPath = "/Applications/Antigravity.app"
    static let bundleID = "com.google.antigravity"
    static let processName = "Antigravity"
    static let fallbackPort = 7897
    static let executablePath = appPath + "/Contents/MacOS/Antigravity"
    static let workingDirectory = appPath + "/Contents/MacOS"

    static func httpURL(port: Int) -> String { "http://127.0.0.1:\(port)" }
    static func socksURL(port: Int) -> String { "socks5://127.0.0.1:\(port)" }

    /// Clash 的 mixed 端口同时接受 HTTP 与 SOCKS5，所以 HTTP 层与 ALL_PROXY 分开写。
    static func environment(port: Int) -> [(name: String, value: String)] {
        let http = httpURL(port: port)
        let socks = socksURL(port: port)
        let bypass = "localhost,127.0.0.1,::1"
        return [
            ("HTTP_PROXY", http), ("HTTPS_PROXY", http),
            ("http_proxy", http), ("https_proxy", http),
            ("ALL_PROXY", socks), ("all_proxy", socks),
            ("NO_PROXY", bypass), ("no_proxy", bypass),
            ("NODE_USE_ENV_PROXY", "1"),
        ]
    }

    /// 生成 open 的参数列表，仅供测试与诊断使用；实际启动走 Process。
    static func arguments(port: Int) -> [String] {
        ["--proxy-server=\(httpURL(port: port))",
         "--proxy-bypass-list=localhost;127.0.0.1;[::1]"]
    }

    /// 继承 Ferret 的环境，覆盖代理变量，并移除会让 Electron 退化成 Node 的开关。
    static func childEnvironment(base: [String: String], port: Int) -> [String: String] {
        var result = base
        result.removeValue(forKey: "ELECTRON_RUN_AS_NODE")
        for item in AntigravityProxy.environment(port: port) {
            result[item.name] = item.value
        }
        return result
    }

    /// 用进程命令行判断是否为代理模式启动。
    static func isProxied(command: String) -> Bool {
        command.contains("--proxy-server=")
    }
}
