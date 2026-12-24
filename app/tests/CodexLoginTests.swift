import Cocoa

private struct LoginCheckError: Error, CustomStringConvertible {
    let description: String
}

private func loginCheck(_ passed: Bool, _ message: String) throws {
    if !passed { throw LoginCheckError(description: message) }
}

private func loginWait(_ message: String, until condition: () -> Bool) throws {
    let deadline = Date().addingTimeInterval(4)
    while !condition() && Date() < deadline {
        RunLoop.main.run(until: Date().addingTimeInterval(0.01))
    }
    try loginCheck(condition(), message)
}

private final class LoginMockProcess: QuotaProcessHandle {
    var onStdout: ((Data) -> Void)?
    var onStderr: ((Data) -> Void)?
    var onExit: ((Int32) -> Void)?
    private(set) var started = false
    private let lock = NSLock()
    private var terminated = false

    var didTerminate: Bool {
        lock.lock()
        defer { lock.unlock() }
        return terminated
    }

    func start() throws { started = true }

    func terminate() {
        lock.lock()
        terminated = true
        lock.unlock()
        onExit?(15)
    }

    func emit(_ line: String) { onStdout?(Data(line.utf8)) }
}

private final class LoginFixture {
    static let link = "https://auth.openai.com/oauth/authorize?state=test%2B1&prompt=login"
    static let urlLine = #"{"event":"auth_url","loginId":"测试","authUrl":"\#(link)"}"# + "\n"
    static let success = #"{"event":"completed","ok":true,"account":{"label":"备号 1"}}"#
    static let failure = #"{"event":"completed","ok":false,"errorCode":"timeout","error":"PRIVATE"}"#

    var processes: [LoginMockProcess] = []
    var command: [String] = []
    var completed = 0
    var cancelled = 0
    var copiedLink: String?
    var writeAllowed = true

    lazy var login: CodexLoginController = {
        let controller = CodexLoginController(factory: { [unowned self] executable, args in
            let process = LoginMockProcess()
            processes.append(process)
            command = [executable.path] + args
            return process
        }, writeLink: { [unowned self] link in
            guard writeAllowed else { return false }
            copiedLink = link
            return true
        })
        controller.onCompleted = { [weak self] in self?.completed += 1 }
        controller.onCancelled = { [weak self] in self?.cancelled += 1 }
        controller.content.layoutSubtreeIfNeeded()
        return controller
    }()

    func begin() throws -> LoginMockProcess {
        login.nameField.stringValue = " 备号 1 "
        login.requestButton.performClick(nil)
        guard let last = processes.last, last.started else {
            throw LoginCheckError(description: "没有启动模拟登录进程")
        }
        return last
    }
}

private func checkLoginLink() throws {
    let fixture = LoginFixture()
    let login = fixture.login
    login.requestLink()
    try loginCheck(fixture.processes.isEmpty, "空账号名称不能发起登录")
    let process = try fixture.begin()
    let command = fixture.command
    try loginCheck(command.count == 7 && command[0] == "/usr/bin/python3" && command[1] == "-B"
        && command[2].hasSuffix("/codex_switch/cli.py")
        && command.suffix(4) == ["accounts", "login", "--label", "备号 1"], "登录参数有误")
    login.requestLink()
    try loginCheck(fixture.processes.count == 1 && !login.copyButton.isEnabled, "防止重复登录和提前复制")

    // 逐字节分包，覆盖汉字中间截断。
    for byte in LoginFixture.urlLine.utf8 { process.onStdout?(Data([byte])) }
    try loginWait("没有展示链接") { login.copyButton.isEnabled }
    login.content.layoutSubtreeIfNeeded()
    try loginCheck(login.linkField.stringValue == LoginFixture.link && login.linkField.isSelectable
        && !login.linkField.isEditable && !login.copyButton.isHiddenOrHasHiddenAncestor,
        "授权链接应为可选中的只读文本")
    try loginCheck(fixture.copiedLink == nil, "收到链接不应自动复制")
    fixture.writeAllowed = false
    login.copyButton.performClick(nil)
    try loginCheck(login.status.stringValue.contains("复制失败") && fixture.copiedLink == nil,
                   "剪贴板拒绝写入时不显示已复制")
    fixture.writeAllowed = true
    login.copyButton.performClick(nil)
    try loginCheck(fixture.copiedLink == LoginFixture.link,
                   "复制按钮未写入完整授权链接，状态 " + login.status.stringValue)
    try loginCheck(login.copyButton.title == "已复制", "复制按钮反馈未更新")
    try loginWait("复制反馈没有复位") { login.copyButton.title == "复制链接" }
    process.emit(LoginFixture.success + "\n")
    process.onExit?(0)
    try loginWait("成功回调应执行一次") { fixture.completed == 1 }
    try loginCheck(fixture.cancelled == 0 && login.linkField.stringValue.isEmpty, "完成后应清除链接")
}

