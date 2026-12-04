import Foundation

enum QuotaCardID: String, Codable, CaseIterable {
    case deepseek, codex, agy, minimax

    static let allIDs: [QuotaCardID] = [.deepseek, .codex, .agy, .minimax]
}

enum QuotaStatus: String, Decodable {
    case fresh, stale, error, unavailable, unknown

    init(from decoder: Decoder) throws {
        let raw = try decoder.singleValueContainer().decode(String.self)
        self = QuotaStatus(rawValue: raw) ?? .unknown
    }
}

enum QuotaSource: String, Decodable {
    case deepseekOfficial, codexUsage, codexSession, agyUsage, minimaxTokenPlan
}

enum DeepSeekCredentialSource: String, Decodable {
    case dsh, environment, localConfig, magpie
}

struct DeepSeekBalance: Decodable {
    let currency: String
    let total: String
    let toppedUp: String
    let granted: String

    enum CodingKeys: String, CodingKey { case currency, total, toppedUp, granted }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        let fromCache = decoder.userInfo[.quotaFromCache] as? Bool == true
        let rawCurrency = try c.decode(String.self, forKey: .currency)
        let rawTotal = try c.decode(String.self, forKey: .total)
        let rawTopped = try c.decode(String.self, forKey: .toppedUp)
        let rawGranted = try c.decode(String.self, forKey: .granted)
        if fromCache {
            guard let safeCurrency = QuotaCacheSanitizer.currency(rawCurrency),
                  let safeTotal = QuotaCacheSanitizer.amount(rawTotal),
                  let safeTopped = QuotaCacheSanitizer.amount(rawTopped),
                  let safeGranted = QuotaCacheSanitizer.amount(rawGranted) else {
                throw DecodingError.dataCorruptedError(forKey: .total, in: c,
                                                       debugDescription: "额度金额无效")
            }
            currency = safeCurrency; total = safeTotal; toppedUp = safeTopped; granted = safeGranted
        } else {
            currency = rawCurrency; total = rawTotal; toppedUp = rawTopped; granted = rawGranted
        }
    }
}

struct DeepSeekData: Decodable {
    let available: Bool
    let balances: [DeepSeekBalance]

    enum CodingKeys: String, CodingKey { case available, balances }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        available = try c.decode(Bool.self, forKey: .available)
        balances = try c.decode([DeepSeekBalance].self, forKey: .balances)
    }
}

struct QuotaWindow: Decodable {
    let id: String
    let label: String?
    let durationSeconds: Int?
    let remainingPercent: Double?
    let resetsAt: Date?

    enum CodingKeys: String, CodingKey { case id, label, durationSeconds, remainingPercent, resetsAt }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        let fromCache = decoder.userInfo[.quotaFromCache] as? Bool == true
        id = try c.decodeIfPresent(String.self, forKey: .id) ?? ""
        let rawLabel = try c.decodeIfPresent(String.self, forKey: .label)
        var duration = try c.decodeIfPresent(Int.self, forKey: .durationSeconds)
        var remaining = try c.decodeIfPresent(Double.self, forKey: .remainingPercent)
        if fromCache {
            if let value = duration, value <= 0 { duration = nil }
            if let value = remaining, !value.isFinite || value < 0 || value > 100 { remaining = nil }
            label = QuotaCacheSanitizer.windowLabel(rawLabel, duration: duration)
        } else {
            label = rawLabel
        }
        durationSeconds = duration
        remainingPercent = remaining
        resetsAt = QuotaDate.parse(try c.decodeIfPresent(String.self, forKey: .resetsAt))
    }
}

struct CodexData: Decodable {
    let plan: String?
    let windows: [QuotaWindow]
    let sessionAccountVerified: Bool?
    let subscriptionExpiresAt: Date?
    let subscriptionRenewsAt: Date?
    let subscriptionFromToken: Bool?

    enum CodingKeys: String, CodingKey {
        case plan, windows, sessionAccountVerified
        case subscriptionExpiresAt, subscriptionRenewsAt, subscriptionFromToken
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        let fromCache = decoder.userInfo[.quotaFromCache] as? Bool == true
        let rawPlan = try c.decodeIfPresent(String.self, forKey: .plan)
        plan = fromCache ? QuotaCacheSanitizer.plan(rawPlan) : rawPlan
        windows = try c.decode([QuotaWindow].self, forKey: .windows)
        sessionAccountVerified = try c.decodeIfPresent(Bool.self, forKey: .sessionAccountVerified)
        func date(_ key: CodingKeys) throws -> Date? {
            guard let raw = try c.decodeIfPresent(String.self, forKey: key) else { return nil }
            guard let value = QuotaCacheSanitizer.strictUTCSeconds(raw) else {
                throw DecodingError.dataCorruptedError(forKey: key, in: c,
                                                       debugDescription: "订阅时间不是严格 UTC 秒")
            }
            return value
        }
        subscriptionExpiresAt = try date(.subscriptionExpiresAt)
        subscriptionRenewsAt = try date(.subscriptionRenewsAt)
        subscriptionFromToken = try c.decodeIfPresent(Bool.self, forKey: .subscriptionFromToken)
    }
}

