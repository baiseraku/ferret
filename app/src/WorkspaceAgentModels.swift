import Foundation

struct AgentDetail: Decodable {
    let code: String
    let message: String
    let runtimeState: String?
}

struct AgentStatus: Decodable, Identifiable {
    let id: String
    let name: String
    let installed: Bool
    let supportedScopes: [AgentScope]
    let defaultScope: AgentScope?
    let mcpScope: AgentScope?
    let hookScope: AgentScope?
    let enabled: Bool
    let syncedMirrors: Int
    let totalMirrors: Int
    let detail: AgentDetail
    let legacyMagpieDetected: Bool

    func preferredScope(integration: AgentIntegration?) -> AgentScope? {
        let scopes = [integration?.scope, enabled ? mcpScope : nil, defaultScope]
        return scopes.compactMap { $0 }.first(where: supportedScopes.contains)
    }
}

struct AgentOperationItem: Decodable {
    let agentId: String?
    let mirrorPath: String?
    let outcome: String
    let detail: AgentDetail
}

struct AgentStatusReply: Decodable {
    let schemaVersion: Int
    let ok: Bool
    let defaultScope: AgentScope
    let legacyMagpieDetected: Bool
    let agents: [AgentStatus]
    let results: [AgentOperationItem]
    let mirrorIssues: [AgentOperationItem]?
    let error: AgentDetail?
    let detail: AgentDetail?

    var issues: [String] {
        agentIssues(error: error, detail: detail, results: results)
    }

    var mirrorWarnings: [String] {
        (mirrorIssues ?? []).map { item in
            [item.mirrorPath, item.detail.message].compactMap { $0 }.joined(separator: " · ")
        }
    }
}

struct AgentLifecycleReply: Decodable {
    let schemaVersion: Int?
    let ok: Bool
    let results: [AgentOperationItem]?
    let error: AgentDetail?
    let detail: AgentDetail?

    var issues: [String] {
        agentIssues(error: error, detail: detail, results: results ?? [])
    }
}

private func agentIssues(error: AgentDetail?, detail: AgentDetail?, results: [AgentOperationItem]) -> [String] {
    let failures = results.filter { $0.outcome == "failed" || $0.outcome == "skipped" }.map(\.detail.message)
    let messages = [error?.message, detail?.message].compactMap { $0 } + failures
    return messages.reduce(into: []) { issues, message in
        if !message.isEmpty, !issues.contains(message) { issues.append(message) }
    }
}
