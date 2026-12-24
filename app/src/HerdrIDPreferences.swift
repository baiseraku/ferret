import Cocoa

struct HerdrActiveConversation: Decodable, Equatable {
    let id: Int
    let address: String
    let title: String
    let cwd: String
    let state: String
    let status: String
    let keep: Bool
    let createdMs: Int?
    let lastSeenAt: Double?
}

struct HerdrResetSummary: Decodable, Equatable {
    let at: Double?
    let previousNextId: Int
    let previousAddress: String
    let newNextId: Int
    let newAddress: String
    let skippedCount: Int?
    let safeRunway: Int?
    let restarted: Bool?
    let raced: Bool?
    let message: String?
}

struct HerdrIDStatus: Decodable, Equatable {
    let available: Bool
    let coreOnline: Bool
    let currentNextId: Int?
    let currentAddress: String?
    let suggestedNextId: Int?
    let suggestedAddress: String?
    let nextOccupiedId: Int?
    let nextOccupiedAddress: String?
    let safeRunway: Int?
    let upcomingCollisionId: Int?
    let upcomingCollisionAddress: String?
    let upcomingCollisionDistance: Int?
    let activeCount: Int
    let workingCount: Int
    let unkeptCount: Int
    let occupiedCount: Int
    let active: [HerdrActiveConversation]
    let lastReset: HerdrResetSummary?
    let canReset: Bool
    let statePath: String?
    let reset: HerdrResetSummary?
}

final class HerdrIDPreferences: NSStackView {
    var loadStatus: (@escaping (Result<HerdrIDStatus, Error>) -> Void) -> Void = HerdrIDPreferences.defaultLoad
    var performReset: (Bool, @escaping (Result<HerdrIDStatus, Error>) -> Void) -> Void = HerdrIDPreferences.defaultReset

    private(set) var currentStatus: HerdrIDStatus?
    private(set) var busy = false
    private var generation = 0
    private let feedback = makeLabel("", color: Theme.mutedText, truncating: .byTruncatingTail)
    private lazy var resetButton = makeTintButton("重置编号", symbol: "arrow.counterclockwise",
                                                  target: self, action: #selector(resetTapped),
                                                  fill: Theme.accentSoft)

    init() {
        super.init(frame: .zero)
        orientation = .vertical
        alignment = .leading
        spacing = 10
        feedback.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        render(status: nil, note: "正在读取 Herdr 编号状态…")
    }

    required init(coder: NSCoder) { fatalError() }

    private static func defaultLoad(_ done: @escaping (Result<HerdrIDStatus, Error>) -> Void) {
        send(request: ["herdrIds": ["action": "status"]], timeout: 10, completion: done)
    }

    private static func defaultReset(_ confirmStop: Bool,
                                     _ done: @escaping (Result<HerdrIDStatus, Error>) -> Void) {
        send(request: ["herdrIds": ["action": "reset", "confirmStop": confirmStop]],
             timeout: 30, completion: done)
    }

    private static func send(request: [String: Any], timeout: TimeInterval,
                             completion: @escaping (Result<HerdrIDStatus, Error>) -> Void) {
        DispatchQueue.global(qos: .userInitiated).async {
            do {
                let body = try JSONSerialization.data(withJSONObject: request)
                let reply = try HelperBridge.run(body, timeout: timeout)
                let decoded = try JSONDecoder().decode(HerdrIDStatus.self, from: reply)
                DispatchQueue.main.async { completion(.success(decoded)) }
            } catch {
                DispatchQueue.main.async { completion(.failure(error)) }
            }
        }
    }

    private func append(_ view: NSView) {
        addArrangedSubview(view)
        view.widthAnchor.constraint(equalTo: widthAnchor).isActive = true
    }

    func refresh() {
        guard !busy else { return }
        busy = true
        generation += 1
        let token = generation
        render(status: currentStatus, note: "正在读取 Herdr 编号状态…")
        loadStatus { [weak self] result in
            guard let self, self.generation == token else { return }
            self.busy = false
            switch result {
            case .success(let status):
                self.render(status: status, note: "")
            case .failure(let error):
                self.render(status: self.currentStatus, note: Self.errorMessage(error))
            }
        }
    }

    func render(status: HerdrIDStatus?, note: String = "") {
        currentStatus = status
        arrangedSubviews.forEach { $0.removeFromSuperview() }
        append(summaryCard(status))
        append(activeCard(status))
        feedback.stringValue = note
        feedback.toolTip = note
        feedback.isHidden = note.isEmpty
        if !note.isEmpty { append(feedback) }
    }

