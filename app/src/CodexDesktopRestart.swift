import Cocoa

protocol DesktopRestarting: AnyObject {
    var needsLaunch: Bool { get }
    func prepare(_ done: @escaping (String?) -> Void)
    func reopen(done: @escaping (String) -> Void)
}

/// Only restart the original application. Desktop owns all thread selection and recovery.
final class CodexDesktopRestart: DesktopRestarting {
    private var bundle: URL?
    private let bundleID = "com.openai.codex"
    var needsLaunch: Bool { bundle != nil }

    private var running: [NSRunningApplication] {
        NSRunningApplication.runningApplications(withBundleIdentifier: bundleID).filter { !$0.isTerminated }
    }

    func prepare(_ done: @escaping (String?) -> Void) {
        let apps = running
        guard let app = apps.first else { return done(nil) }
        guard apps.count == 1, let url = app.bundleURL else {
            return done("无法唯一识别 Codex 桌面端，未切号。")
        }
        guard app.terminate() else { return done("Codex 未接受正常退出请求，未切号。") }
        waitForExit(app, until: ProcessInfo.processInfo.systemUptime + 25) { exited in
            guard exited, self.running.isEmpty else {
                return done("Codex 未退出或已重新启动，未切号。")
            }
            self.bundle = url
            done(nil)
        }
    }

    private func waitForExit(_ app: NSRunningApplication, until deadline: TimeInterval,
                             done: @escaping (Bool) -> Void) {
        if app.isTerminated { return done(true) }
        if ProcessInfo.processInfo.systemUptime >= deadline { return done(false) }
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.25) {
            self.waitForExit(app, until: deadline, done: done)
        }
    }

    func reopen(done: @escaping (String) -> Void) {
        guard let url = bundle else { return done("") }
        bundle = nil
        guard running.isEmpty else { return done("Codex 已自行启动，请核对登录账号。") }
        let config = NSWorkspace.OpenConfiguration()
        config.activates = true
        config.createsNewApplicationInstance = false
        NSWorkspace.shared.openApplication(at: url, configuration: config) { app, error in
            DispatchQueue.main.async {
                guard error == nil, let app, app.bundleIdentifier == self.bundleID, !app.isTerminated else {
                    return done("桌面端打开失败，请手动启动 Codex。")
                }
                done("Codex 桌面端已重启。")
            }
        }
    }
}
