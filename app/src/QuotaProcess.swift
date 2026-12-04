import Foundation
import Darwin


protocol QuotaProcessHandle: AnyObject {
    var onStdout: ((Data) -> Void)? { get set }
    var onStderr: ((Data) -> Void)? { get set }
    var onExit: ((Int32) -> Void)? { get set }
    func start() throws
    func terminate()
}

final class ProcessQuotaHandle: QuotaProcessHandle {
    var onStdout: ((Data) -> Void)?
    var onStderr: ((Data) -> Void)?
    var onExit: ((Int32) -> Void)?

    private let process = Process()
    private let out = Pipe()
    private let err = Pipe()
    private let lock = NSLock()
    private var stdoutDone = false
    private var stderrDone = false
    private var exitStatus: Int32?
    private var reported = false

    init(executable: URL, arguments: [String]) {
        process.executableURL = executable
        process.arguments = arguments
        process.standardInput = FileHandle.nullDevice
        process.standardOutput = out
        process.standardError = err
    }

    func start() throws {
        process.terminationHandler = { [weak self] process in
            guard let self else { return }
            self.lock.lock()
            self.exitStatus = process.terminationStatus
            self.lock.unlock()
            self.finishIfDrained()
        }
        out.fileHandleForReading.readabilityHandler = { [weak self] handle in
            let data = handle.availableData
            if data.isEmpty {
                handle.readabilityHandler = nil
                self?.lock.lock(); self?.stdoutDone = true; self?.lock.unlock()
                self?.finishIfDrained()
            } else {
                self?.onStdout?(data)
            }
        }
        err.fileHandleForReading.readabilityHandler = { [weak self] handle in
            let data = handle.availableData
            if data.isEmpty {
                handle.readabilityHandler = nil
                self?.lock.lock(); self?.stderrDone = true; self?.lock.unlock()
                self?.finishIfDrained()
            } else {
                self?.onStderr?(data)
            }
        }
        do {
            try process.run()
        } catch {
            out.fileHandleForReading.readabilityHandler = nil
            err.fileHandleForReading.readabilityHandler = nil
            lock.lock(); exitStatus = -1; stdoutDone = true; stderrDone = true; lock.unlock()
            finishIfDrained()
            throw error
        }
        try? out.fileHandleForWriting.close()
        try? err.fileHandleForWriting.close()
    }

    func terminate() {
        guard process.isRunning else { return }
        let pid = process.processIdentifier
        process.terminate()
        let now = ProcessInfo.processInfo.systemUptime
        let softDeadline = now + 3.0
        while process.isRunning && ProcessInfo.processInfo.systemUptime < softDeadline { usleep(20_000) }
        guard process.isRunning else { return }
        kill(pid, SIGKILL)
        let hardDeadline = ProcessInfo.processInfo.systemUptime + 1.0
        while process.isRunning && ProcessInfo.processInfo.systemUptime < hardDeadline { usleep(20_000) }
    }

    private func finishIfDrained() {
        lock.lock()
        guard !reported, let status = exitStatus, stdoutDone, stderrDone else {
            lock.unlock(); return
        }
        reported = true
        lock.unlock()
        onExit?(status)
    }
}