    private func summaryCard(_ status: HerdrIDStatus?) -> NSView {
        let plate = GlassPlate(radius: 12, fill: Theme.sheetRowBG, stroke: Theme.sheetRowBorder)
        plate.identifier = NSUserInterfaceItemIdentifier("herdr-id-summary")

        let title = makeLabel("Herdr 对话编号", size: 14, weight: .semibold)
        let badge = stateBadge(status)
        resetButton.identifier = NSUserInterfaceItemIdentifier("herdr-id-reset-button")
        resetButton.title = busy ? "重置中…" : "重置编号"
        resetButton.isEnabled = !busy && (status?.canReset == true)
        resetButton.setAccessibilityLabel("重置 Herdr 对话编号")

        let header = workspaceHorizontal([title, badge, NSView(), resetButton], spacing: 8)
        let body = NSStackView(views: [header])
        body.orientation = .vertical
        body.alignment = .leading
        body.spacing = 8
        header.widthAnchor.constraint(equalTo: body.widthAnchor).isActive = true

        guard let status else {
            body.addArrangedSubview(makeLabel("正在同步状态与活跃对话…", color: Theme.mutedText))
            pinView(body, in: plate, horizontal: 14, vertical: 14)
            return plate
        }
        guard status.available, let currentAddr = status.currentAddress,
              let currentId = status.currentNextId,
              let targetAddr = status.suggestedAddress,
              let targetId = status.suggestedNextId else {
            body.addArrangedSubview(makeLabel("未检测到 Herdr 状态文件（terminals.json）。", color: Theme.mutedText))
            pinView(body, in: plate, horizontal: 14, vertical: 14)
            return plate
        }

        let currentRow = infoRow("下一个编号", "\(currentAddr) (#\(currentId))", mono: true)
        let targetRow = infoRow("重置目标", "\(targetAddr) (#\(targetId))", mono: true)
        body.addArrangedSubview(currentRow)
        body.addArrangedSubview(targetRow)

        let runwayText: String
        if let runway = status.safeRunway, let nextAddr = status.nextOccupiedAddress {
            runwayText = "自动跳过 \(status.occupiedCount) 个活跃/已占用编号 · 距下次可能重复（\(nextAddr)）还有 \(runway) 个"
        } else {
            runwayText = "自动跳过 \(status.occupiedCount) 个活跃/已占用编号 · 当前无后续冲突"
        }
        let hint = NSTextField(wrappingLabelWithString: runwayText)
        hint.font = .systemFont(ofSize: 12)
        hint.textColor = Theme.mutedText
        body.addArrangedSubview(hint)
        hint.widthAnchor.constraint(equalTo: body.widthAnchor).isActive = true

        if let dist = status.upcomingCollisionDistance, let collAddr = status.upcomingCollisionAddress, dist <= 32 {
            let warn = NSTextField(wrappingLabelWithString:
                "注意：距离当前活跃或已占用编号 \(collAddr) 仅剩 \(dist) 个，建议尽快重置跳过。")
            warn.font = .systemFont(ofSize: 12, weight: .medium)
            warn.textColor = Theme.barAmber
            body.addArrangedSubview(warn)
            warn.widthAnchor.constraint(equalTo: body.widthAnchor).isActive = true
        }

        if let last = status.lastReset {
            let note = "上次重置：\(last.previousAddress) → \(last.newAddress)"
                + (last.skippedCount.map { " · 跳过 \($0) 个" } ?? "")
            let label = makeLabel(note, size: 11, color: .secondaryLabelColor, truncating: .byTruncatingTail)
            label.toolTip = note
            body.addArrangedSubview(label)
        }

        pinView(body, in: plate, horizontal: 14, vertical: 14)
        return plate
    }

    private func activeCard(_ status: HerdrIDStatus?) -> NSView {
        let plate = GlassPlate(radius: 12, fill: Theme.sheetRowBG, stroke: Theme.sheetRowBorder)
        plate.identifier = NSUserInterfaceItemIdentifier("herdr-id-active")

        let count = status?.active.count ?? 0
        let title = makeLabel("已记录活跃对话 · \(count) 个", size: 13, weight: .semibold)
        let sub = NSTextField(wrappingLabelWithString: "每次刷新与重置时自动同步到 Ferret，并在重置编号时自动跳过这些编号。")
        sub.font = .systemFont(ofSize: 12)
        sub.textColor = Theme.mutedText

        let body = NSStackView(views: [title, sub])
        body.orientation = .vertical
        body.alignment = .leading
        body.spacing = 6
        sub.widthAnchor.constraint(equalTo: body.widthAnchor).isActive = true

        guard let status, status.available else {
            pinView(body, in: plate, horizontal: 14, vertical: 12)
            return plate
        }
        if status.active.isEmpty {
            body.addArrangedSubview(makeLabel("当前无活跃对话，重置后将从 t1 开始。", color: Theme.mutedText))
            pinView(body, in: plate, horizontal: 14, vertical: 12)
            return plate
        }

        let items = status.active.prefix(24)
        for item in items {
            let row = activeRow(item)
            body.addArrangedSubview(row)
            row.widthAnchor.constraint(equalTo: body.widthAnchor).isActive = true
        }
        if status.active.count > items.count {
            body.addArrangedSubview(makeLabel("另有 \(status.active.count - items.count) 个已记录编号，重置时同样自动跳过。",
                                             size: 11, color: .secondaryLabelColor))
        }
        pinView(body, in: plate, horizontal: 14, vertical: 12)
        return plate
    }

