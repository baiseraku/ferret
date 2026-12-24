import Foundation
import Darwin

final class CodexAlertLedger {
    private struct Entry: Codable, Hashable {
        let accountKey: String
        let durationSeconds: Int
        let resetsAtEpoch: TimeInterval

        init?(_ alert: CodexLowAlert, at time: TimeInterval) {
            guard !alert.accountKey.isEmpty, [18000, 604800].contains(alert.durationSeconds),
                  let reset = alert.resetsAtEpoch, reset.isFinite, reset > time else { return nil }
            accountKey = alert.accountKey
            durationSeconds = alert.durationSeconds
            resetsAtEpoch = reset
        }

        func covers(_ other: Entry) -> Bool {
            accountKey == other.accountKey && durationSeconds == other.durationSeconds
                && abs(other.resetsAtEpoch - resetsAtEpoch) <= 60
        }
    }

    static var defaultURL: URL {
        URL(fileURLWithPath: SUPPORT).appendingPathComponent("codex-alert-ledger.json")
    }

    private let url: URL
    private let now: () -> Date
    private var entries: Set<Entry>
    private(set) var persistenceFailed = false

    init(url: URL = CodexAlertLedger.defaultURL, now: @escaping () -> Date = Date.init) {
        self.url = url
        self.now = now
        entries = (try? JSONDecoder().decode(Set<Entry>.self, from: Data(contentsOf: url))) ?? []
    }

    func pending(_ alerts: [CodexLowAlert], threshold: Double = 10) -> [CodexLowAlert] {
        pruneExpired()
        let time = now().timeIntervalSince1970
        var seen = entries
        return alerts.filter { alert in
            guard alert.rawRemainingPercent >= 0, alert.rawRemainingPercent < threshold,
                  let entry = Entry(alert, at: time),
                  !seen.contains(where: { $0.covers(entry) }) else { return false }
            seen.insert(entry)
            return true
        }
    }

    func markPresented(_ alerts: [CodexLowAlert]) {
        let time = now().timeIntervalSince1970
        let old = entries
        entries.formUnion(alerts.compactMap { Entry($0, at: time) })
        if old != entries || persistenceFailed { persist() }
    }

    func dismiss(_ alerts: [CodexLowAlert]) { markPresented(alerts) }

    func pruneExpired() {
        let time = now().timeIntervalSince1970
        let count = entries.count
        entries = entries.filter { $0.resetsAtEpoch > time }
        if entries.count != count { persist() }
    }

    private func persist() {
        do {
            try FileManager.default.createDirectory(at: url.deletingLastPathComponent(),
                                                    withIntermediateDirectories: true,
                                                    attributes: [.posixPermissions: 0o700])
            if url.standardizedFileURL == Self.defaultURL.standardizedFileURL {
                let directory = open(url.deletingLastPathComponent().path, O_RDONLY | O_DIRECTORY | O_NOFOLLOW)
                guard directory >= 0 else { throw CocoaError(.fileWriteNoPermission) }
                defer { close(directory) }
                guard fchmod(directory, 0o700) == 0 else { throw CocoaError(.fileWriteNoPermission) }
            }
            let data = try JSONEncoder().encode(entries)
            var template = Array((url.path + ".XXXXXX").utf8CString)
            let fd = mkstemp(&template)
            guard fd >= 0 else { throw CocoaError(.fileWriteUnknown) }
            let path = String(cString: template)
            defer { unlink(path) }
            let file = FileHandle(fileDescriptor: fd, closeOnDealloc: true)
            guard fchmod(fd, 0o600) == 0 else { throw CocoaError(.fileWriteNoPermission) }
            try file.write(contentsOf: data)
            try file.close()
            guard rename(path, url.path) == 0 else { throw CocoaError(.fileWriteUnknown) }
            persistenceFailed = false
        } catch {
            persistenceFailed = true
        }
    }
}
