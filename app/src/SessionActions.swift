import Cocoa

extension AppDelegate {
    // MARK: 列表

    @objc func refreshSessionTab() {
        refreshSessionTab(preserveActionLabel: false)
    }

    func refreshSessionTab(preserveActionLabel: Bool = false) {
        guard !sessionBusy, let view = sessionView else { return }
        sessionBusy = true
        view.updateControls(self)
        if !preserveActionLabel {
            actionLabel.stringValue = "正在读取本机会话…"
            actionLabel.toolTip = nil
        }
        let request = UUID()
        sessionListRequest = request
        sessionClient.list { [weak self] result in
            guard let self, self.sessionListRequest == request else { return }
            self.sessionBusy = false
            switch result {
            case .success(let payload):
                self.sessionItems = payload.items
                view.reload(payload.items)
                let errors = payload.sources.compactMap { source in
                    source.error.map { "\(SessionFormat.source(source.source))：\($0)" }
                }
                if !preserveActionLabel {
                    self.actionLabel.stringValue = SessionFormat.summary(payload.items)
                    self.actionLabel.toolTip = errors.isEmpty ? nil : errors.joined(separator: "\n")
                }
                if !errors.isEmpty {
                    self.appendFeedback(errors.joined(separator: "\n"), title: "会话来源部分不可用")
                }
            case .failure(let error):
                self.sessionItems = []
                view.reload([], error: error.localizedDescription)
                if let summary = SessionRefreshText.failureSummary(
                    preserveActionLabel: preserveActionLabel,
                    error: error.localizedDescription) {
                    self.actionLabel.stringValue = summary
                    self.actionLabel.toolTip = error.localizedDescription
                }
                self.appendFeedback("自动刷新失败：\(error.localizedDescription)",
                                    title: "会话读取失败")
            }
            self.runPendingSessionRetry()
        }
    }

    @objc func onSessionFilterChanged() {
        sessionView?.applyFilters()
        sessionView?.updateControls(self)
    }

    @objc func onSessionArtifactsChanged() {
        sessionView?.applyFilters()
        sessionView?.updateControls(self)
    }

    @objc func onSessionSelectCleanable() {
        sessionView?.selectCleanable()
    }

    @objc func onSessionReveal(_ sender: NSButton) {
        guard let item = sessionButtonItem(sender) else { return }
        let url = URL(fileURLWithPath: item.path.isEmpty ? item.cwd : item.path)
        NSWorkspace.shared.activateFileViewerSelecting([url])
    }

    @objc func onSessionDeleteSelected() {
        guard let view = sessionView else { return }
        let items = view.selectedItems()
        guard !items.isEmpty else {
            reportSessionFeedback("没有勾选可清理的会话")
            return
        }
        confirmSessionDeletion(items)
    }

    // MARK: 详情

    @objc func onSessionInspect(_ sender: NSButton) {
        guard let item = sessionButtonItem(sender), !sessionBusy, window.attachedSheet == nil else {
            return
        }
        sessionBusy = true
        sessionView?.updateControls(self)
        actionLabel.stringValue = "正在读取会话详情…"
        sessionClient.inspect(source: item.source, id: item.id) { [weak self] result in
            guard let self else { return }
            self.sessionBusy = false
            self.sessionView?.updateControls(self)
            switch result {
            case .success(let inspect):
                self.actionLabel.stringValue = "会话详情：\(item.title)"
                self.presentSessionDetail(inspect)
            case .failure(let error):
                self.reportSessionFeedback("读取会话详情失败", notes: [error.localizedDescription])
            }
        }
    }

    @objc func onSessionDelete(_ sender: NSButton) {
        guard let item = sessionButtonItem(sender) else { return }
        confirmSessionDeletion([item])
    }

    private func presentSessionDetail(_ inspect: SessionInspectResult) {
        guard window.attachedSheet == nil else { return }
        let artifacts = sessionView?.artifactsIncluded ?? true
        let controller = SessionDetailController(inspect: inspect,
                                                 includeArtifacts: artifacts) { [weak self] in
            self?.confirmSessionDeletion([inspect.item])
        }
        sessionDetail = controller
        guard let sheet = controller.window else { return }
        window.beginSheet(sheet) { [weak self] _ in
            self?.sessionDetail = nil
        }
    }

    // MARK: 清理

    private func confirmSessionDeletion(_ items: [SessionItem]) {
        guard !items.isEmpty else { return }
        let unique = Dictionary(items.map { (SessionFilter.key($0), $0) },
                                uniquingKeysWith: { first, _ in first }).values
            .sorted { ($0.updatedAt ?? 0) > ($1.updatedAt ?? 0) }
        inspectAndConfirm(unique.map { (source: $0.source, id: $0.id) })
    }

