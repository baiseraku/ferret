import Foundation

extension CodexQuotaCheckReply {
    // The server sample time is retained on a cache hit. Reopening the panel cannot extend its life.
    func matchesLocal(_ local: CodexQuotaCheckReply, now: Date = Date()) -> Bool {
        let format = ISO8601DateFormatter()
        format.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        guard let date = format.date(from: sampledAt) ?? ISO8601DateFormatter().date(from: sampledAt),
              (0..<300).contains(now.timeIntervalSince(date)), ok, local.ok,
              let source = activeAccountKey, source == local.activeAccountKey,
              accounts.count == local.accounts.count, !accounts.isEmpty,
              magpieState.openaiBaseUrl == local.magpieState.openaiBaseUrl,
              magpieState.mcpCountOn3425 == local.magpieState.mcpCountOn3425 else { return false }
        return zip(accounts, local.accounts).allSatisfy { sample, disk in
            sample.id == disk.id && sample.accountKey == disk.accountKey && sample.label == disk.label
                && sample.isActive == disk.isActive && sample.credentialRevision != nil
                && sample.credentialRevision == disk.credentialRevision
                && sample.status == "fresh" && sample.errorCode == nil && !sample.windows.isEmpty
                && disk.status == "local" && disk.errorCode == nil
                && sample.windows.allSatisfy { ($0.resetsAtEpoch ?? .infinity) > now.timeIntervalSince1970 }
        }
    }
}

extension CodexSwitchClient {
    func loadPanelQuota(reuse: Bool, cached: CodexQuotaCheckReply?,
                        preview: @escaping ([CodexQuotaAccount]) -> Void,
                        completion: @escaping Completion<CodexQuotaCheckReply>) {
        guard reuse else { return checkQuota(completion: completion) }
        checkQuota(localOnly: true) { result in
            guard case .success(let local) = result, local.ok else {
                return completion(result)
            }
            if let cached, cached.matchesLocal(local) {
                return completion(.success(cached))
            }
            preview(local.accounts)
            self.checkQuota(completion: completion)
        }
    }
}
