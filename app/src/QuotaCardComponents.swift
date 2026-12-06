import Cocoa

enum QuotaCardComponents {
    static let standard: [QuotaCardComponent] = [
        QuotaBalancesView(), QuotaSubscriptionView(), QuotaNoticesView(), QuotaWindowGroupsView(),
    ]
}

protocol QuotaCardComponent {
    func hasQuota(_ payload: QuotaPayload) -> Bool
    func render(_ payload: QuotaPayload, into body: UnifiedQuotaCardView, now: Date)
}

extension QuotaCardComponent {
    func hasQuota(_ payload: QuotaPayload) -> Bool { false }
}

struct QuotaBalancesView: QuotaCardComponent {
    func hasQuota(_ payload: QuotaPayload) -> Bool { !payload.balances.isEmpty }

    func render(_ payload: QuotaPayload, into body: UnifiedQuotaCardView, now: Date) {
        for balance in payload.balances {
            // 醒目大号等宽金额：账户可用余额是这张卡唯一的主数字。
            let amount = body.textLabel(QuotaFormatting.amount(currency: balance.currency, raw: balance.total),
                                   size: 17, weight: .semibold)
            amount.font = .monospacedSystemFont(ofSize: 17, weight: .semibold)
            amount.setContentCompressionResistancePriority(.defaultHigh, for: .horizontal)
            body.addBody(amount)
            let metrics = balance.details.map { metric($0.label, $0.value, body: body) }
            if !metrics.isEmpty { body.addBody(body.makeStrip(metricRow(metrics, body: body), vertical: 4)) }
        }
    }

    private func metric(_ name: String, _ value: String, body: UnifiedQuotaCardView) -> NSView {
        body.horizontal([body.textLabel(name, color: Theme.mutedText),
                    body.textLabel(value, weight: .medium, monospaced: true)], spacing: 5)
    }

    private func metricRow(_ metrics: [NSView], body: UnifiedQuotaCardView) -> NSStackView {
        var views: [NSView] = []
        for (index, metric) in metrics.enumerated() {
            if index > 0 {
                let rule = AdaptiveView()
                rule.fillColor = Theme.border
                rule.applyColors()
                rule.translatesAutoresizingMaskIntoConstraints = false
                rule.widthAnchor.constraint(equalToConstant: 1).isActive = true
                rule.heightAnchor.constraint(equalToConstant: 12).isActive = true
                views.append(rule)
            }
            views.append(metric)
        }
        return body.horizontal(views, spacing: 10)
    }
}

struct QuotaSubscriptionView: QuotaCardComponent {
    func render(_ payload: QuotaPayload, into body: UnifiedQuotaCardView, now: Date) {
        guard let subscription = payload.subscription else { return }
        let dates = QuotaFormatting.subscriptionLines(subscription, now: now)
        guard !dates.isEmpty else { return }
        let lines = NSStackView(views: dates.map { body.textLabel($0, color: Theme.mutedText) })
        lines.orientation = .vertical
        lines.alignment = .leading
        lines.spacing = 2
        let row = body.horizontal([makeSymbolView("calendar"), lines], spacing: 6)
        let strip = body.makeStrip(row)
        strip.toolTip = dates.joined(separator: " · ")
        body.addBody(strip)
    }
}

struct QuotaNoticesView: QuotaCardComponent {
    func render(_ payload: QuotaPayload, into body: UnifiedQuotaCardView, now: Date) {
        for notice in payload.notices {
            switch notice.tone {
            case .normal: body.addText(notice.text, color: .labelColor)
            case .muted: body.addText(notice.text)
            case .warning: body.addText(notice.text, color: Theme.menuOrange, weight: .medium)
            }
        }
    }
}
