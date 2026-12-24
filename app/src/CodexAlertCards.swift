import Cocoa

func codexStatusDot(_ color: NSColor) -> AdaptiveView {
    let dot = AdaptiveView()
    dot.radius = 3.5
    dot.fillColor = color
    dot.translatesAutoresizingMaskIntoConstraints = false
    dot.widthAnchor.constraint(equalToConstant: 7).isActive = true
    dot.heightAnchor.constraint(equalToConstant: 7).isActive = true
    return dot
}

extension CodexAlertPanel {
    func panelHeader() -> NSView {
        let icon = NSImageView(image: FerretIcon.statusBarImage())
        icon.contentTintColor = .labelColor
        icon.widthAnchor.constraint(equalToConstant: 18).isActive = true
        icon.heightAnchor.constraint(equalToConstant: 18).isActive = true
        let title = makeLabel(isExpanded ? "Codex 账号与重启" : "Codex 额度提醒", size: 15, weight: .semibold)
        var buttons: [NSView] = []
        if isExpanded {
            let refresh = makeIconButton("arrow.clockwise", tooltip: "刷新", target: self, action: #selector(reload))
            refresh.isEnabled = !coordinator.busy
            buttons.append(glassControl(refresh))
        }
        buttons.append(glassControl(makeIconButton("xmark", tooltip: "关闭", target: self, action: #selector(hide))))
        return workspaceHorizontal([icon, title, NSView(), glassGroup(buttons)], spacing: 7)
    }

    private func card(_ rows: [NSView]) -> GlassPlate {
        let plate = GlassPlate(radius: GlassRadius.card)
        pinView(vertical(rows, spacing: 6), in: plate, horizontal: 12, vertical: 12)
        return plate
    }

    func summary(_ alerts: [CodexLowAlert]) -> [NSView] {
        let formatter = DateFormatter()
        formatter.dateFormat = "M 月 d 日 HH:mm"
        return alerts.map { alert in
            let reset = alert.resetsAtEpoch.map { formatter.string(from: Date(timeIntervalSince1970: $0)) }
            let value = Self.percentText(alert.rawRemainingPercent)
            let name = makeLabel("\(alert.label) · \(alert.windowLabel)", size: 13, weight: .medium)
            let line = workspaceHorizontal([name, NSView(), BadgeView("剩余 " + value,
                                              fill: Theme.badSoft, color: Theme.bad)])
            return card([line, makeLabel((reset ?? "未知时间") + " 重置", color: Theme.mutedText)])
        }
    }

    func compactActions() -> NSView {
        return workspaceHorizontal([
            makeTintButton("本周期稍后", target: self, action: #selector(later)), NSView(),
            makeTintButton("账号与重启", target: self, action: #selector(expand), fill: Theme.accentSoft)
        ])
    }

    func details() -> [NSView] {
        var views: [NSView] = []
        if coordinator.pendingRecovery {
            let retry = makeTintButton("重试重启后台服务", target: self, action: #selector(retryDaemon))
            retry.isEnabled = !coordinator.busy
            views.append(workspaceHorizontal([BadgeView("切换待修复", fill: Theme.badSoft, color: Theme.bad),
                                              NSView(), retry]))
        }
        if coordinator.hasPaused {
            let resume = makeTintButton("重试恢复已停对话", target: self, action: #selector(retrySessions))
            resume.isEnabled = !coordinator.busy && !coordinator.pendingRecovery
            views.append(workspaceHorizontal([makeLabel("有对话尚未恢复"), NSView(), resume]))
        }
        if coordinator.quota?.magpieState.pointsToMagpie3425 == true {
            views.append(BadgeView("Magpie 接管中，实际账号可能不同。",
                                   fill: Theme.badSoft, color: Theme.bad))
        }
        var cards: [NSView] = views.isEmpty ? [] : [card(views)]
        let count = coordinator.sessions?.managedIDs.count ?? 0
        var warning = "切换将重启已打开的 Codex"
        if count > 0 { warning += "，\(count) 个受管 CLI 空闲后恢复" }
        cards.append(makeLabel(warning, color: Theme.mutedText))
        if let t3 = coordinator.sessions?.t3, coordinator.message != t3.note {
            cards.append(makeLabel(t3.note, color: t3.state == "shared" ? Theme.mutedText : Theme.menuOrange))
        }
        cards.append(accountCard())
        cards.append(terminalCard())
        return cards
    }

    static func nextLowReset(_ windows: [CodexQuotaWindow], now: Date) -> String? {
        let resets = windows.compactMap { window -> (Date, String)? in
            guard [18000, 604800].contains(window.durationSeconds),
                  (0..<10).contains(window.rawRemainingPercent) else { return nil }
            let epoch = window.resetsAtEpoch.flatMap { $0.isFinite ? Date(timeIntervalSince1970: $0) : nil }
            guard let next = epoch ?? QuotaDate.parse(window.resetsAt), next > now else { return nil }
            return (next, window.durationSeconds == 18000 ? "5h" : "7d")
        }
        guard let (next, period) = resets.min(by: { $0.0 < $1.0 }) else { return nil }
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "zh_CN")
        formatter.timeZone = .current
        formatter.dateFormat = "M/d HH:mm"
        return period + " · 下次重置 " + formatter.string(from: next)
    }

    private func accountCard() -> GlassPlate {
        var views: [NSView] = []
        let enroll = makeTintButton("登记当前账号", target: self, action: #selector(registerAccount),
                                    height: 22, inset: 8, tooltip: "登记当前账号")
        enroll.setAccessibilityLabel("登记当前账号")
        enroll.isEnabled = !coordinator.busy && !coordinator.pendingRecovery
        let add = makeTintButton("登录新账号", target: self, action: #selector(loginAccount), height: 22, inset: 8)
        add.isEnabled = enroll.isEnabled
        views.append(workspaceHorizontal([NSView(), enroll, add]))
        let accounts = coordinator.displayAccounts
        let canSwitch = !coordinator.busy && (!coordinator.needsRefresh || coordinator.deferredCount > 0)
            && !coordinator.pendingRecovery && !coordinator.hasPaused && coordinator.sessions?.accountBlocker == nil
        let now = Date()
        for account in accounts {
            let name = makeLabel(account.label, weight: .medium)
            name.toolTip = account.label
            let amounts = [18000, 604800].map { duration -> String in
                let window = account.windows.first { $0.durationSeconds == duration }
                let percent = window.map { Self.percentText($0.rawRemainingPercent) } ?? "—"
                return (duration == 18000 ? "5h " : "7d ") + percent
            }
            let quotaText = makeLabel(amounts.joined(separator: "  "), color: Theme.mutedText, monospaced: true)
            quotaText.setContentCompressionResistancePriority(.defaultHigh, for: .horizontal)
            let current = coordinator.currentID.map { $0 == account.id } ?? account.isActive
            let registered = !account.id.isEmpty && account.id != "__live__"
            let trailing: NSView
            if registered && account.requiresEnrollment {
                let button = makeTintButton("重新登录", target: self, action: #selector(reloginAccount(_:)),
                                            fill: Theme.accentSoft, label: Theme.accent, height: 22, inset: 7,
                                            tooltip: "在默认浏览器中重新登录 " + account.label)
                button.setAccessibilityLabel("重新登录 " + account.label)
                button.identifier = NSUserInterfaceItemIdentifier(account.id)
                button.isEnabled = enroll.isEnabled
                trailing = button
                let reason = account.errorCode == "invalid_auth" ? "凭据无效" : "登录已过期"
                quotaText.stringValue = (current ? "当前账号" : "") + reason
                quotaText.textColor = Theme.menuOrange
            } else if current {
                trailing = BadgeView("当前", fill: Theme.accentSoft, color: Theme.accent)
            } else if !registered {
                trailing = BadgeView("未登记")
            } else {
                let button = makeTintButton("切换", target: self, action: #selector(switchToAccount(_:)),
                                            height: 22, inset: 7)
                button.identifier = NSUserInterfaceItemIdentifier(account.id)
                button.isEnabled = canSwitch
                trailing = button
            }
            var columns: [NSView] = [name, NSView(), quotaText, trailing]
            if registered {
                let rename = makeIconButton("pencil", tooltip: "重命名 " + account.label, target: self,
                                            action: #selector(renameAccount(_:)), tint: .labelColor, size: 22)
                rename.fill = Theme.hover
                rename.identifier = NSUserInterfaceItemIdentifier(account.id)
                rename.isEnabled = !coordinator.busy && !coordinator.pendingRecovery
                columns.append(rename)
                let tip = current ? "请先切换到其他账号再删除" : "删除本地账号 " + account.label
                let remove = makeIconButton("trash", tooltip: tip, target: self,
                                            action: #selector(removeAccount(_:)), tint: Theme.menuRed, size: 22)
                remove.identifier = rename.identifier
                remove.isEnabled = rename.isEnabled && !current
                columns.append(remove)
            }
            let row = workspaceHorizontal(columns, spacing: 6)
            row.setCustomSpacing(10, after: quotaText)
            if !account.requiresEnrollment, let text = Self.nextLowReset(account.windows, now: now) {
                let hint = makeLabel(text, size: 11.5, color: Theme.menuOrange)
                hint.alignment = .right
                views.append(vertical([row, hint], spacing: 2))
            } else {
                views.append(row)
            }
        }
        if accounts.isEmpty && !coordinator.busy { views.append(makeLabel("暂无账号")) }
        return card(views)
    }

    private func terminalCard() -> GlassPlate {
        let restart = makeTintButton("重启 Codex", symbol: "arrow.clockwise", target: self,
                                     action: #selector(restartCodex), height: 24, inset: 8)
        restart.isEnabled = coordinator.canRestart && (coordinator.desktop != nil ||
            coordinator.sessions?.readyManagedSessions.isEmpty == false)
        var views: [NSView] = [
            workspaceHorizontal([makeLabel("保留当前账号", size: 13, weight: .semibold), NSView(), restart]),
            makeLabel("重启已打开的桌面端和空闲受管终端，跳过忙碌终端。", color: Theme.mutedText)
        ]
        guard let snapshot = coordinator.sessions, snapshot.herdrEnabled != false else {
            return card([views[0], makeLabel("仅重启已打开的 Codex 桌面端。", color: Theme.mutedText)])
        }
        if let summary = coordinator.parentNotifier?.notifiedSummary, !summary.isEmpty {
            let line = makeLabel(summary, color: Theme.mutedText)
            line.toolTip = summary
            views.append(line)
        }
        for item in snapshot.sessions {
            let folder = item.cwd.map { URL(fileURLWithPath: $0).lastPathComponent } ?? "—"
            let name = makeLabel("\(item.herdrAddress)  ·  \(folder)", weight: .medium)
            name.toolTip = item.cwd
            let idle = item.isIdle
            let dot = codexStatusDot(idle ? Theme.accent : Theme.bad)
            let state = BadgeView(idle ? "空闲" : item.state, color: idle ? Theme.accent : Theme.bad)
            let progress = coordinator.rows[item.herdrAddress] ?? .idle
            let text = progress == .idle && item.managedID != nil ? "可自动恢复" : progress.rawValue
            let info = makeLabel(text, color: progress == .deferred ? Theme.menuOrange :
                                 (progress == .failed ? Theme.bad : Theme.mutedText))
            var columns: [NSView] = [dot, name, NSView(), state, info]
            if let id = item.trackedID {
                let button = makeTintButton("重启", target: self, action: #selector(restartTerminal(_:)),
                                            height: 22, inset: 7)
                button.identifier = NSUserInterfaceItemIdentifier(id)
                button.toolTip = "仅重启 " + item.herdrAddress + "，保留当前账号"
                button.isEnabled = coordinator.canRestart && item.isIdle && item.managedID != nil
                columns.append(button)
            }
            views.append(workspaceHorizontal(columns, spacing: 6))
        }
        return card(views)
    }
}
