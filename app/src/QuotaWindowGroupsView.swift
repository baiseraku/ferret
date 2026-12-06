import Cocoa

struct QuotaWindowGroupsView: QuotaCardComponent {
    func hasQuota(_ payload: QuotaPayload) -> Bool {
        payload.windowGroups.contains { !$0.windows.isEmpty }
    }

    func render(_ payload: QuotaPayload, into body: UnifiedQuotaCardView, now: Date) {
        for group in payload.windowGroups where !group.windows.isEmpty {
            if let label = group.label { body.addText(label, color: Theme.mutedText, weight: .semibold) }
            let references = group.windows.map { reference($0, now: now) }
            if group.layout == .columns && group.windows.count == 2 {
                let reserve = references.contains { $0 != nil }
                let hasBar = group.windows.contains { $0.limitState != .unlimited }
                let paired = group.windows.enumerated().map { index, window in
                    column(windowViews(window, index: index, body: body, now: now, reference: references[index],
                                       reserveReferenceHeight: reserve, alignBar: hasBar))
                }
                let columns = NSStackView(views: paired)
                columns.orientation = .horizontal
                columns.alignment = .top
                columns.distribution = .fillEqually
                columns.spacing = 8
                body.addBody(columns)
                body.addBreathingRoom(after: columns)
            } else {
                for (index, window) in group.windows.enumerated() {
                    body.addGroup(windowViews(window, index: index, body: body, now: now,
                                              reference: references[index]))
                }
            }
        }
    }

    private func reference(_ window: QuotaWindow, now: Date) -> Double? {
        guard window.limitState != .unlimited else { return nil }
        return QuotaPace.referencePercent(durationSeconds: window.durationSeconds ?? window.kind.defaultDuration,
                                          resetsAt: window.resetsAt, now: now)
    }

    private func windowHead(_ window: QuotaWindow, index: Int, body: UnifiedQuotaCardView) -> NSStackView {
        let duration = QuotaFormatting.duration(window.durationSeconds ?? window.kind.defaultDuration)
        let label = window.label?.trimmingCharacters(in: .whitespacesAndNewlines)
        let title = label.flatMap { $0.isEmpty ? nil : $0 } ?? (duration == "—" ? "窗口 \(index + 1)" : duration)
        var views: [NSView] = [body.textLabel(title, size: 12, weight: .medium)]
        if window.showDuration, duration != "—", duration != title {
            views.append(body.textLabel(duration, color: Theme.mutedText))
        }
        let status = body.textLabel(window.statusText ?? statusText(window), size: 12, weight: .medium,
                                    monospaced: true)
        if !window.showDuration { status.setContentCompressionResistancePriority(.required, for: .horizontal) }
        views += [NSView(), status]
        return body.horizontal(views, spacing: window.showDuration ? 4 : 6)
    }

    private func statusText(_ window: QuotaWindow) -> String {
        switch window.limitState {
        case .unlimited: return "不限额"
        case .exhausted: return "0% · 已耗尽"
        case .limited, .unknown: return QuotaFormatting.percent(window.remainingPercent)
        }
    }

    private func windowViews(_ window: QuotaWindow, index: Int, body: UnifiedQuotaCardView, now: Date,
                             reference: Double?, reserveReferenceHeight: Bool = false,
                             alignBar: Bool = false) -> [NSView] {
        var views: [NSView] = [windowHead(window, index: index, body: body)]
        if window.limitState != .unlimited {
            let percent = window.limitState == .exhausted ? 0 : window.remainingPercent
            views.append(QuotaProgressBar(percent: percent, referencePercent: reference,
                                          reserveReferenceHeight: reserveReferenceHeight))
        } else if alignBar {
            let spacer = NSView()
            spacer.translatesAutoresizingMaskIntoConstraints = false
            spacer.heightAnchor.constraint(equalToConstant: reserveReferenceHeight ? 10 : 6).isActive = true
            views.append(spacer)
        }
        for line in QuotaCountLayout.lines(remaining: window.remainingCount, total: window.totalCount,
                                           unit: window.countUnit) {
            let label = body.textLabel(line, color: Theme.mutedText)
            label.toolTip = QuotaCountLayout.tooltip(remaining: window.remainingCount, total: window.totalCount,
                                                      unit: window.countUnit)
            views.append(label)
        }
        views += window.notes.map { body.textLabel($0, color: Theme.mutedText) }
        if let reset = QuotaFormatting.resetText(window.resetsAt, now: now) {
            views.append(body.textLabel(reset, color: Theme.mutedText))
        }
        return views
    }

    private func column(_ views: [NSView]) -> NSStackView {
        let stack = NSStackView(views: views)
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.spacing = 4
        for view in views { view.widthAnchor.constraint(equalTo: stack.widthAnchor).isActive = true }
        return stack
    }
}

enum QuotaCountLayout {
    static func tooltip(remaining: Int?, total: Int?, unit: String?) -> String? {
        guard let remaining, let total else { return nil }
        return "剩余 \(remaining) / 总量 \(total)" + suffix(unit)
    }

    static func lines(remaining: Int?, total: Int?, unit: String?, maxWidth: CGFloat = 290) -> [String] {
        guard let remaining, let total else { return [] }
        let compact = "剩余 \(remaining) / \(total)" + suffix(unit)
        let font = NSFont.systemFont(ofSize: 12)
        let width = (compact as NSString).size(withAttributes: [.font: font]).width
        if width <= maxWidth { return [compact] }
        return ["剩余 \(remaining)" + suffix(unit), "总量 \(total)" + suffix(unit)]
    }

    private static func suffix(_ unit: String?) -> String { unit.map { " \($0)" } ?? "" }
}
