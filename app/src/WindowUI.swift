import Cocoa

extension AppDelegate {
    func caption(_ text: String, size: CGFloat = 12, weight: NSFont.Weight = .medium,
                 color: NSColor = Theme.mutedText) -> NSTextField {
        let label = NSTextField(labelWithString: text)
        label.font = .systemFont(ofSize: size, weight: weight)
        label.textColor = color
        label.lineBreakMode = .byTruncatingTail
        label.maximumNumberOfLines = 1
        label.cell?.usesSingleLineMode = true
        label.cell?.truncatesLastVisibleLine = true
        return label
    }

    func buildUI() {
        let content = AdaptiveView()
        content.fillColor = Theme.windowBG
        content.applyColors()
        content.onAppearanceChange = { [weak content] in
            guard let root = content else { return }
            let dark = NSApp.effectiveAppearance.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua
            let color = dark ? NSColor.white : NSColor.black
            func walk(_ view: NSView) {
                if let field = view as? NSTextField, field.isEditable {
                    field.textColor = color
                    field.needsDisplay = true
                }
                if let text = view as? NSTextView {
                    text.textColor = color
                    text.needsDisplay = true
                }
                view.subviews.forEach(walk)
            }
            walk(root)
        }
        window.contentView = content
        window.contentMinSize = NSSize(width: 780, height: 460)
        window.setContentSize(NSSize(width: 1000, height: 700))

        // ---------- 左侧：品牌头 + 服务器列表 + 底部状态卡 ----------
        let sidebar = AdaptiveView()
        sidebar.fillColor = Theme.sidebarBG
        sidebar.applyColors()
        sidebar.translatesAutoresizingMaskIntoConstraints = false
        content.addSubview(sidebar)

        let brandIcon = NSImageView()
        brandIcon.image = FerretIcon.statusBarImage()
        brandIcon.contentTintColor = .labelColor
        brandIcon.translatesAutoresizingMaskIntoConstraints = false
        let appTitle = NSTextField(labelWithString: "Ferret")
        appTitle.font = .systemFont(ofSize: 17, weight: .semibold)
        let brand = NSStackView(views: [brandIcon, appTitle])
        brand.orientation = .horizontal
        brand.alignment = .centerY
        brand.spacing = 7
        brand.translatesAutoresizingMaskIntoConstraints = false
        sidebar.addSubview(brand)

        let titleRule = makeHairline()
        let sectionLabel = caption("服务器")
        for view in [titleRule, sectionLabel] {
            view.translatesAutoresizingMaskIntoConstraints = false
            sidebar.addSubview(view)
        }

        serverListStack.orientation = .vertical
        serverListStack.alignment = .leading
        serverListStack.spacing = 2
        serverListStack.translatesAutoresizingMaskIntoConstraints = false
        let serverScroll = VerticalScrollView()
        sidebar.addSubview(serverScroll)
        serverScroll.body.addSubview(serverListStack)

        // 底部状态卡：网络代理遥测 + 「添加服务器」+ 图标化的刷新与设置。
        let proxyCard = AdaptiveView()
        proxyCard.fillColor = Theme.raisedBG
        proxyCard.strokeColor = Theme.border
        proxyCard.radius = 10
        proxyCard.applyColors()
        proxyCard.translatesAutoresizingMaskIntoConstraints = false
        sidebar.addSubview(proxyCard)

        proxyDot.fillColor = NSColor.tertiaryLabelColor
        proxyDot.radius = 3.5
        proxyDot.applyColors()
        proxyDot.translatesAutoresizingMaskIntoConstraints = false
        proxySummary.font = .monospacedDigitSystemFont(ofSize: 12, weight: .medium)
        proxySummary.lineBreakMode = .byTruncatingTail
        proxySummary.maximumNumberOfLines = 1
        proxySummary.cell?.usesSingleLineMode = true
        proxySummary.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        proxyModeLabel.font = .systemFont(ofSize: 12)
        proxyModeLabel.textColor = Theme.mutedText
        proxyModeLabel.lineBreakMode = .byTruncatingTail
        proxyModeLabel.maximumNumberOfLines = 1
        proxyModeLabel.cell?.usesSingleLineMode = true
        proxyModeLabel.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)

