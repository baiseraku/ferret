import Foundation

enum SessionRound4Tests {
    private static var checks = 0

    private static func expect(_ condition: @autoclosure () -> Bool, _ message: String) {
        checks += 1
        guard condition() else { fatalError("FAIL: " + message) }
    }

    private static func decode<Value: Decodable>(_ type: Value.Type,
                                                  _ json: String) throws -> Value {
        try SessionClient.decode(type, output: .init(status: 0, stdout: Data(json.utf8),
                                                     stderr: Data()))
    }

    private static func inspectJSON(id: String, kind: String = "conversation",
                                    canDelete: Bool = true, extra: String = "") -> String {
        """
        {"source":"agy-cli","id":"\(id)","item":{"source":"agy-cli","id":"\(id)",
          "title":"T","isActive":false,"kind":"\(kind)","path":"/tmp/\(id)"},
         "files":[{"path":"/tmp/\(id)/a.db","bytes":100,"kind":"session-db"}],
         "records":[],"preview":[],"preserved":[],"canDelete":\(canDelete),
         "blockedReason":"","totalBytes":100\(extra)}
        """
    }

    static func run() throws {
        var ninth = try (0..<8).map {
            try decode(SessionInspectResult.self, inspectJSON(id: "plain-\($0)"))
        }
        let native = try decode(SessionInspectResult.self, inspectJSON(
            id: "agy-nine",
            extra: ",\"native\":{\"available\":true,\"ok\":true,"
                + "\"matched\":[\"agy-nine\",\"child-a\"]}"))
        ninth.append(native)
        let lines = SessionDeletionPlan.detailLines(ninth, includeArtifacts: true)
        expect(lines.contains { $0.contains("AGY 原生删除完整范围（共 1 项）") },
               "list ninth and later native targets")
        expect(lines.contains { $0.contains("agy-nine") && $0.contains("child-a") },
               "show full native matched range")
        let orphan = try decode(SessionInspectResult.self, inspectJSON(
            id: "orphan", kind: "orphan_brain"))
        let overrides = ["agy-cli|orphan": false]
        expect(SessionDeletionPlan.partition([orphan], includeArtifacts: true,
                                             overrides: overrides).cleanable.isEmpty,
               "per-item artifacts override blocks orphan")
        expect(SessionDeletionPlan.detailLines([orphan], includeArtifacts: true,
                                               overrides: overrides)
            .contains { $0.contains("孤立产物需勾选") },
               "override reason is shown")
        let changed = try decode(SessionInspectResult.self, inspectJSON(
            id: "changed", extra: ",\"identityChanges\":[\"/tmp/a\"]"))
        expect(changed.identityChanges == ["/tmp/a"], "decode identity changes")
        expect(SessionDeletionPlan.entryLines(changed, includeArtifacts: true,
                                              changes: ["/tmp/a"])
            .contains { $0.contains("对象身份/范围已变化") },
               "warn about identity changes")
        let first = SessionRetryRequest(source: "agy-cli", id: "x", identity: ["/a": "1:2"],
                                        includeArtifacts: false, expectedNativeMatched: nil)
        let second = SessionRetryRequest(source: "agy-cli", id: "x", identity: ["/a": "3:4"],
                                         includeArtifacts: true, expectedNativeMatched: ["x"])
        let merged = SessionRetryQueue.merge([first], adding: [second])
        expect(merged.count == 1 && merged[0].identity["/a"] == "3:4"
            && merged[0].includeArtifacts, "keep each retried item's own context")
        print("PASS: \(checks) round4 checks")
    }
}