    private func inspectAndConfirm(_ targets: [(source: String, id: String)]) {
        guard !targets.isEmpty, !sessionBusy, window.attachedSheet == nil else { return }
        sessionBusy = true
        sessionView?.updateControls(self)
        actionLabel.stringValue = "正在实时复核清理范围…"
        let client = sessionClient
        let artifacts = sessionView?.artifactsIncluded ?? true
        client.perform({
            var inspections: [SessionInspectResult] = []
            var errors: [String] = []
            for target in targets {
                do {
                    inspections.append(try client.run(SessionInspectResult.self,
                                                      ["inspect", "--source", target.source,
                                                       "--id", target.id], timeout: 90))
                } catch {
                    errors.append("\(SessionFormat.source(target.source)) "
                                  + "\(target.id.prefix(8))：" + error.localizedDescription)
                }
            }
            return (inspections, errors)
        }) { [weak self] result in
            guard let self else { return }
            self.sessionBusy = false
            self.sessionView?.updateControls(self)
            switch result {
            case .failure(let error):
                self.reportSessionFeedback("复核清理范围失败", notes: [error.localizedDescription])
            case .success(let (inspections, errors)):
                if inspections.isEmpty {
                    self.reportNothingCleanable([], errors: errors, artifacts: artifacts)
                    return
                }
                self.confirmInspectedSessions(inspections, artifacts: artifacts, errors: errors)
            }
        }
    }

    func confirmInspectedSessions(_ inspections: [SessionInspectResult],
                                  artifacts: Bool, errors: [String],
                                  includeOverrides: [String: Bool] = [:],
                                  identityChanges: [String: [String]] = [:]) {
        let plan = SessionDeletionPlan.partition(
            inspections, includeArtifacts: artifacts, overrides: includeOverrides)
        guard !plan.cleanable.isEmpty else {
            reportNothingCleanable(plan.blocked, errors: errors, artifacts: artifacts,
                                   includeOverrides: includeOverrides,
                                   identityChanges: identityChanges)
            return
        }
        var lines = SessionDeletionPlan.detailLines(
            inspections, includeArtifacts: artifacts, overrides: includeOverrides,
            changes: identityChanges)
        let total = SessionDeletionPlan.totalBytes(
            plan.cleanable, includeArtifacts: artifacts, overrides: includeOverrides)
        lines.insert("合计可释放 \(SessionFormat.bytes(total))", at: 0)
        if identityChanges.values.contains(where: { !$0.isEmpty }) {
            lines.insert("⚠ 检测到对象身份/范围变化，请重新确认。", at: 0)
        }
        if !artifacts || includeOverrides.values.contains(false) {
            lines.insert("已取消勾选「同时清理关联产物」，相关关联产物将保留。", at: 1)
        }
        lines.append(contentsOf: SessionDeletionPlan.errorLines(errors))
        lines.append("")
        lines.append("此操作不可撤销，不会触及云端、SSH 端、APFS 快照或 Time Machine 备份。")
        lines.append("共享附件、thread_id 为空的日志与保留说明会在结果中逐项列出。")
        let requests = plan.cleanable.map { inspect in
            SessionDeleteRequest(
                source: inspect.item.source, id: inspect.item.id,
                identity: inspect.identity,
                includeArtifacts: includeOverrides[SessionDeletionPlan.key(inspect)] ?? artifacts,
                expectedNativeMatched: inspect.native?.matched)
        }
        let alert = NSAlert()
        alert.alertStyle = .critical
        alert.messageText = "彻底清理 \(requests.count) 个本机会话"
        SessionAlertPresenter.configure(
            alert, summary: "确认明细如下，可滚动查看完整内容。", lines: lines)
        let proceed = alert.addButton(withTitle: "彻底清理")
        proceed.hasDestructiveAction = true
        proceed.keyEquivalent = ""
        let cancel = alert.addButton(withTitle: "取消")
        cancel.keyEquivalent = "\u{1b}"
        alert.beginSheetModal(for: window) { [weak self] response in
            guard let self else { return }
            if response == .alertFirstButtonReturn {
                self.performSessionDeletion(requests, artifacts: artifacts)
            } else {
                self.sessionBusy = false
                self.sessionView?.updateControls(self)
                self.reportSessionFeedback("已取消清理")
            }
        }
    }

