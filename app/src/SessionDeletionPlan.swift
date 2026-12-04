import Foundation

/// Pure selection rules shared by the AppKit view and the headless tests.
enum SessionSelection {
    static func resolve(_ visible: [SessionItem], selected: Set<String>,
                        includeArtifacts: Bool) -> Set<String> {
        let keys = Set(visible.filter {
            SessionDeletionPlan.isActionable($0, includeArtifacts: includeArtifacts)
        }.map(SessionFilter.key))
        return selected.intersection(keys)
    }

    static func visible(_ visible: [SessionItem], selected: Set<String>) -> [SessionItem] {
        visible.filter { selected.contains(SessionFilter.key($0)) }
    }

    static func actionable(_ items: [SessionItem], includeArtifacts: Bool) -> [SessionItem] {
        items.filter { SessionDeletionPlan.isActionable($0, includeArtifacts: includeArtifacts) }
    }
}

/// Confirmation-dialog planning: what may be deleted, what it frees, and how
/// much per-entry detail to show. Kept free of AppKit so `SessionManagerTests`
/// can exercise the exact rules used by `SessionActions`.
enum SessionDeletionPlan {
    static let detailLimit = 8
    static let blockedLimit = 3
    static let errorLimit = 3

    struct Partition {
        let cleanable: [SessionInspectResult]
        let blocked: [SessionInspectResult]
    }

    static func isActionable(_ item: SessionItem, includeArtifacts: Bool) -> Bool {
        if item.isActive { return false }
        if !includeArtifacts && item.kind == "orphan_brain" { return false }
        return true
    }

    static func nativeScopeOK(_ inspect: SessionInspectResult) -> Bool {
        guard inspect.item.source == "agy-cli", inspect.item.kind == "conversation",
              let native = inspect.native, native.available else { return true }
        return native.ok == true && (native.matched ?? []).contains(inspect.item.id)
    }

    static func isActionable(_ inspect: SessionInspectResult, includeArtifacts: Bool) -> Bool {
        inspect.canDelete && nativeScopeOK(inspect)
            && isActionable(inspect.item, includeArtifacts: includeArtifacts)
    }

    static func detailDeleteEnabled(_ inspect: SessionInspectResult,
                                    includeArtifacts: Bool) -> Bool {
        inspect.canDelete && isActionable(inspect.item, includeArtifacts: includeArtifacts)
    }

    static func detailDeleteTooltip(_ inspect: SessionInspectResult,
                                    includeArtifacts: Bool) -> String? {
        if detailDeleteEnabled(inspect, includeArtifacts: includeArtifacts) {
            return nil
        }
        if !includeArtifacts && inspect.item.kind == "orphan_brain" {
            return "需勾选「同时清理关联产物」"
        }
        return inspect.blockedReason ?? "当前不可清理"
    }

    static func key(_ inspect: SessionInspectResult) -> String {
        inspect.item.source + "|" + inspect.item.id
    }

    static func isActionable(_ inspect: SessionInspectResult, overrides: [String: Bool],
                             fallback: Bool) -> Bool {
        isActionable(inspect, includeArtifacts: overrides[key(inspect)] ?? fallback)
    }

    static func partition(_ inspections: [SessionInspectResult],
                          includeArtifacts: Bool,
                          overrides: [String: Bool] = [:]) -> Partition {
        Partition(
            cleanable: inspections.filter {
                isActionable($0, overrides: overrides, fallback: includeArtifacts)
            },
            blocked: inspections.filter {
                !isActionable($0, overrides: overrides, fallback: includeArtifacts)
            })
    }

    /// `totalBytes` minus brain artifacts when the checkbox is off.
    static func reclaimableBytes(_ inspect: SessionInspectResult, includeArtifacts: Bool) -> Int64 {
        guard !includeArtifacts else { return inspect.totalBytes }
        let artifacts = inspect.files.filter { $0.kind == "brain-artifacts" }
            .reduce(Int64(0)) { $0 + $1.bytes }
        return max(0, inspect.totalBytes - artifacts)
    }

    static func totalBytes(_ inspections: [SessionInspectResult], includeArtifacts: Bool,
                           overrides: [String: Bool] = [:]) -> Int64 {
        inspections.reduce(Int64(0)) {
            $0 + reclaimableBytes($1, includeArtifacts: overrides[key($1)] ?? includeArtifacts)
        }
    }

    private static func brief(_ values: [String]) -> String {
        let head = values.prefix(3).joined(separator: "、")
        return values.count > 3 ? head + " …" : head
    }

    static func entryLines(_ inspect: SessionInspectResult, includeArtifacts: Bool,
                           changes: [String] = []) -> [String] {
        let item = inspect.item
        var lines = ["• \(SessionFormat.source(item.source)) · \(item.title)", "  \(inspect.id)"]
        if !changes.isEmpty {
            lines.append("  ⚠ 对象身份/范围已变化，请重新确认：\(changes.prefix(3).joined(separator: "、"))"
                         + (changes.count > 3 ? " …" : ""))
        }
        let freed = SessionFormat.bytes(reclaimableBytes(inspect, includeArtifacts: includeArtifacts))
        lines.append("  文件 \(inspect.files.count) 个 · 索引 \(inspect.records.count) 项 · "
                     + "预计释放 \(freed)")
        for artifact in inspect.files where artifact.kind == "brain-artifacts" {
            if includeArtifacts {
                lines.append("  关联产物 \(artifact.path)：\(artifact.fileCount ?? 0) 个文件 · "
                             + "\(SessionFormat.bytes(artifact.bytes))")
            } else {
                lines.append("  已取消勾选，关联产物将保留：\(artifact.path)")
            }
        }
        if item.source == "agy-cli" || item.source == "agy-desktop" {
            if let children = inspect.children, !children.isEmpty {
                lines.append("  原生子会话 \(children.count) 个：\(brief(children))")
            }
            if let native = inspect.native, native.available {
                if let matched = native.matched, !matched.isEmpty {
                    lines.append("  原生预检命中 \(matched.count) 个会话："
                                 + matched.joined(separator: "、"))
                    if !matched.contains(item.id) {
                        lines.append("  注意：原生预检未命中当前会话 ID")
                    }
                } else {
                    lines.append("  原生预检未报告匹配会话")
                }
            }
        }
        return lines
    }

