import Foundation

@main
struct SessionManagerTests {
    private static var checks = 0

    private static func expect(_ condition: @autoclosure () -> Bool, _ message: String) {
        checks += 1
        guard condition() else { fatalError("FAIL: " + message) }
    }

    private static func decode<Value: Decodable>(_ type: Value.Type, _ json: String) throws -> Value {
        try SessionClient.decode(type, output: .init(status: 0, stdout: Data(json.utf8), stderr: Data()))
    }

    static func main() throws {
        let items = try list()
        checkFilter(items)
        checkSelection(items)
        checkDetail()
        try checkBatch()
        try checkDeletionPlan()
        try SessionRound4Tests.run()
        checkErrors()
        checkRequestEncoding()
        print("PASS: \(checks) session checks")
    }

    private static func list() throws -> [SessionItem] {
        let payload = try decode(SessionListResult.self, """
        {"items":[
          {"source":"codex","id":"11111111-1111-4111-8111-111111111111","kind":"conversation",
           "title":"Alpha","cwd":"/tmp/a","model":"gpt","createdAt":1000,"updatedAt":2000,
           "bytes":2048,"isActive":false,"archived":false,"path":"/tmp/a/rollout.jsonl",
           "tokensUsed":12,"fileCount":2},
          {"source":"agy-cli","id":"22222222-2222-4222-8222-222222222222","title":"Beta",
           "cwd":"/tmp/b","updatedAt":3000,"bytes":512,"isActive":true,
           "activeReason":"agy PID 7","path":"/tmp/b/session.db"},
          {"source":"dsh","id":"33333333-3333-4333-8333-333333333333","kind":"orphan_brain",
           "title":"Gamma","cwd":"/tmp/c","bytes":0,"isActive":false,"path":"/tmp/c/brain",
           "crossRootNote":"正文在 agy-cli 根","fileCount":0}
        ],"sources":[{"source":"codex","count":1,"bytes":2048,"error":null},{"source":"agy-cli",
        "count":1,"bytes":512,"error":"root missing"}],"notes":["note"],"generatedAt":5}
        """)
        expect(payload.items.count == 3 && payload.sources.count == 2, "decode list payload")
        expect(payload.items[0].fileCount == 2 && payload.items[0].tokensUsed == 12, "decode counters")
        expect(payload.items[1].isActive && payload.items[1].activeReason == "agy PID 7", "decode active state")
        expect(payload.items[1].kind == "conversation" && payload.items[1].archived == false,
               "apply item defaults")
        expect(payload.items[2].crossRootNote == "正文在 agy-cli 根", "decode cross root note")
        expect(payload.sources[1].error == "root missing", "preserve source error")
        expect(SessionFormat.source("agy-desktop") == "AGY 桌面", "render source label")
        let summary = SessionFormat.summary(payload.items)
        expect(summary.contains("3 个会话") && summary.contains("可清理 2"), "render summary counts")
        expect(SessionFormat.bytes(0) == "0 B", "format zero bytes")
        expect(SessionFormat.bytes(2048) == ByteCountFormatter.string(fromByteCount: 2048,
                                                                     countStyle: .file),
               "format bytes natively")
        expect(SessionFormat.date(nil) == "—" && !SessionFormat.date(2000).isEmpty,
               "format missing and present dates")
        expect(SessionFormat.status("partial") == "部分残留" && SessionFormat.status("blocked") == "已阻止",
               "render result statuses")
        return payload.items
    }

    private static func checkFilter(_ items: [SessionItem]) {
        expect(SessionFilter.apply(items, source: "all", query: "").count == 3, "all sources")
        expect(SessionFilter.apply(items, source: "codex", query: "").map(\.id).first?.hasPrefix("1111") == true,
               "codex filter")
        expect(SessionFilter.apply(items, source: "agy", query: "").count == 1, "agy includes CLI")
        expect(SessionFilter.apply(items, source: "dsh", query: "").count == 1, "dsh filter")
        expect(SessionFilter.apply(items, source: "all", query: "ALPHA").count == 1, "case-insensitive query")
        expect(SessionFilter.apply(items, source: "all", query: "/tmp/b").count == 1, "query cwd")
        expect(SessionFilter.apply(items, source: "all", query: "nothing").isEmpty, "query miss")
        expect(SessionFilter.key(items[0]) == "codex|11111111-1111-4111-8111-111111111111",
               "stable selection key")
    }

