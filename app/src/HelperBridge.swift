import Cocoa

enum HelperBridge {
    struct Failure: Decodable, Error {
        let errorCode: String
        let detail: String?
        var message: String {
            if let detail { return detail }
            return errorCode == "invalid_request" ? "协作状态已变化，请核对收件人和投递记录" : "协作服务不可用，请检查 Herdr"
        }
    }

    static func run(_ request: Data, timeout: TimeInterval = 25) throws -> Data {
        guard let script = Bundle.main.resourceURL?.appendingPathComponent("codex_mcp/dashboard.py") else {
            throw CocoaError(.fileNoSuchFile)
        }
        let output = try WorkspaceProcess.run("/usr/bin/python3", ["-B", script.path], timeout: timeout, input: request)
        guard output.status == 0 else {
            if let failure = try? JSONDecoder().decode(Failure.self, from: output.stdout) { throw failure }
            throw CocoaError(.fileReadUnknown)
        }
        return output.stdout
    }
}

extension AppDelegate {
    @objc func openHelpers() {
        guard !workspaceBusy, window.attachedSheet == nil, let page = helperPage else { return }
        if !page.isHidden { return showWorkspacePage() }
        showWorkspacePage()
        workspacePage?.isHidden = true
        helperButton?.fill = Theme.accentSoft
        page.show()
    }

    func scheduleHelperCleanup() {
        let timer = Timer.scheduledTimer(withTimeInterval: 6 * 3600, repeats: true) { [weak self] _ in
            guard let self, self.configLoadError == nil else { return }
            let paths = (self.config.workspaces ?? []).map(\.localPath)
            DispatchQueue.global(qos: .background).async {
                do {
                    let request = try JSONEncoder().encode(["clean": paths])
                    _ = try HelperBridge.run(request)
                } catch { NSLog("Ferret MCP 临时文件清理未完成") }
            }
        }
        timer.tolerance = 300
        timer.fireDate = Date().addingTimeInterval(30)
        cleanupTimer = timer
        let keep = Timer.scheduledTimer(withTimeInterval: 30, repeats: true) { [weak self] _ in
            guard let self, !self.maintainingHerdr,
                  FileManager.default.fileExists(atPath: SUPPORT + "/herdr-auto-keep") else { return }
            self.maintainingHerdr = true
            DispatchQueue.global(qos: .utility).async {
                _ = try? HelperBridge.run(Data(#"{"maintain":true}"#.utf8))
                DispatchQueue.main.async { self.maintainingHerdr = false }
            }
        }
        keep.fire()
        let introductions = Timer.scheduledTimer(withTimeInterval: 12, repeats: true) { _ in PeerDelivery.drain() }
        introductions.tolerance = 3
        introductions.fire()
    }
}