    static func blockedReason(_ inspect: SessionInspectResult, includeArtifacts: Bool) -> String {
        if !nativeScopeOK(inspect) {
            return "原生预检失败或未命中当前会话，需重新确认"
        }
        if !includeArtifacts && inspect.item.kind == "orphan_brain" && !inspect.item.isActive {
            return "孤立产物需勾选「同时清理关联产物」"
        }
        return inspect.item.activeReason ?? inspect.blockedReason ?? "运行中或占用未知"
    }

    static func blockedLines(_ inspect: SessionInspectResult, includeArtifacts: Bool,
                             changes: [String] = []) -> [String] {
        let item = inspect.item
        var lines = ["• \(SessionFormat.source(item.source)) · \(item.title)",
                     "  \(inspect.id)"]
        if !changes.isEmpty {
            lines.append("  ⚠ 对象身份/范围已变化，请重新确认")
        }
        lines.append("  运行中、占用未知或需勾选产物："
                     + blockedReason(inspect, includeArtifacts: includeArtifacts))
        lines.append("  该项会被安全跳过，不会改动任何文件。")
        return lines
    }

    static func blockedDetailLines(_ blocked: [SessionInspectResult], includeArtifacts: Bool,
                                   limit: Int = blockedLimit,
                                   overrides: [String: Bool] = [:],
                                   changes: [String: [String]] = [:]) -> [String] {
        var lines: [String] = []
        for (index, inspect) in blocked.enumerated() {
            if index == limit {
                lines.append("… 另有 \(blocked.count - limit) 个不可清理项")
                break
            }
            lines.append(contentsOf: blockedLines(
                inspect,
                includeArtifacts: overrides[key(inspect)] ?? includeArtifacts,
                changes: changes[key(inspect)] ?? []))
        }
        return lines
    }

    static func nativeScopeLines(_ cleanable: [SessionInspectResult]) -> [String] {
        let native = cleanable.filter {
            ($0.item.source == "agy-cli" || $0.item.source == "agy-desktop")
                && $0.item.kind == "conversation" && $0.native?.available == true
        }
        guard !native.isEmpty else { return [] }
        var lines = ["── AGY 原生删除完整范围（共 \(native.count) 项）──"]
        for inspect in native {
            lines.append("\(inspect.id)："
                         + ((inspect.native?.matched ?? []).joined(separator: "、")))
        }
        return lines
    }

    static func needsScroll(_ lines: [String], limit: Int = 10) -> Bool {
        lines.count > limit
    }

    static func retryable(_ items: [SessionDeleteItemResult]) -> [SessionDeleteItemResult] {
        items.filter { $0.status == "partial" }
    }

    static func errorLines(_ errors: [String], limit: Int = errorLimit) -> [String] {
        guard !errors.isEmpty else { return [] }
        var lines = ["", "复核失败的项目："]
        lines.append(contentsOf: errors.prefix(limit))
        if errors.count > limit {
            lines.append("… 另有 \(errors.count - limit) 项复核失败")
        }
        return lines
    }

    /// Cleanable, blocked and error detail are each capped; omissions are summed.
    static func detailLines(_ inspections: [SessionInspectResult], includeArtifacts: Bool,
                            limit: Int = detailLimit,
                            overrides: [String: Bool] = [:],
                            changes: [String: [String]] = [:]) -> [String] {
        let plan = partition(inspections, includeArtifacts: includeArtifacts, overrides: overrides)
        var lines: [String] = []
        for (index, inspect) in plan.cleanable.enumerated() {
            if index == limit {
                lines.append("… 另有 \(plan.cleanable.count - limit) 项")
                break
            }
            lines.append(contentsOf: entryLines(
                inspect,
                includeArtifacts: overrides[key(inspect)] ?? includeArtifacts,
                changes: changes[key(inspect)] ?? []))
        }
        lines.append(contentsOf: blockedDetailLines(
            plan.blocked, includeArtifacts: includeArtifacts,
            overrides: overrides, changes: changes))
        if plan.cleanable.count > limit {
            lines.append(contentsOf: nativeScopeLines(plan.cleanable))
        }
        return lines
    }
}

enum SessionRefreshText {
    /// nil keeps the just-shown cleanup summary instead of replacing it.
    static func failureSummary(preserveActionLabel: Bool, error: String) -> String? {
        preserveActionLabel ? nil : "会话读取失败 · \(error)"
    }
}


struct SessionRetryRequest: Equatable {
    let source: String
    let id: String
    let identity: [String: String]
    let includeArtifacts: Bool
    let expectedNativeMatched: [String]?

    var key: String { source + "|" + id }
}

enum SessionRetryQueue {
    static func merge(_ pending: [SessionRetryRequest],
                      adding next: [SessionRetryRequest]) -> [SessionRetryRequest] {
        var merged = pending
        for request in next {
            if let index = merged.firstIndex(where: { $0.key == request.key }) {
                merged[index] = request
            } else {
                merged.append(request)
            }
        }
        return merged
    }
}