    private static func checkSelection(_ items: [SessionItem]) {
        let all = Set(items.map(SessionFilter.key))
        let visible = SessionFilter.apply(items, source: "codex", query: "")
        expect(SessionSelection.resolve(visible, selected: all, includeArtifacts: true)
            == Set(visible.map(SessionFilter.key)), "drop selections hidden by filters")
        expect(SessionSelection.visible(items, selected: all).count == 3, "keep all visible items")
        expect(SessionSelection.visible(visible, selected: all).count == 1,
               "selected items follow filters")
        expect(SessionSelection.actionable(items, includeArtifacts: true).count == 2,
               "exclude active sessions from actionable")
        let orphan = items[2]
        expect(!SessionDeletionPlan.isActionable(orphan, includeArtifacts: false),
               "orphan brain needs artifacts enabled")
        expect(SessionDeletionPlan.isActionable(orphan, includeArtifacts: true),
               "orphan brain is actionable with artifacts")
        expect(SessionSelection.resolve([orphan], selected: [SessionFilter.key(orphan)],
                                        includeArtifacts: false).isEmpty,
               "unchecked orphan is trimmed from selection")
    }

    private static func checkDetail() {
        let inspect = try! decode(SessionInspectResult.self, """
        {"source":"codex","id":"11111111-1111-4111-8111-111111111111","item":{
          "source":"codex","id":"11111111-1111-4111-8111-111111111111","title":"Alpha",
          "cwd":"/tmp/a","model":"gpt","bytes":10,"isActive":false,"path":"/tmp/a/r.jsonl"},
         "files":[{"path":"/tmp/a/r.jsonl","bytes":10,"kind":"rollout","identity":"1:2"}],
         "records":[{"database":"state.db","table":"threads","count":1,"description":"线程元数据"}],
         "preview":["hello world"],
         "preserved":[{"path":"/tmp/a/attachments","reason":"共享附件"}],
         "native":{"available":true,"binary":"/bin/codex","command":"codex delete --force <uuid>"},
         "canDelete":true,"blockedReason":"","totalBytes":10}
        """)
        expect(inspect.identity["/tmp/a/r.jsonl"] == "1:2", "build identity map")
        expect(inspect.canDelete && inspect.native?.available == true, "decode permission and native info")
        let text = SessionDetailText.render(inspect)
        expect(text.contains("hello world") && text.contains("rollout") && text.contains("共享附件"),
               "render detail preview, files, preserved notes")
        expect(text.contains("状态：可清理") && text.contains("线程元数据"), "render detail status and records")
        let blocked = try! decode(SessionInspectResult.self, """
        {"source":"dsh","id":"33333333-3333-4333-8333-333333333333","item":{
          "source":"dsh","id":"33333333-3333-4333-8333-333333333333","title":"Gamma","isActive":true,
          "activeReason":"session.lock busy","path":"/tmp/c"},
         "files":[],"records":[],"preview":[],"preserved":[],"canDelete":false,
         "blockedReason":"session.lock busy","totalBytes":0}
        """)
        expect(SessionDetailText.render(blocked).contains("运行中"), "render active detail state")
        expect(blocked.identity.isEmpty, "empty identity for empty files")
    }

    private static func checkBatch() throws {
        let batch = try decode(SessionDeleteBatchResult.self, """
        {"items":[
          {"source":"codex","id":"11111111-1111-4111-8111-111111111111","status":"deleted",
           "removedPaths":["/a"],"prunedRecords":["state.db.threads: 1"],"residuals":[],
           "preservedNotes":["shared"],"freedBytes":100,"error":null,"detail":""},
          {"source":"agy-cli","id":"22222222-2222-4222-8222-222222222222","status":"blocked",
           "removedPaths":[],"prunedRecords":[],"residuals":[{"path":"/b","reason":"busy"}],
           "preservedNotes":[],"freedBytes":0,"error":"会话活跃","detail":""}
        ],"summary":{"total":2,"deleted":1,"partial":0,"blocked":1,"failed":0,"freedBytes":100}}
        """)
        expect(batch.items[0].status == "deleted" && batch.items[0].freedBytes == 100,
               "decode delete result")
        expect(batch.items[1].residuals.first?.reason == "busy" && batch.items[1].label == "已阻止",
               "decode residual and blocked label")
        expect(batch.summary.deleted + batch.summary.blocked == 2 && batch.summary.freedBytes == 100,
               "decode batch summary")
        let partial = SessionDeleteItemResult(
            source: "dsh", id: "partial", status: "partial", removedPaths: [],
            prunedRecords: [], residuals: [], preservedNotes: [], freedBytes: 0,
            error: nil, detail: "")
        expect(SessionDeletionPlan.retryable([partial] + batch.items).map(\.id) == ["partial"],
               "offer retry only for partial results")
    }

