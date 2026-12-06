import Foundation

// MARK: - 客户端

final class QuotaClient {
    typealias ProcessFactory = (URL, [String]) throws -> QuotaProcessHandle
    typealias Clock = () -> Date

    var onLoading: (() -> Void)?
    var onCache: ((QuotaSnapshot?) -> Void)?
    var onSnapshot: ((QuotaSnapshot) -> Void)?
    var onFailure: ((String) -> Void)?
    var onFinished: (() -> Void)?

    let cacheURL: URL
    private let cliURL: URL?
    private let pythonURL: URL
    private let processFactory: ProcessFactory
    private let timeout: TimeInterval
    private let now: Clock
    private let callbackQueue: DispatchQueue
    private let stateQueue = DispatchQueue(label: "local.ferret.quota.client")
    private var request: Request?
    private var version = 0
    private var pendingForce = false
    private var lastSnapshot: QuotaSnapshot?
    private var cancelled = false
    private(set) var lastRequestAt: Date?

    init(cacheURL: URL = QuotaClient.defaultCacheURL,
         cliURL: URL? = nil,
         pythonURL: URL = URL(fileURLWithPath: "/usr/bin/python3"),
         timeout: TimeInterval = 30,
         now: @escaping Clock = Date.init,
         callbackQueue: DispatchQueue = .main,
         processFactory: @escaping ProcessFactory = { executable, arguments in
             ProcessQuotaHandle(executable: executable, arguments: arguments)
         }) {
        self.cacheURL = cacheURL
        self.cliURL = cliURL
        self.pythonURL = pythonURL
        self.timeout = timeout
        self.now = now
        self.callbackQueue = callbackQueue
        self.processFactory = processFactory
    }

    static var defaultCacheURL: URL {
        let support = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first
            ?? URL(fileURLWithPath: NSHomeDirectory() + "/Library/Application Support")
        return support.appendingPathComponent("Ferret/quota-cache.json")
    }

    var currentSnapshot: QuotaSnapshot? { stateQueue.sync { lastSnapshot } }

    func loadCache() {
        stateQueue.async { [weak self] in
            guard let self, !self.cancelled else { return }
            if let snapshot = self.lastSnapshot {
                self.emitCache(snapshot); return
            }
            let decoder = JSONDecoder()
            decoder.userInfo[.quotaFromCache] = true
            guard let data = try? Data(contentsOf: self.cacheURL),
                  let snapshot = try? decoder.decode(QuotaSnapshot.self, from: data),
                  snapshot.isSupported else {
                self.emitCache(nil); return
            }
            self.lastSnapshot = snapshot
            self.emitCache(snapshot)
        }
    }

    func refresh(force: Bool = false) {
        stateQueue.async { [weak self] in
            guard let self, !self.cancelled else { return }
            if let request = self.request {
                if force && !request.force {
                    self.pendingForce = true
                    self.version += 1
                }
                return
            }
            self.start(force: force)
        }
    }

    func cancel() {
        stateQueue.sync {
            cancelled = true
            version += 1
            pendingForce = false
            let running = request
            request = nil
            running?.handle?.terminate()
            running?.handle = nil
        }
    }

    private final class Request {
        let version: Int
        let force: Bool
        var buffer = Data()
        var stderr = Data()
        var handle: QuotaProcessHandle?
        var sawSnapshot = false
        var decodeFailed = false
        var timedOut = false
        init(version: Int, force: Bool) { self.version = version; self.force = force }
    }

