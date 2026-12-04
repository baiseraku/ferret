import Foundation

@main
struct AntigravityTests {
    private static var checks = 0

    private static func expect(_ condition: @autoclosure () -> Bool, _ message: String) {
        checks += 1
        guard condition() else { fatalError("FAIL: " + message) }
    }

    static func main() throws {
        checkEnvironment()
        checkCommand()
        try checkShellProxyBlock()
        print("PASS: \(checks) antigravity checks")
    }

    private static func checkEnvironment() {
        let environment = Dictionary(uniqueKeysWithValues: AntigravityProxy.environment(port: 7897))
        expect(environment["HTTP_PROXY"] == "http://127.0.0.1:7897", "HTTP proxy points at the Clash port")
        expect(environment["HTTPS_PROXY"] == "http://127.0.0.1:7897", "HTTPS uses the same HTTP proxy")
        expect(environment["https_proxy"] == "http://127.0.0.1:7897", "lowercase HTTPS proxy is written")
        expect(environment["ALL_PROXY"] == "socks5://127.0.0.1:7897", "ALL_PROXY uses socks5 on the mixed port")
        expect(environment["NO_PROXY"] == "localhost,127.0.0.1,::1", "localhost bypass protects the OAuth callback")
        expect(environment["NODE_USE_ENV_PROXY"] == "1", "Node children honour the environment proxy")
        expect(AntigravityProxy.environment(port: 7897).count == 9, "every proxy variable is present")
    }

    private static func checkCommand() {
        let arguments = AntigravityProxy.arguments(port: 7897)
        expect(arguments == ["--proxy-server=http://127.0.0.1:7897",
                             "--proxy-bypass-list=localhost;127.0.0.1;[::1]"],
               "chromium proxy arguments")
        expect(AntigravityProxy.isProxied(command: "/Applications/Antigravity.app/Contents/MacOS/Antigravity --proxy-server=http://127.0.0.1:7897"),
               "detect a proxied process")
        expect(!AntigravityProxy.isProxied(command: "/Applications/Antigravity.app/Contents/MacOS/Antigravity"),
               "plain launch is not proxied")
        expect(AntigravityProxy.executablePath == "/Applications/Antigravity.app/Contents/MacOS/Antigravity",
               "spawn the app executable directly")
        expect(AntigravityProxy.workingDirectory == "/Applications/Antigravity.app/Contents/MacOS",
               "spawn inside the app bundle")
        let child = AntigravityProxy.childEnvironment(
            base: ["ELECTRON_RUN_AS_NODE": "1", "PATH": "/usr/bin", "KEEP": "yes"], port: 7000)
        expect(child["ELECTRON_RUN_AS_NODE"] == nil, "strip Electron node mode")
        expect(child["PATH"] == "/usr/bin" && child["KEEP"] == "yes", "keep the inherited environment")
        expect(child["HTTP_PROXY"] == "http://127.0.0.1:7000", "child receives the HTTP proxy")
        expect(child["ALL_PROXY"] == "socks5://127.0.0.1:7000", "child receives the SOCKS proxy")
    }

    private static func checkShellProxyBlock() throws {
        let url = URL(fileURLWithPath: NSTemporaryDirectory())
            .appendingPathComponent("ferret-zsh-\(UUID().uuidString)")
        defer { try? FileManager.default.removeItem(at: url) }
        let original = "export PATH=/usr/bin\n"
        try original.write(to: url, atomically: true, encoding: .utf8)

        let block = ShellProxyBlock(
            startupFile: url,
            beginMarker: "# >>> Ferret test proxy >>>",
            endMarker: "# <<< Ferret test proxy <<<",
            functions: ["codex"],
            environment: [("HTTP_PROXY", "http://127.0.0.1:7897")]
        )
        expect(!block.isEnabled, "disabled before the block is written")
        try block.setEnabled(true)
        expect(block.isEnabled, "enabled after the block is written")
        let enabled = try String(contentsOf: url, encoding: .utf8)
        expect(enabled.contains("function codex {"), "codex wrapper is written")
        expect(enabled.contains("command codex \"$@\""), "codex calls the real binary")
        expect(enabled.contains("HTTP_PROXY='http://127.0.0.1:7897' command codex"), "codex receives the proxy")
        try block.setEnabled(true)
        let twice = try String(contentsOf: url, encoding: .utf8)
        expect(twice == enabled, "enabling twice does not duplicate the block")

        try block.setEnabled(false)
        let restored = try String(contentsOf: url, encoding: .utf8)
        expect(restored == original, "disabling restores the file byte for byte")
        expect(!block.isEnabled, "disabled after removal")
    }
}