struct AntigravityGroup: Decodable {
    let id: String?
    let label: String
    let buckets: [QuotaWindow]

    enum CodingKeys: String, CodingKey { case id, label, buckets }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        let fromCache = decoder.userInfo[.quotaFromCache] as? Bool == true
        id = try c.decodeIfPresent(String.self, forKey: .id)
        let rawLabel = try c.decodeIfPresent(String.self, forKey: .label)
        label = fromCache ? (QuotaCacheSanitizer.groupLabel(rawLabel) ?? "") : (rawLabel ?? "")
        buckets = try c.decode([QuotaWindow].self, forKey: .buckets)
    }
}

struct AntigravityData: Decodable {
    let groups: [AntigravityGroup]

    enum CodingKeys: String, CodingKey { case groups }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        groups = try c.decode([AntigravityGroup].self, forKey: .groups)
    }
}

struct QuotaCard: Decodable {
    let id: QuotaCardID
    let status: QuotaStatus
    let source: QuotaSource?
    let credentialSource: DeepSeekCredentialSource?
    let sampledAt: Date?
    let checkedAt: Date?
    let errorCode: String?
    let fromCache: Bool?
    let deepSeek: DeepSeekData?
    let codex: CodexData?
    let antigravity: AntigravityData?
    let minimax: MiniMaxData?

    enum CodingKeys: String, CodingKey {
        case id, status, source, credentialSource, sampledAt, checkedAt, errorCode, fromCache, data
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(QuotaCardID.self, forKey: .id)
        status = (try? c.decode(QuotaStatus.self, forKey: .status)) ?? .unknown
        source = try? c.decodeIfPresent(QuotaSource.self, forKey: .source)
        credentialSource = try? c.decodeIfPresent(DeepSeekCredentialSource.self, forKey: .credentialSource)
        sampledAt = QuotaDate.parse(try? c.decodeIfPresent(String.self, forKey: .sampledAt))
        checkedAt = QuotaDate.parse(try? c.decodeIfPresent(String.self, forKey: .checkedAt))
        let diskCache = decoder.userInfo[.quotaFromCache] as? Bool == true
        let rawError = try? c.decodeIfPresent(String.self, forKey: .errorCode)
        errorCode = diskCache ? QuotaCacheSanitizer.errorCode(rawError) : rawError
        fromCache = diskCache ? true : (try? c.decodeIfPresent(Bool.self, forKey: .fromCache))
        let hasData = c.contains(.data) && !((try? c.decodeNil(forKey: .data)) ?? false)
        func corrupt() -> DecodingError {
            .dataCorruptedError(forKey: .data, in: c, debugDescription: "额度数据无效")
        }
        switch id {
        case .deepseek:
            if hasData, let value = try? c.decode(DeepSeekData.self, forKey: .data) {
                deepSeek = value
            } else if hasData {
                throw corrupt()
            } else {
                deepSeek = nil
            }
            codex = nil; antigravity = nil; minimax = nil
        case .codex:
            if hasData, let value = try? c.decode(CodexData.self, forKey: .data) {
                codex = value
            } else if hasData {
                throw corrupt()
            } else {
                codex = nil
            }
            deepSeek = nil; antigravity = nil; minimax = nil
        case .agy:
            if hasData, let value = try? c.decode(AntigravityData.self, forKey: .data) {
                antigravity = value
            } else if hasData {
                throw corrupt()
            } else {
                antigravity = nil
            }
            deepSeek = nil; codex = nil; minimax = nil
        case .minimax:
            if hasData, let value = try? c.decode(MiniMaxData.self, forKey: .data) {
                minimax = value
            } else if hasData {
                throw corrupt()
            } else {
                minimax = nil
            }
            deepSeek = nil; codex = nil; antigravity = nil
        }
    }
}

struct QuotaSnapshot: Decodable {
    let schemaVersion: Int
    let generatedAt: Date?
    let cards: [QuotaCard]

    enum CodingKeys: String, CodingKey { case schemaVersion, generatedAt, cards }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        schemaVersion = try c.decodeIfPresent(Int.self, forKey: .schemaVersion) ?? 0
        generatedAt = QuotaDate.parse(try c.decodeIfPresent(String.self, forKey: .generatedAt))
        let wrappers = try c.decodeIfPresent([FailableCard].self, forKey: .cards) ?? []
        cards = wrappers.compactMap(\.card)
    }

    var isSupported: Bool { schemaVersion == 1 }

    func card(_ id: QuotaCardID) -> QuotaCard? { cards.first { $0.id == id } }
}

private struct FailableCard: Decodable {
    let card: QuotaCard?
    init(from decoder: Decoder) throws { card = try? QuotaCard(from: decoder) }
}

enum QuotaDate {
    static func parse(_ raw: String?) -> Date? {
        guard let raw, !raw.isEmpty else { return nil }
        let formatter = ISO8601DateFormatter()
        formatter.formatOptions = [.withInternetDateTime]
        return formatter.date(from: raw)
    }
}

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