    private func start(force: Bool) {
        version += 1
        let request = Request(version: version, force: force)
        lastRequestAt = now()
        guard let cli = resolveCLI() else {
            emitFailure("未找到额度采集脚本")
            settlePendingIfNeeded()
            emitFinished()
            return
        }
        var args = ["-B", cli.path, "read"]
        if force { args.append("--force") }
        args.append("--stream")
        let handle: QuotaProcessHandle
        do {
            handle = try processFactory(pythonURL, args)
        } catch {
            emitFailure("额度读取失败")
            settlePendingIfNeeded()
            emitFinished()
            return
        }
        request.handle = handle
        self.request = request
        handle.onStdout = { [weak self] data in
            self?.stateQueue.async { self?.consume(data, request: request) }
        }
        handle.onStderr = { [weak self] data in
            self?.stateQueue.async {
                guard request === self?.request else { return }
                request.stderr.append(data)
            }
        }
        handle.onExit = { [weak self] status in
            self?.stateQueue.async { self?.finish(status, request: request) }
        }
        emitLoading()
        do {
            try handle.start()
        } catch {
            if request === self.request { self.request = nil }
            request.handle = nil
            emitFailure("额度读取失败")
            settlePendingIfNeeded()
            emitFinished()
            return
        }
        DispatchQueue.global().asyncAfter(deadline: .now() + timeout) { [weak self] in
            self?.stateQueue.async {
                guard let self, self.request === request, !request.timedOut else { return }
                request.timedOut = true
                request.handle?.terminate()
            }
        }
    }

    private func consume(_ data: Data, request: Request) {
        guard request === self.request, !cancelled else { return }
        request.buffer.append(data)
        while let newline = request.buffer.firstIndex(of: 0x0A) {
            let line = request.buffer[..<newline]
            request.buffer.removeSubrange(...newline)
            decodeLine(Data(line), request: request)
        }
    }

    private func decodeLine(_ data: Data, request: Request) {
        let line = data.drop { $0 == 0x20 || $0 == 0x09 || $0 == 0x0D || $0 == 0x0A }
        guard !line.isEmpty, request.version == version else { return }
        do {
            let snapshot = try JSONDecoder().decode(QuotaSnapshot.self, from: Data(line))
            guard snapshot.isSupported else { request.decodeFailed = true; return }
            lastSnapshot = snapshot
            request.sawSnapshot = true
            emitSnapshot(snapshot)
        } catch {
            request.decodeFailed = true
        }
    }

    private func finish(_ status: Int32, request: Request) {
        guard request === self.request else { return }
        self.request = nil
        request.handle = nil
        if !request.buffer.isEmpty, request.version == version {
            decodeLine(request.buffer, request: request)
        }
        if cancelled { return }
        if pendingForce {
            pendingForce = false
            start(force: true)
            return
        }
        guard request.version == version else {
            emitFinished()
            return
        }
        if request.timedOut {
            emitFailure("读取额度超时")
        } else if status != 0 {
            emitFailure("额度读取失败")
        } else if !request.sawSnapshot {
            emitFailure(request.decodeFailed ? "额度数据无法解析" : "额度读取没有返回数据")
        }
        emitFinished()
    }

    private func settlePendingIfNeeded() {
        guard pendingForce else { return }
        pendingForce = false
        start(force: true)
    }

    private func resolveCLI() -> URL? {
        if let cliURL { return cliURL }
        let fm = FileManager.default
        if let resources = Bundle.main.resourceURL {
            let installed = resources.appendingPathComponent("quota/cli.py")
            if fm.fileExists(atPath: installed.path) { return installed }
        }
        let development = URL(fileURLWithPath: ROOT).appendingPathComponent("scripts/quota/cli.py")
        return fm.fileExists(atPath: development.path) ? development : nil
    }

    private func emitLoading() {
        callbackQueue.async { [weak self] in self?.onLoading?() }
    }

    private func emitCache(_ snapshot: QuotaSnapshot?) {
        callbackQueue.async { [weak self] in self?.onCache?(snapshot) }
    }

    private func emitSnapshot(_ snapshot: QuotaSnapshot) {
        callbackQueue.async { [weak self] in self?.onSnapshot?(snapshot) }
    }

    private func emitFailure(_ message: String) {
        callbackQueue.async { [weak self] in self?.onFailure?(message) }
    }

    private func emitFinished() {
        callbackQueue.async { [weak self] in self?.onFinished?() }
    }
}