    func reportNothingCleanable(_ blocked: [SessionInspectResult], errors: [String],
                                artifacts: Bool,
                                includeOverrides: [String: Bool] = [:],
                                identityChanges: [String: [String]] = [:]) {
        var lines = SessionDeletionPlan.blockedDetailLines(
            blocked, includeArtifacts: artifacts, overrides: includeOverrides,
            changes: identityChanges)
        lines.append(contentsOf: SessionDeletionPlan.errorLines(errors))
        let summary = "所选会话都在运行中、占用未知或需勾选关联产物，未改动任何文件。"
        sessionBusy = false
        sessionView?.updateControls(self)
        let feedback = lines.count > 6
            ? Array(lines.prefix(6)) + ["… 另有 \(lines.count - 6) 行明细"] : lines
        reportSessionFeedback("没有可清理的会话",
                              notes: feedback.isEmpty ? [summary] : feedback)
        let alert = NSAlert()
        alert.alertStyle = .informational
        alert.messageText = "没有可清理的会话"
        SessionAlertPresenter.configure(alert, summary: summary, lines: lines)
        alert.addButton(withTitle: "知道了")
        if window.attachedSheet == nil {
            alert.beginSheetModal(for: window) { _ in }
        }
    }

    private func performSessionDeletion(_ requests: [SessionDeleteRequest], artifacts: Bool) {
        guard !sessionBusy else { return }
        sessionBusy = true
        sessionView?.updateControls(self)
        actionLabel.stringValue = "正在清理 \(requests.count) 个会话…"
        sessionClient.delete(requests, includeArtifacts: artifacts) { [weak self] result in
            guard let self else { return }
            self.sessionBusy = false
            self.sessionView?.updateControls(self)
            switch result {
            case .failure(let error):
                self.refreshSessionTab(preserveActionLabel: true)
                self.reportSessionFeedback("清理会话失败", notes: [error.localizedDescription])
            case .success(let batch):
                self.sessionView?.pruneSelection(batch.items)
                self.presentSessionResult(batch, requests: requests)
                self.refreshSessionTab(preserveActionLabel: true)
            }
        }
    }

    private func presentSessionResult(_ batch: SessionDeleteBatchResult,
                                      requests: [SessionDeleteRequest]) {
        let summary = batch.summary
        let message = "已清理 \(summary.deleted) · 部分残留 \(summary.partial) · "
            + "阻止 \(summary.blocked) · 失败 \(summary.failed) · "
            + "释放 \(SessionFormat.bytes(summary.freedBytes))"
        var notes: [String] = []
        for item in batch.items where item.status != "deleted" {
            var line = "\(SessionFormat.source(item.source)) \(item.id.prefix(8))：\(item.label)"
            if let error = item.error, !error.isEmpty { line += " — " + error }
            if let residual = item.residuals.first {
                line += " — \(residual.reason)"
            }
            notes.append(line)
        }
        for item in batch.items where item.status == "deleted" && !item.prunedRecords.isEmpty {
            notes.append("\(SessionFormat.source(item.source)) \(item.id.prefix(8))："
                         + "清理索引 \(item.prunedRecords.count) 项")
        }
        let retryItems = SessionDeletionPlan.retryable(batch.items)
        let retry = retryRequests(for: retryItems, from: requests)
        let shown = notes.count > 6
            ? Array(notes.prefix(6)) + ["… 另有 \(notes.count - 6) 项结果未展开"] : notes
        reportSessionFeedback(message, notes: shown,
                              title: summary.failed > 0 ? "会话清理结果" : nil)
        guard summary.partial + summary.blocked + summary.failed > 0 else { return }
        let alert = NSAlert()
        alert.alertStyle = summary.failed > 0 ? .critical : .warning
        alert.messageText = "部分会话未能彻底清理"
        SessionAlertPresenter.configure(alert, summary: message, lines: shown)
        alert.addButton(withTitle: "知道了")
        if !retry.isEmpty {
            alert.addButton(withTitle: "重试残留")
        }
        if window.attachedSheet == nil {
            alert.beginSheetModal(for: window) { [weak self] response in
                guard let self, !retry.isEmpty,
                      response == .alertSecondButtonReturn else { return }
                DispatchQueue.main.async { self.queueSessionRetry(retry) }
            }
        }
    }

    // MARK: 辅助

    private func sessionButtonItem(_ sender: NSButton) -> SessionItem? {
        guard let key = sender.identifier?.rawValue else { return nil }
        return sessionView?.item(for: key)
    }

    func reportSessionFeedback(_ message: String, notes: [String?] = [], title: String? = nil) {
        let details = notes.compactMap { $0 }.filter { !$0.isEmpty }
        actionLabel.stringValue = message
        actionLabel.toolTip = details.isEmpty ? nil : ([message] + details).joined(separator: "\n")
        appendFeedback(([message] + details).joined(separator: "\n"), title: title ?? "会话管理")
    }
}
