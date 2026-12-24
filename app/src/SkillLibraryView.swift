import Cocoa

final class SkillLibraryView: NSStackView {
    private let store = FerretSkills()
    private let feedback = makeLabel("", color: Theme.mutedText)
    private lazy var install = makeTintButton("安装缺失项", symbol: "plus", target: self,
                                             action: #selector(addMissing), fill: Theme.accentSoft)
    private lazy var folder = makeTintButton("打开目录", symbol: "folder", target: self,
                                            action: #selector(openFolder), fill: .clear)

    init() {
        super.init(frame: .zero)
        orientation = .vertical
        alignment = .leading
        spacing = 8
    }

    required init(coder: NSCoder) { fatalError() }

    private func append(_ view: NSView) {
        addArrangedSubview(view)
        view.widthAnchor.constraint(equalTo: widthAnchor).isActive = true
    }

    func refresh(_ note: String = "") {
        arrangedSubviews.forEach { $0.removeFromSuperview() }
        let entries = FerretSkill.globalSkills.map { ($0, store.state($0)) }
        let count = entries.filter { $0.1 == .current || $0.1 == .different }.count
        let summary = makeLabel("全局技能 · 已安装 \(count) / \(entries.count)", size: 13, weight: .semibold)
        install.isEnabled = entries.contains { !$0.0.collaboration && $0.1 == .missing }
        for skill in FerretSkill.allCases where skill.mirrorOnly || skill.preview {
            append(card(skill, store.state(skill)))
        }
        append(workspaceHorizontal([summary, NSView(), folder, install]))
        feedback.stringValue = note.isEmpty ? "预览技能随 MCP 开关，协作技能随模式切换，重开会话后生效。" : note
        feedback.toolTip = feedback.stringValue
        append(feedback)
        for (skill, state) in entries { append(card(skill, state)) }
    }

    private func card(_ skill: FerretSkill, _ state: FerretSkills.State) -> NSView {
        let plate = GlassPlate(radius: 12, fill: Theme.sheetRowBG, stroke: Theme.sheetRowBorder)
        plate.identifier = NSUserInterfaceItemIdentifier(skill.id)
        let icon = NSImageView(image: NSImage(systemSymbolName: skill.icon, accessibilityDescription: nil) ?? NSImage())
        icon.contentTintColor = Theme.accent
        icon.widthAnchor.constraint(equalToConstant: 26).isActive = true
        let title = makeLabel(skill.title, size: 14, weight: .semibold)
        let key = makeLabel(skill.id, size: 11, color: .secondaryLabelColor)
        let local = skill.mirrorOnly
        let detail = makeLabel(local ? "新建镜像时自动安装，已有镜像可点「刷新规则」同步。" : skill.detail,
                               color: Theme.mutedText)
        detail.toolTip = skill.detail
        detail.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        let labels = NSStackView(views: [workspaceHorizontal([title, key]), detail])
        labels.orientation = .vertical
        labels.alignment = .leading
        labels.spacing = 4
        if local {
            let scope = makeLabel("仅镜像", size: 11, weight: .semibold, color: Theme.accent)
            (labels.arrangedSubviews.first as? NSStackView)?.addArrangedSubview(scope)
            let hasGlobal = state == .current || state == .different || state == .protected
            let text = hasGlobal ? "检测到全局副本或路径冲突，请检查通用技能目录。"
                                 : "只在镜像文件夹内生效，不随「安装缺失项」全局安装。"
            labels.addArrangedSubview(makeLabel(text, size: 12, color: Theme.mutedText))
        }
        let status = makeLabel(local ? "" : state.rawValue, size: 12, weight: .medium,
                               color: state == .current ? Theme.accent : .secondaryLabelColor)
        var controls: [NSView] = [icon, labels, NSView(), status]
        if !skill.preview && !local && ((!skill.collaboration && state == .missing) || state == .different) {
            let button = makeTintButton(state == .missing ? "安装" : "更新", target: self,
                                        action: #selector(change), fill: Theme.accentSoft)
            button.identifier = plate.identifier
            controls.append(button)
        }
        if !skill.preview && ((!skill.collaboration && state == .current) || state == .different) {
            let button = makeTintButton(local ? "移除全局副本" : "移除", target: self, action: #selector(removeSkill), fill: .clear)
            button.identifier = plate.identifier
            controls.append(button)
        }
        pinView(workspaceHorizontal(controls, spacing: 10), in: plate, horizontal: 12, vertical: 12)
        return plate
    }

    @objc private func openFolder() {
        do {
            try FileManager.default.createDirectory(at: store.root, withIntermediateDirectories: true)
            if !NSWorkspace.shared.open(store.root) { refresh("无法打开技能目录") }
        } catch { refresh(error.localizedDescription) }
    }

    @objc private func addMissing() {
        var failed: [String] = []
        var added = 0
        for skill in FerretSkill.globalSkills where !skill.collaboration && store.state(skill) == .missing {
            do {
                try store.apply(skill, expected: .missing)
                added += 1
            } catch { failed.append(skill.id) }
        }
        refresh("已安装 \(added) 项，重开 Agent 会话后生效。" +
                (failed.isEmpty ? "" : "未安装 " + failed.joined(separator: "、")))
    }

    @objc private func change(_ button: NSButton) { performChange(button, remove: false) }
    @objc private func removeSkill(_ button: NSButton) { performChange(button, remove: true) }

    private func performChange(_ button: NSButton, remove: Bool) {
        guard let skill = FerretSkill.allCases.first(where: { $0.id == button.identifier?.rawValue }) else { return }
        let state = store.state(skill)
        let apply = { [weak self] in
            guard let self else { return }
            do {
                let backup = try self.store.apply(skill, expected: state, remove: remove)
                let note = remove ? "已移除" : "已安装"
                self.refresh(note + " " + skill.id + (backup.map { "，备份于 " + $0.path } ?? "，重开 Agent 会话后生效。"))
            } catch { self.refresh(error.localizedDescription) }
        }
        if state == .missing && !remove { return apply() }
        guard let window, state == .different || (remove && state == .current) else { return refresh() }
        let alert = NSAlert()
        let action = remove ? "移除" : "更新"
        alert.messageText = action + " " + skill.id + "？"
        alert.informativeText = "当前整个技能目录将移到 \(store.backups.path)。" +
            (remove ? "MCP 设置保持不变。" : "应用内置版本会替换本地版本，包含本地修改的旧文件保存在备份中。")
        alert.addButton(withTitle: action)
        alert.addButton(withTitle: "取消")
        alert.beginSheetModal(for: window) { if $0 == .alertFirstButtonReturn { apply() } }
    }
}
