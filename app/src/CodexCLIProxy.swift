import Foundation

struct CodexCLIProxy {
    static let currentUser = CodexCLIProxy(
        block: ShellProxyBlock(
            startupFile: FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent(".zshrc"),
            beginMarker: "# >>> Ferret Codex CLI proxy >>>",
            endMarker: "# <<< Ferret Codex CLI proxy <<<",
            functions: ["codex"],
            environment: LOCAL_PROXY_ENV
        )
    )

    let block: ShellProxyBlock

    var isEnabled: Bool { block.isEnabled }

    func setEnabled(_ enabled: Bool) throws {
        try block.setEnabled(enabled)
    }
}
