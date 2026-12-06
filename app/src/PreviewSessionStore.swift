import Foundation

struct PreviewSessionStore {
    private(set) var sessions: [PreviewSession] = []
    private(set) var selectedSessionId: String?
    private var allViewActiveKey: (sessionId: String, localPath: String)?

    var totalItemCount: Int { sessions.reduce(0) { $0 + $1.items.count } }

    var displayedItems: [PreviewItem] {
        if let sid = selectedSessionId, let session = sessions.first(where: { $0.id == sid }) {
            return session.items
        }
        return sessions.flatMap(\.items)
    }

    var displayedActiveIndex: Int? {
        if let sid = selectedSessionId, let session = sessions.first(where: { $0.id == sid }) {
            guard let idx = session.activeIndex, session.items.indices.contains(idx) else {
                return session.items.isEmpty ? nil : 0
            }
            return idx
        }
        let all = sessions.flatMap(\.items)
        guard !all.isEmpty else { return nil }
        if let key = allViewActiveKey,
           let idx = all.firstIndex(where: { $0.sessionId == key.sessionId && $0.localPath == key.localPath }) {
            return idx
        }
        return 0
    }

    var activeItem: PreviewItem? {
        let current = displayedItems
        guard let index = displayedActiveIndex, current.indices.contains(index) else { return nil }
        return current[index]
    }

    static func normalizedId(_ raw: String?) -> String {
        let trimmed = raw?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        return trimmed.isEmpty ? PreviewSession.defaultId : trimmed
    }

    static func normalizedLabel(_ raw: String?, id: String) -> String? {
        let trimmed = raw?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        if !trimmed.isEmpty { return trimmed }
        return id == PreviewSession.defaultId ? PreviewSession.defaultLabel : nil
    }

    func summaries() -> [PreviewSessionSummary] {
        sessions.map {
            PreviewSessionSummary(id: $0.id, label: $0.label, count: $0.items.count,
                                  active: $0.id == selectedSessionId)
        }
    }

    func session(for id: String) -> PreviewSession? {
        sessions.first { $0.id == id }
    }

    func snapshot(sessionId: String, allSessions: Bool, visible: Bool) -> PreviewReply {
        if allSessions {
            let all = sessions.flatMap(\.items)
            let idx: Int?
            if let current = activeItem {
                idx = all.firstIndex { $0.sessionId == current.sessionId && $0.localPath == current.localPath }
            } else {
                idx = all.isEmpty ? nil : 0
            }
            return PreviewReply(
                ok: true,
                count: all.count,
                totalCount: totalItemCount,
                activeIndex: idx,
                sessions: summaries(),
                items: all,
                visible: visible
            )
        }
        let found = session(for: sessionId)
        let list = found?.items ?? []
        return PreviewReply(
            ok: true,
            count: list.count,
            totalCount: totalItemCount,
            activeIndex: found?.activeIndex,
            sessionId: sessionId,
            sessionLabel: found?.label,
            sessions: summaries(),
            items: list,
            visible: visible
        )
    }

    mutating func setItems(_ incoming: [PreviewItem], mode: PreviewMode,
                           sessionId: String = PreviewSession.defaultId, sessionLabel: String? = nil) -> [PreviewItem] {
        let sid = Self.normalizedId(sessionId)
        let resolvedLabel = Self.normalizedLabel(sessionLabel, id: sid)
        var sIdx = sessions.firstIndex { $0.id == sid }
        if sIdx == nil, !incoming.isEmpty {
            sessions.append(PreviewSession(id: sid, label: resolvedLabel ?? sid, items: [], activeIndex: nil))
            sIdx = sessions.count - 1
        }
        var stamped: [PreviewItem] = []
        if let idx = sIdx {
            if let resolvedLabel { sessions[idx].label = resolvedLabel }
            let label = sessions[idx].label
            if mode == .replace { sessions[idx].items.removeAll() }
            for raw in incoming {
                var item = raw
                item.sessionId = sid
                item.sessionLabel = label
                stamped.append(item)
                if let existing = sessions[idx].items.firstIndex(where: { $0.localPath == item.localPath }) {
                    sessions[idx].items[existing] = item
                    sessions[idx].activeIndex = existing
                } else {
                    sessions[idx].items.append(item)
                    sessions[idx].activeIndex = sessions[idx].items.count - 1
                }
            }
            if sessions[idx].items.isEmpty {
                sessions.remove(at: idx)
            } else {
                selectedSessionId = sid
                if let active = sessions[idx].activeIndex, sessions[idx].items.indices.contains(active) {
                    allViewActiveKey = (sid, sessions[idx].items[active].localPath)
                }
            }
        }
        normalizeSelection()
        return stamped
    }

    mutating func clearSession(_ sessionId: String) {
        let sid = Self.normalizedId(sessionId)
        sessions.removeAll { $0.id == sid }
        normalizeSelection()
    }

    mutating func clearAll() {
        sessions.removeAll()
        selectedSessionId = nil
        allViewActiveKey = nil
    }

    mutating func selectSession(_ sessionId: String?) -> Bool {
        if let sessionId {
            guard sessions.contains(where: { $0.id == sessionId }) else { return false }
            selectedSessionId = sessionId
            return true
        }
        if let current = activeItem, let sid = current.sessionId {
            allViewActiveKey = (sid, current.localPath)
        }
        selectedSessionId = sessions.count > 1 ? nil : sessions.first?.id
        return true
    }

    mutating func selectDisplayed(_ index: Int) -> Bool {
        guard let loc = locate(index) else { return false }
        sessions[loc.sessionIdx].activeIndex = loc.itemIdx
        let item = sessions[loc.sessionIdx].items[loc.itemIdx]
        allViewActiveKey = (sessions[loc.sessionIdx].id, item.localPath)
        return true
    }

    mutating func removeDisplayed(_ index: Int) -> Bool {
        guard let loc = locate(index) else { return false }
        sessions[loc.sessionIdx].items.remove(at: loc.itemIdx)
        if sessions[loc.sessionIdx].items.isEmpty {
            sessions.remove(at: loc.sessionIdx)
        } else if let current = sessions[loc.sessionIdx].activeIndex {
            if loc.itemIdx < current { sessions[loc.sessionIdx].activeIndex = current - 1 }
            else if loc.itemIdx == current {
                sessions[loc.sessionIdx].activeIndex = min(current, sessions[loc.sessionIdx].items.count - 1)
            }
        }
        normalizeSelection()
        return true
    }

    private func locate(_ index: Int) -> (sessionIdx: Int, itemIdx: Int)? {
        if let sid = selectedSessionId, let sIdx = sessions.firstIndex(where: { $0.id == sid }) {
            guard sessions[sIdx].items.indices.contains(index) else { return nil }
            return (sIdx, index)
        }
        var offset = 0
        for sIdx in sessions.indices {
            let count = sessions[sIdx].items.count
            if index < offset + count { return (sIdx, index - offset) }
            offset += count
        }
        return nil
    }

    private mutating func normalizeSelection() {
        if sessions.isEmpty {
            selectedSessionId = nil
            allViewActiveKey = nil
        } else if sessions.count == 1 {
            selectedSessionId = sessions[0].id
        } else if let sid = selectedSessionId, !sessions.contains(where: { $0.id == sid }) {
            selectedSessionId = sessions[0].id
        }
    }
}