private func checkLoginCancellation() throws {
    let fixture = LoginFixture()
    let process = try fixture.begin()
    process.emit(LoginFixture.urlLine)
    try loginWait("取消前应显示授权链接") { fixture.login.copyButton.isEnabled }
    fixture.login.cancel()
    process.emit(LoginFixture.success + "\n")
    try loginWait("取消应终止进程并通知父面板") { process.didTerminate && fixture.cancelled == 1 }
    try loginCheck(fixture.completed == 0 && fixture.login.linkField.stringValue.isEmpty,
                   "取消后不可接受迟到的成功事件")
}

private func checkLoginRetry() throws {
    let fixture = LoginFixture()
    let first = try fixture.begin()
    first.onStderr?(Data("PRIVATE".utf8))
    first.emit(LoginFixture.urlLine + LoginFixture.failure + "\r\n")
    try loginWait("失败应允许重新获取链接") { fixture.login.requestButton.isEnabled }
    try loginCheck(fixture.login.status.stringValue.contains("超时")
        && !fixture.login.status.stringValue.contains("PRIVATE") && !fixture.login.copyButton.isEnabled,
        "失败消息应脱敏并禁用旧链接")
    let second = try fixture.begin()
    first.onExit?(1)
    second.emit(LoginFixture.urlLine + LoginFixture.success)
    second.onExit?(0)
    try loginWait("退出前应解析无尾换行的最终事件") { fixture.completed == 1 }
    try loginCheck(fixture.processes.count == 2, "重试应创建新进程")
}

private func checkLoginFailures() throws {
    for output in ["PRIVATE\n", #"{"event":"auth_url","authUrl":"file:///PRIVATE"}"# + "\n"] {
        let fixture = LoginFixture()
        let process = try fixture.begin()
        process.emit(output)
        try loginWait("协议异常后应结束登录进程") {
            process.didTerminate && fixture.login.requestButton.isEnabled
        }
        try loginCheck(!fixture.login.status.stringValue.contains("PRIVATE")
            && fixture.login.linkField.stringValue.isEmpty, "异常返回不得展示原文")
    }
    let fixture = LoginFixture()
    let process = try fixture.begin()
    process.onExit?(1)
    try loginWait("进程异常退出应提示重试") { fixture.login.status.stringValue.contains("提前结束") }
    let unavailable = CodexLoginController(factory: { _, _ in
        throw LoginCheckError(description: "PRIVATE")
    })
    _ = unavailable.content
    unavailable.nameField.stringValue = "备号"
    unavailable.requestLink()
    try loginCheck(unavailable.requestButton.isEnabled && !unavailable.status.stringValue.contains("PRIVATE"),
                   "启动失败时应可重试且不得展示原始错误")
}

private func checkLoginPasteboard() throws {
    // 无 pasteboard 服务的沙箱仍由注入的写入器覆盖按钮行为。
    let board = NSPasteboard.withUniqueName()
    defer { board.releaseGlobally() }
    board.clearContents()
    guard board.setString("probe", forType: .string) else {
        print("SKIP CodexLoginTests named pasteboard unavailable")
        return
    }
    try loginCheck(CodexLoginController.copy(LoginFixture.link, to: board)
        && board.string(forType: .string) == LoginFixture.link, "独立剪贴板应保留完整链接")
}

func runCodexLoginTests() throws {
    _ = NSApplication.shared
    try checkLoginLink()
    try checkLoginPasteboard()
    try checkLoginCancellation()
    try checkLoginRetry()
    try checkLoginFailures()
}

#if FERRET_LOGIN_STANDALONE
@main
private struct CodexLoginTestMain {
    static func main() throws {
        try runCodexLoginTests()
        print("PASS CodexLoginTests")
    }
}
#endif