        let proxyTitleRow = NSStackView(views: [caption("网络代理"), NSView(), proxyModeLabel])
        proxyTitleRow.orientation = .horizontal
        proxyTitleRow.alignment = .centerY
        proxyTitleRow.spacing = 6
        let proxyRow = NSStackView(views: [proxyDot, proxySummary])
        proxyRow.orientation = .horizontal
        proxyRow.alignment = .centerY
        proxyRow.spacing = 6
        let addServer = makeTintButton("添加服务器", symbol: "plus", target: self,
                                       action: #selector(onAddServer), height: 24)
        let proxyActions = NSStackView(views: [
            addServer, NSView(),
            makeIconButton("arrow.clockwise", tooltip: "刷新本机网络代理",
                           target: self, action: #selector(onRefreshProxy)),
            makeIconButton("gearshape", tooltip: "网络代理设置",
                           target: self, action: #selector(onProxySettings)),
        ])
        proxyActions.orientation = .horizontal
        proxyActions.alignment = .centerY
        proxyActions.spacing = 2
        let proxyStack = NSStackView(views: [proxyTitleRow, proxyRow, proxyActions])
        proxyStack.orientation = .vertical
        proxyStack.alignment = .leading
        proxyStack.spacing = 6
        proxyStack.translatesAutoresizingMaskIntoConstraints = false
        proxyCard.addSubview(proxyStack)

        // 侧栏与主区之间只留一条 1 pt 竖向分隔线：宽度固定，高度由上下边贴合决定。
        let sidebarRule = AdaptiveView()
        sidebarRule.fillColor = Theme.border
        sidebarRule.applyColors()
        sidebarRule.translatesAutoresizingMaskIntoConstraints = false
        content.addSubview(sidebarRule)

        // ---------- 右侧：Hero 顶栏 + 工作区 ----------
        let main = AdaptiveView()
        main.fillColor = Theme.windowBG
        main.applyColors()
        main.translatesAutoresizingMaskIntoConstraints = false
        content.addSubview(main)

        headerName.font = .systemFont(ofSize: 20, weight: .semibold)
        headerName.lineBreakMode = .byTruncatingTail
        headerName.maximumNumberOfLines = 1
        headerName.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)

        headerHost.font = .monospacedSystemFont(ofSize: 12, weight: .regular)
        headerHost.textColor = Theme.mutedText
        headerHost.lineBreakMode = .byTruncatingTail
        headerHost.maximumNumberOfLines = 1
        headerHost.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        headerHostChip.fillColor = Theme.raisedBG
        headerHostChip.radius = 5
        headerHostChip.applyColors()
        pinView(headerHost, in: headerHostChip, horizontal: 6, vertical: 2)

        statusPill.radius = 11
        statusPill.applyColors()
        statusPill.translatesAutoresizingMaskIntoConstraints = false
        main.addSubview(statusPill)
        statusDot.radius = 3.5
        statusDot.fillColor = .tertiaryLabelColor
        statusDot.applyColors()
        statusDot.translatesAutoresizingMaskIntoConstraints = false
        statusPill.addSubview(statusDot)
        statusLabel.font = .systemFont(ofSize: 12, weight: .medium)
        statusLabel.lineBreakMode = .byTruncatingTail
        statusLabel.maximumNumberOfLines = 1
        statusLabel.translatesAutoresizingMaskIntoConstraints = false
        statusPill.addSubview(statusLabel)

        // Hero 第一行：大标题 + 内联 monospace 地址标签 + 状态徽章 + 轻量工具栏。
        let edit = makeTintButton("编辑", symbol: "pencil", target: self, action: #selector(onEditServer),
                                  fill: .clear, tooltip: "编辑这台服务器")
        let refreshSSH = makeTintButton("刷新", symbol: "arrow.clockwise", target: self,
                                        action: #selector(onRefreshSSH), fill: .clear,
                                        tooltip: "刷新 SSH 状态与配置预览")
        let remove = makeTintButton("删除", symbol: "trash", target: self, action: #selector(onRemoveServer),
                                    fill: .clear, label: Theme.menuRed, tooltip: "从 Ferret 移除这台服务器")
        serverActionButtons = [edit, refreshSSH, remove]
        let heroRow = NSStackView(views: [headerName, headerHostChip, statusPill, NSView()]
                                  + serverActionButtons.map { $0 as NSView })
        heroRow.orientation = .horizontal
        heroRow.alignment = .centerY
        heroRow.spacing = 8
        heroRow.setCustomSpacing(10, after: headerName)
        heroRow.setCustomSpacing(10, after: headerHostChip)
        heroRow.setCustomSpacing(2, after: edit)
        heroRow.setCustomSpacing(2, after: refreshSSH)
        heroRow.translatesAutoresizingMaskIntoConstraints = false
        main.addSubview(heroRow)

        // Hero 第二行：SSH 解析目标在左，单行长反馈在右，两者都只截断不撑宽窗口。
        headerSub.font = .systemFont(ofSize: 12)
        headerSub.textColor = Theme.mutedText
        headerSub.lineBreakMode = .byTruncatingTail
        headerSub.maximumNumberOfLines = 1
        headerSub.cell?.usesSingleLineMode = true
        headerSub.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        actionLabel.font = .systemFont(ofSize: 12)
        actionLabel.textColor = Theme.mutedText
        actionLabel.alignment = .right
        actionLabel.lineBreakMode = .byTruncatingTail
        actionLabel.maximumNumberOfLines = 1
        actionLabel.cell?.usesSingleLineMode = true
        actionLabel.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        let subRow = NSStackView(views: [headerSub, NSView(), actionLabel])
        subRow.orientation = .horizontal
        subRow.alignment = .centerY
        subRow.spacing = 12
        subRow.translatesAutoresizingMaskIntoConstraints = false
        main.addSubview(subRow)

        let mainRule = makeHairline()
        main.addSubview(mainRule)

        let workspace = WorkspaceSettingsView(target: self)
        workspace.translatesAutoresizingMaskIntoConstraints = false
        main.addSubview(workspace)
        workspaceView = workspace

        // 侧栏固定 240 pt：低于默认优先级时会被自身内容的 hugging 抢走。
        let preferredSidebar = sidebar.widthAnchor.constraint(equalToConstant: 240)
        preferredSidebar.priority = .defaultHigh
        NSLayoutConstraint.activate([
            sidebar.leadingAnchor.constraint(equalTo: content.leadingAnchor),
            sidebar.topAnchor.constraint(equalTo: content.topAnchor),
            sidebar.bottomAnchor.constraint(equalTo: content.bottomAnchor),
            sidebar.widthAnchor.constraint(greaterThanOrEqualToConstant: 200),
            preferredSidebar,
            sidebarRule.leadingAnchor.constraint(equalTo: sidebar.trailingAnchor),
            sidebarRule.topAnchor.constraint(equalTo: content.topAnchor),
            sidebarRule.bottomAnchor.constraint(equalTo: content.bottomAnchor),
            sidebarRule.widthAnchor.constraint(equalToConstant: 1),
            main.leadingAnchor.constraint(equalTo: sidebarRule.trailingAnchor),
            main.trailingAnchor.constraint(equalTo: content.trailingAnchor),
            main.topAnchor.constraint(equalTo: content.topAnchor),
            main.bottomAnchor.constraint(equalTo: content.bottomAnchor),

            // 42 pt：品牌头稳稳落在左上角红黄绿交通灯下方，沉浸式标题栏下零重叠。
            brand.topAnchor.constraint(equalTo: sidebar.topAnchor, constant: 42),
            brand.leadingAnchor.constraint(equalTo: sidebar.leadingAnchor, constant: 16),
            brandIcon.widthAnchor.constraint(equalToConstant: 18),
            brandIcon.heightAnchor.constraint(equalToConstant: 18),
            titleRule.topAnchor.constraint(equalTo: brand.bottomAnchor, constant: 12),
            titleRule.leadingAnchor.constraint(equalTo: sidebar.leadingAnchor, constant: 16),
            titleRule.trailingAnchor.constraint(equalTo: sidebar.trailingAnchor, constant: -16),
            sectionLabel.topAnchor.constraint(equalTo: titleRule.bottomAnchor, constant: 12),
            sectionLabel.leadingAnchor.constraint(equalTo: sidebar.leadingAnchor, constant: 16),
            serverScroll.topAnchor.constraint(equalTo: sectionLabel.bottomAnchor, constant: 6),
            serverScroll.leadingAnchor.constraint(equalTo: sidebar.leadingAnchor),
            serverScroll.trailingAnchor.constraint(equalTo: sidebar.trailingAnchor),
            serverScroll.bottomAnchor.constraint(equalTo: proxyCard.topAnchor, constant: -10),
            serverListStack.topAnchor.constraint(equalTo: serverScroll.body.topAnchor),
            serverListStack.leadingAnchor.constraint(equalTo: serverScroll.body.leadingAnchor, constant: 10),
            serverListStack.trailingAnchor.constraint(equalTo: serverScroll.body.trailingAnchor, constant: -10),
            serverListStack.bottomAnchor.constraint(lessThanOrEqualTo: serverScroll.body.bottomAnchor),

            proxyCard.leadingAnchor.constraint(equalTo: sidebar.leadingAnchor, constant: 12),
            proxyCard.trailingAnchor.constraint(equalTo: sidebar.trailingAnchor, constant: -12),
            proxyCard.bottomAnchor.constraint(equalTo: sidebar.bottomAnchor, constant: -14),
            proxyStack.leadingAnchor.constraint(equalTo: proxyCard.leadingAnchor, constant: 10),
            proxyStack.trailingAnchor.constraint(equalTo: proxyCard.trailingAnchor, constant: -10),
            proxyStack.topAnchor.constraint(equalTo: proxyCard.topAnchor, constant: 10),
            proxyStack.bottomAnchor.constraint(equalTo: proxyCard.bottomAnchor, constant: -10),
            proxyTitleRow.widthAnchor.constraint(equalTo: proxyStack.widthAnchor),
            proxyRow.widthAnchor.constraint(equalTo: proxyStack.widthAnchor),
            proxyActions.widthAnchor.constraint(equalTo: proxyStack.widthAnchor),
            proxyDot.widthAnchor.constraint(equalToConstant: 7),
            proxyDot.heightAnchor.constraint(equalToConstant: 7),

            // 26 pt：主区顶栏避开标题栏区，同时不在 780×460 窄窗里浪费垂直空间。
            heroRow.topAnchor.constraint(equalTo: main.topAnchor, constant: 26),
            heroRow.leadingAnchor.constraint(equalTo: main.leadingAnchor, constant: 24),
            heroRow.trailingAnchor.constraint(equalTo: main.trailingAnchor, constant: -20),
            statusPill.heightAnchor.constraint(equalToConstant: 22),
            statusDot.leadingAnchor.constraint(equalTo: statusPill.leadingAnchor, constant: 10),
            statusDot.centerYAnchor.constraint(equalTo: statusPill.centerYAnchor),
            statusDot.widthAnchor.constraint(equalToConstant: 7),
            statusDot.heightAnchor.constraint(equalToConstant: 7),
            statusLabel.leadingAnchor.constraint(equalTo: statusDot.trailingAnchor, constant: 5),
            statusLabel.trailingAnchor.constraint(equalTo: statusPill.trailingAnchor, constant: -10),
            statusLabel.centerYAnchor.constraint(equalTo: statusPill.centerYAnchor),

            subRow.topAnchor.constraint(equalTo: heroRow.bottomAnchor, constant: 6),
            subRow.leadingAnchor.constraint(equalTo: main.leadingAnchor, constant: 24),
            subRow.trailingAnchor.constraint(equalTo: main.trailingAnchor, constant: -24),
            mainRule.topAnchor.constraint(equalTo: subRow.bottomAnchor, constant: 12),
            mainRule.leadingAnchor.constraint(equalTo: main.leadingAnchor, constant: 24),
            mainRule.trailingAnchor.constraint(equalTo: main.trailingAnchor, constant: -24),
            workspace.topAnchor.constraint(equalTo: mainRule.bottomAnchor, constant: 12),
            workspace.leadingAnchor.constraint(equalTo: main.leadingAnchor, constant: 24),
            workspace.trailingAnchor.constraint(equalTo: main.trailingAnchor, constant: -24),
            workspace.bottomAnchor.constraint(equalTo: main.bottomAnchor, constant: -14),
        ])
    }
}