    private static func checkErrors() {
        do {
            _ = try SessionClient.decode(SessionItem.self, output: .init(
                status: 1, stdout: Data(#"{"error":"bad uuid"}"#.utf8),
                stderr: Data("diagnostic".utf8)))
            expect(false, "error reply should throw")
        } catch {
            expect(error.localizedDescription == "bad uuid", "prefer CLI JSON error")
        }
        expect(sessionCLIScriptPath().hasSuffix("session_manager/cli.py"), "resolve CLI script path")
    }

    private static func checkRequestEncoding() {
        let request = SessionDeleteRequest(source: "codex", id: "11111111-1111-4111-8111-111111111111",
                                           identity: ["/a": "1:2"], includeArtifacts: true)
        let data = try! JSONEncoder().encode([request])
        let object = try! JSONSerialization.jsonObject(with: data) as! [[String: Any]]
        expect(object[0]["source"] as? String == "codex", "encode source")
        expect((object[0]["identity"] as? [String: String])?["/a"] == "1:2", "encode identity")
        expect(object[0]["includeArtifacts"] as? Bool == true, "encode artifacts flag")
        let native = SessionDeleteRequest(source: "agy-cli", id: "native",
                                          identity: [:], includeArtifacts: true,
                                          expectedNativeMatched: ["native"])
        let nativeData = try! JSONEncoder().encode([native])
        let nativeObject = try! JSONSerialization.jsonObject(
            with: nativeData) as! [[String: Any]]
        expect(nativeObject[0]["expectedNativeMatched"] as? [String] == ["native"],
               "encode confirmed native scope")
    }

    private static func inspectJSON(id: String, active: Bool = false, total: Int64 = 1000,
                                    artifactBytes: Int64 = 0, kind: String = "conversation",
                                    canDelete: Bool? = nil, extra: String = "") -> String {
        let artifact = artifactBytes > 0 ? """
        ,{"path":"/tmp/\(id)/brain","bytes":\(artifactBytes),"kind":"brain-artifacts","fileCount":2}
        """ : ""
        let allowed = canDelete ?? !active
        return """
        {"source":"agy-cli","id":"\(id)","item":{"source":"agy-cli","id":"\(id)","title":"T",
          "isActive":\(active),"kind":"\(kind)","path":"/tmp/\(id)"},
         "files":[{"path":"/tmp/\(id)/a.db","bytes":\(total - artifactBytes),"kind":"session-db"}\(artifact)],
         "records":[],"preview":[],"preserved":[],"canDelete":\(allowed),
         "blockedReason":"","totalBytes":\(total)\(extra)}
        """
    }

    private static func checkDeletionPlan() throws {
        let clean = try decode(SessionInspectResult.self, inspectJSON(
            id: "clean", total: 1000, artifactBytes: 400))
        expect(SessionDeletionPlan.reclaimableBytes(clean, includeArtifacts: true) == 1000,
               "artifacts included keeps full size")
        expect(SessionDeletionPlan.reclaimableBytes(clean, includeArtifacts: false) == 600,
               "unchecked artifacts are deducted")
        let blocked = try decode(SessionInspectResult.self, inspectJSON(id: "blocked", active: true))
        let plan = SessionDeletionPlan.partition([clean, blocked], includeArtifacts: true)
        expect(plan.cleanable.count == 1 && plan.blocked.count == 1,
               "partition cleanable and blocked")
        let lines = SessionDeletionPlan.detailLines([clean, blocked], includeArtifacts: false)
        expect(lines.contains { $0.contains("关联产物将保留") }, "explain retained artifacts")
        expect(lines.contains { $0.contains("运行中") }, "explain blocked entries")
        let orphan = try decode(SessionInspectResult.self, inspectJSON(
            id: "orphan", kind: "orphan_brain", canDelete: true))
        let noArtifacts = SessionDeletionPlan.partition(
            [orphan, clean], includeArtifacts: false)
        expect(noArtifacts.cleanable.count == 1
            && noArtifacts.blocked.first?.item.id == "orphan",
               "artifact switch excludes orphan brain")
        expect(SessionDeletionPlan.detailLines([orphan], includeArtifacts: false)
            .contains { $0.contains("孤立产物需勾选") }, "explain skipped orphan brain")
        let denied = try decode(SessionInspectResult.self, inspectJSON(
            id: "denied", canDelete: false))
        expect(SessionDeletionPlan.partition([denied], includeArtifacts: true).cleanable.isEmpty,
               "canDelete false is never confirmable")
        let nativeMiss = try decode(SessionInspectResult.self, inspectJSON(
            id: "agy-native", extra: ",\"native\":{\"available\":true,\"ok\":true,"
                + "\"matched\":[\"other-id\"]}"))
        expect(!SessionDeletionPlan.isActionable(nativeMiss, includeArtifacts: true),
               "native scope miss blocks deletion")
        expect(SessionDeletionPlan.blockedReason(nativeMiss, includeArtifacts: true)
            .contains("原生"), "explain native scope miss")
        let nativeOK = try decode(SessionInspectResult.self, inspectJSON(
            id: "agy-native", extra: ",\"native\":{\"available\":true,\"ok\":true,"
                + "\"matched\":[\"agy-native\"]}"))
        expect(SessionDeletionPlan.isActionable(nativeOK, includeArtifacts: true),
               "native scope match allows deletion")
        let nativeFail = try decode(SessionInspectResult.self, inspectJSON(
            id: "agy-native", extra: ",\"native\":{\"available\":true,\"ok\":false,"
                + "\"matched\":[\"agy-native\"]}"))
        expect(!SessionDeletionPlan.isActionable(nativeFail, includeArtifacts: true),
               "failed native probe blocks deletion")
        let agy = try decode(SessionInspectResult.self, inspectJSON(
            id: "agy", extra: ",\"children\":[\"c1\",\"c2\"],"
                + "\"native\":{\"available\":true,\"ok\":true,"
                + "\"matched\":[\"c1\",\"m2\"]}"))
        let agyLines = SessionDeletionPlan.entryLines(agy, includeArtifacts: true)
        expect(agyLines.contains { $0.contains("原生子会话 2") }, "show AGY children")
        expect(agyLines.contains { $0.contains("原生预检命中 2") }, "show native matched scope")
        expect(agyLines.contains { $0.contains("注意") }, "warn when matched misses the id")
        let many = try (0..<10).map {
            try decode(SessionInspectResult.self, inspectJSON(id: "m\($0)"))
        }
        let truncated = SessionDeletionPlan.detailLines(many, includeArtifacts: true)
        expect(truncated.contains { $0.contains("另有 2 项") }, "truncate detail after eight")
        expect(SessionDeletionPlan.totalBytes(many, includeArtifacts: true) == 10000,
               "sum expected reclaimed bytes")
        let blockedMany = try (0..<6).map {
            try decode(SessionInspectResult.self, inspectJSON(id: "b\($0)", active: true))
        }
        expect(SessionDeletionPlan.detailLines(blockedMany, includeArtifacts: true)
            .contains { $0.contains("另有 3 个不可清理项") }, "cap blocked detail")
        expect(SessionDeletionPlan.blockedDetailLines(blockedMany, includeArtifacts: true)
            .contains { $0.contains("另有 3 个不可清理项") }, "cap blocked prompt lines")
        expect(!SessionDeletionPlan.needsScroll(Array(repeating: "line", count: 10)),
               "ten lines fit an alert")
        expect(SessionDeletionPlan.needsScroll(Array(repeating: "line", count: 11)),
               "eleven lines need a scroll view")
        let errors = (0..<6).map { "error \($0)" }
        let errorLines = SessionDeletionPlan.errorLines(errors)
        expect(errorLines.contains { $0.contains("另有 3 项复核失败") }, "cap review errors")
        expect(SessionRefreshText.failureSummary(preserveActionLabel: true, error: "boom") == nil,
               "refresh failure keeps the cleanup summary")
        expect(SessionRefreshText.failureSummary(preserveActionLabel: false, error: "boom")?
            .contains("boom") == true, "refresh failure is shown when not preserving")
        let requests = (0..<120).map {
            SessionDeleteRequest(source: "codex", id: "id\($0)", identity: [:],
                                 includeArtifacts: true)
        }
        let chunks = SessionClient.chunked(requests)
        expect(chunks.count == 3 && chunks.map(\.count) == [50, 50, 20],
               "batch more than fifty requests")
        expect(SessionClient.chunked([Int]()).isEmpty, "empty batches stay empty")
        let merged = SessionBatchSummary(total: 1, deleted: 1, partial: 0, blocked: 0,
                                         failed: 0, freedBytes: 10)
            .adding(SessionBatchSummary(total: 2, deleted: 0, partial: 1, blocked: 1,
                                        failed: 0, freedBytes: 5))
        expect(merged.total == 3 && merged.partial == 1 && merged.blocked == 1
            && merged.freedBytes == 15, "merge batch summaries")
        let orphanRequest = SessionRetryRequest(
            source: "agy-cli", id: "orphan", identity: ["/a": "1:2"],
            includeArtifacts: false, expectedNativeMatched: ["orphan"])
        let queued = SessionRetryQueue.merge(
            [orphanRequest], adding: [orphanRequest,
                SessionRetryRequest(source: "codex", id: "c", identity: [:],
                                    includeArtifacts: true, expectedNativeMatched: nil)])
        expect(queued.count == 2 && queued[0] == orphanRequest, "dedupe queued retries")
        expect(SessionDeletionPlan.needsScroll(Array(repeating: "x", count: 11)),
               "retry and alert details share the scroll threshold")
        let detail = try decode(SessionInspectResult.self, inspectJSON(
            id: "orphan-detail", kind: "orphan_brain", canDelete: true))
        expect(!SessionDeletionPlan.detailDeleteEnabled(detail, includeArtifacts: false)
            && SessionDeletionPlan.detailDeleteEnabled(detail, includeArtifacts: true),
               "detail button follows the artifacts switch")
    }
}