    private func activeRow(_ item: HerdrActiveConversation) -> NSView {
        let addr = makeLabel(item.address, size: 11, weight: .medium, color: Theme.accent)
        addr.font = .monospacedSystemFont(ofSize: 11, weight: .medium)
        addr.setContentHuggingPriority(.required, for: .horizontal)
        addr.setContentCompressionResistancePriority(.required, for: .horizontal)

        let chip = GlassSurface(radius: 6, clear: true)
        pinView(addr, in: chip.body, horizontal: 6, vertical: 2)

        let title = makeLabel(item.title, size: 12, truncating: .byTruncatingTail)
        title.toolTip = item.cwd.isEmpty ? item.title : "\(item.title)\n\(item.cwd)"
        title.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)

        let tag = Self.statusTag(item)
        let state = makeLabel(tag, size: 11, color: item.status == "blocked" ? Theme.barAmber : .secondaryLabelColor)
        state.setContentHuggingPriority(.required, for: .horizontal)
        state.setContentCompressionResistancePriority(.required, for: .horizontal)
        return workspaceHorizontal([chip, title, NSView(), state], spacing: 8)
    }

    private func infoRow(_ key: String, _ value: String, mono: Bool) -> NSView {
        let k = makeLabel(key, size: 12, color: Theme.mutedText)
        k.setContentHuggingPriority(.required, for: .horizontal)
        let v = makeLabel(value, size: 12, weight: .medium)
        if mono { v.font = .monospacedSystemFont(ofSize: 12, weight: .medium) }
        return workspaceHorizontal([k, v], spacing: 8)
    }

    private func stateBadge(_ status: HerdrIDStatus?) -> NSView {
        let text: String
        let color: NSColor
        if let status {
            if !status.available {
                text = "未检测到状态"
                color = .secondaryLabelColor
            } else if status.coreOnline {
                text = "Core 在线"
                color = Theme.menuGreen
            } else {
                text = "Core 离线"
                color = .secondaryLabelColor
            }
        } else {
            text = "读取中"
            color = .secondaryLabelColor
        }
        let label = makeLabel(text, size: 11, weight: .medium, color: color)
        let pill = GlassSurface(radius: 8, clear: true)
        pinView(label, in: pill.body, horizontal: 7, vertical: 2)
        return pill
    }

    private static func statusTag(_ item: HerdrActiveConversation) -> String {
        if item.state != "live" { return "已记录" }
        var parts: [String] = []
        switch item.status {
        case "working": parts.append("运行中")
        case "blocked": parts.append("等待处理")
        case "done", "idle": parts.append("空闲")
        default: parts.append("在线")
        }
        if item.keep { parts.append("已保活") }
        return parts.joined(separator: " · ")
    }

    private static func errorMessage(_ error: Error) -> String {
        if let failure = error as? HelperBridge.Failure { return failure.message }
        return error.localizedDescription
    }

    @objc private func resetTapped() {
        guard !busy, let status = currentStatus, status.available, status.canReset,
              let targetAddr = status.suggestedAddress,
              let currentAddr = status.currentAddress else { return }
        guard let window else {
            executeReset(confirmStop: status.coreOnline)
            return
        }
        let alert = NSAlert()
        alert.messageText = "重置 Herdr 对话编号为 \(targetAddr)？"
        if status.coreOnline {
            var details = "当前下一个编号：\(currentAddr) → \(targetAddr)\n"
                + "将自动跳过 \(status.occupiedCount) 个活跃/已占用编号。\n\n"
                + "Herdr Core 当前在线，重置会先停止再重启 Core：已保活（keep）终端会尝试恢复；未保活终端或运行中的任务会被中断。"
            if status.workingCount > 0 || status.unkeptCount > 0 {
                details += "\n（运行中/待处理：\(status.workingCount) 个，未保活：\(status.unkeptCount) 个）"
            }
            alert.informativeText = details
            alert.addButton(withTitle: "停止 Core 并重置")
        } else {
            alert.informativeText = "当前下一个编号：\(currentAddr) → \(targetAddr)\n"
                + "Herdr Core 当前离线，仅更新编号计数器并自动跳过已占用编号，不会中断任何进程。"
            alert.addButton(withTitle: "重置编号")
        }
        alert.addButton(withTitle: "取消")
        alert.beginSheetModal(for: window) { [weak self] response in
            if response == .alertFirstButtonReturn {
                self?.executeReset(confirmStop: status.coreOnline)
            }
        }
    }

    func executeReset(confirmStop: Bool) {
        guard !busy else { return }
        busy = true
        generation += 1
        let token = generation
        render(status: currentStatus, note: confirmStop ? "正在停止 Core 并重置编号…" : "正在重置编号…")
        performReset(confirmStop) { [weak self] result in
            guard let self, self.generation == token else { return }
            self.busy = false
            switch result {
            case .success(let updated):
                let note = updated.reset?.message ?? "编号已更新"
                self.render(status: updated, note: note)
            case .failure(let error):
                self.render(status: self.currentStatus, note: Self.errorMessage(error))
            }
        }
    }
}
