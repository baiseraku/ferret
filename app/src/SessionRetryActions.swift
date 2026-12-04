import Cocoa

/// Queued residual re-inspection: keeps each partial item's own options and
/// confirmed identity, and never drops a click that arrives during a refresh.
extension AppDelegate {
    func retryRequests(for items: [SessionDeleteItemResult],
                       from requests: [SessionDeleteRequest]) -> [SessionRetryRequest] {
        let byKey = Dictionary(uniqueKeysWithValues: requests.map {
            ($0.source + "|" + $0.id, $0)
        })
        return items.compactMap { item in
            guard let request = byKey[item.source + "|" + item.id] else { return nil }
            return SessionRetryRequest(source: request.source, id: request.id,
                                       identity: request.identity,
                                       includeArtifacts: request.includeArtifacts,
                                       expectedNativeMatched: request.expectedNativeMatched)
        }
    }

    func queueSessionRetry(_ requests: [SessionRetryRequest]) {
        pendingSessionRetry = SessionRetryQueue.merge(pendingSessionRetry, adding: requests)
        runPendingSessionRetry()
        if window.attachedSheet != nil {
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) { [weak self] in
                self?.runPendingSessionRetry()
            }
        }
    }

    func runPendingSessionRetry() {
        guard !pendingSessionRetry.isEmpty, !sessionBusy,
              window.attachedSheet == nil else { return }
        let requests = pendingSessionRetry
        pendingSessionRetry = []
        inspectResidualsAndConfirm(requests)
    }

    private func inspectResidualsAndConfirm(_ requests: [SessionRetryRequest]) {
        guard !requests.isEmpty, !sessionBusy, window.attachedSheet == nil else {
            pendingSessionRetry = SessionRetryQueue.merge(pendingSessionRetry, adding: requests)
            return
        }
        sessionBusy = true
        sessionView?.updateControls(self)
        actionLabel.stringValue = "正在复核残留范围…"
        let client = sessionClient
        let overrides = Dictionary(uniqueKeysWithValues: requests.map {
            ($0.source + "|" + $0.id, $0.includeArtifacts)
        })
        let artifacts = requests.first?.includeArtifacts
            ?? (sessionView?.artifactsIncluded ?? true)
        client.perform({
            var inspections: [SessionInspectResult] = []
            var errors: [String] = []
            for request in requests {
                do {
                    var arguments = ["inspect", "--source", request.source,
                                     "--id", request.id, "--allow-missing"]
                    if let data = try? JSONEncoder().encode(request.identity) {
                        arguments += ["--identity-json", String(decoding: data, as: UTF8.self)]
                    }
                    inspections.append(try client.run(SessionInspectResult.self,
                                                      arguments, timeout: 90))
                } catch {
                    errors.append("\(SessionFormat.source(request.source)) "
                                  + "\(request.id.prefix(8))：" + error.localizedDescription)
                }
            }
            return (inspections, errors)
        }) { [weak self] result in
            guard let self else { return }
            self.sessionBusy = false
            self.sessionView?.updateControls(self)
            switch result {
            case .failure(let error):
                self.reportSessionFeedback("复核残留失败", notes: [error.localizedDescription])
            case .success(let (inspections, errors)):
                if inspections.isEmpty {
                    self.reportNothingCleanable([], errors: errors, artifacts: artifacts,
                                                includeOverrides: overrides)
                    return
                }
                var changes: [String: [String]] = [:]
                for inspect in inspections {
                    if let delta = inspect.identityChanges, !delta.isEmpty {
                        changes[SessionDeletionPlan.key(inspect)] = delta
                    }
                }
                self.confirmInspectedSessions(
                    inspections, artifacts: artifacts, errors: errors,
                    includeOverrides: overrides, identityChanges: changes)
            }
        }
    }
}
