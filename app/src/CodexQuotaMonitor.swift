import Foundation

/// 与菜单栏面板共用主线程，休眠、停用或换号后丢弃旧请求的结果。
final class CodexQuotaMonitor {
    static let preference = "codexLowQuotaAlertEnabled"
    var onLowQuotaAlert: ((CodexQuotaCheckReply, [CodexLowAlert]) -> Bool)?
    var onFreshLowAlerts: ((CodexQuotaCheckReply, [CodexLowAlert]) -> Void)?
    var onQuotaUpdate: ((CodexQuotaCheckReply) -> Void)?
    let ledger: CodexAlertLedger
    private let client: CodexSwitchClient
    private let defaults: UserDefaults
    private let interval: TimeInterval
    private var timer: Timer?
    private var running = false
    private var sleeping = false
    private var generation = 0
    private var inFlight = false
    private var pendingForce = false

    init(client: CodexSwitchClient = CodexSwitchClient(), ledger: CodexAlertLedger = CodexAlertLedger(),
         defaults: UserDefaults = .standard, interval: TimeInterval = 300) {
        self.client = client
        self.ledger = ledger
        self.defaults = defaults
        self.interval = interval
    }

    deinit { timer?.invalidate() }

    private var enabled: Bool {
        defaults.object(forKey: Self.preference) == nil || defaults.bool(forKey: Self.preference)
    }

    func start() {
        guard !running else { return }
        running = true
        schedule()
    }

    func stop() {
        running = false
        invalidate()
    }

    func setSleeping(_ value: Bool) {
        guard sleeping != value else { return }
        sleeping = value
        if sleeping { invalidate() } else { schedule() }
    }

    func notifySwitched() {
        invalidate()
        schedule()
    }

    private func invalidate() {
        generation += 1
        timer?.invalidate()
        timer = nil
        inFlight = false
        pendingForce = false
    }

    private func schedule() {
        guard running, !sleeping else { return }
        let tick = Timer(timeInterval: interval, repeats: true) { [weak self] _ in
            self?.checkNow(force: false)
        }
        timer = tick
        RunLoop.main.add(tick, forMode: .common)
        checkNow(force: true)
    }

    func checkNow(force: Bool = false) {
        guard running, !sleeping, enabled else { return }
        guard !inFlight else {
            if force { pendingForce = true }
            return
        }
        inFlight = true
        let version = generation
        client.checkQuota { [weak self] result in
            guard let self, version == self.generation else { return }
            self.inFlight = false
            if self.pendingForce {
                self.pendingForce = false
                self.checkNow(force: true)
                return
            }
            guard self.enabled, case .success(let reply) = result, reply.ok else { return }
            self.onQuotaUpdate?(reply)
            guard version == self.generation else { return }
            let fresh = reply.lowAlerts.filter { alert in
                alert.rawRemainingPercent >= 0 && alert.rawRemainingPercent < 10 && reply.accounts.contains {
                    $0.accountKey == alert.accountKey && $0.id == alert.accountId
                        && $0.isActive && $0.status == "fresh" && $0.errorCode == nil
                }
            }
            if !fresh.isEmpty { self.onFreshLowAlerts?(reply, fresh) }
            guard version == self.generation, let present = self.onLowQuotaAlert else { return }
            let alerts = self.ledger.pending(fresh, threshold: 10)
            guard !alerts.isEmpty else { return }
            guard present(reply, alerts) else { return }
            self.ledger.markPresented(alerts)
        }
    }
}
