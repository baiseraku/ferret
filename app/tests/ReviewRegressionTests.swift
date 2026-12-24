import Foundation
import Darwin

func runReviewRegressionTests() throws {
    precondition(CodexSwitchClient.value("--label", "-x") == ["--label=-x"])
    var delay: TimeInterval = 5
    var elapsed: TimeInterval = 0
    var polls = 0
    while elapsed + delay <= 300 {
        elapsed += delay
        polls += 1
        delay = HelperDashboard.nextDelay(previous: delay, unchanged: true, active: false)
    }
    precondition(polls == 11)
    precondition(HelperDashboard.nextDelay(previous: delay, unchanged: true, active: true) == 5)
    precondition(HelperDashboard.nextDelay(previous: delay, unchanged: false, active: false) == 5)

    let path = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    defer { try? FileManager.default.removeItem(at: path) }
    let script = """
    import subprocess, sys, time
    child = subprocess.Popen(['/bin/sleep', '8'])
    with open(sys.argv[1], 'w') as f:
        f.write(str(child.pid))
    time.sleep(8)
    """
    do {
        _ = try WorkspaceProcess.run("/usr/bin/python3", ["-IB", "-c", script, path.path], timeout: 1)
        preconditionFailure("Expected timeout")
    } catch is WorkspaceFailure {}
    let text = try String(contentsOf: path, encoding: .utf8)
    guard let pid = Int32(text), pid > 1 else { preconditionFailure("Missing child pid") }
    for _ in 0..<50 {
        if kill(pid, 0) == -1 && errno == ESRCH { return }
        Thread.sleep(forTimeInterval: 0.02)
    }
    preconditionFailure("Descendant survived timeout")
}
