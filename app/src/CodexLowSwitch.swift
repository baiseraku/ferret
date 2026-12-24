import Cocoa

extension CodexQuotaAccount {
    var availableQuota: Double? {
        guard !id.isEmpty, id != "__live__", !isActive, status == "fresh", errorCode == nil,
              !windows.isEmpty, windows.allSatisfy({ (10...100).contains($0.rawRemainingPercent) })
        else { return nil }
        return windows.map(\.rawRemainingPercent).min()
    }
}

extension CodexQuotaCheckReply {
    func allowsLowSwitch(from source: String, to target: String) -> Bool {
        ok && activeAccountKey == source && accounts.contains { row in
            row.isActive && row.accountKey == source && row.status == "fresh" && row.errorCode == nil &&
            lowAlerts.contains { $0.accountKey == source && $0.accountId == row.id &&
                (0..<10).contains($0.rawRemainingPercent) }
        } && accounts.contains { $0.id == target && $0.accountKey != source && $0.availableQuota != nil }
    }
}
