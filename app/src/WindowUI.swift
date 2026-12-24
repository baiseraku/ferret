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
        if #available(macOS 26.0, *) {
            // 统一工具栏的原生交通灯留白能容纳浮动侧栏的圆角。
            window.toolbar = NSToolbar(identifier: "Ferret.Window")
            window.toolbarStyle = .unified
        }
        window.titlebarAppearsTransparent = true
        window.titleVisibility = .hidden
        window.titlebarSeparatorStyle = .none
        window.isMovableByWindowBackground = true
        let content = installWindowMaterial(in: window, material: .underWindowBackground)
        window.contentMinSize = NSSize(width: 780, height: 460)
        window.setContentSize(NSSize(width: 1000, height: 700))

        // ---------- 左侧：品牌头 + 服务器列表 + 底部状态卡 ----------
        let floatingSidebar = GlassSurface(radius: GlassRadius.sidebar)
        content.addSubview(floatingSidebar)
        let sidebar = floatingSidebar.body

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

        let sectionLabel = caption("服务器")
        sectionLabel.translatesAutoresizingMaskIntoConstraints = false
        sidebar.addSubview(sectionLabel)

        serverListStack.orientation = .vertical
        serverListStack.alignment = .leading
        serverListStack.spacing = 2
        serverListStack.translatesAutoresizingMaskIntoConstraints = false
        let serverScroll = VerticalScrollView()
        sidebar.addSubview(serverScroll)
        serverScroll.body.addSubview(serverListStack)

        // 网络代理状态卡包含添加服务器、刷新和代理设置。
        let proxyCard = AdaptiveView()
        proxyCard.radius = 10
        proxyCard.fillColor = Theme.raisedBG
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
                                       action: #selector(onAddServer))
        let refreshProxy = makeIconButton("arrow.clockwise", tooltip: "刷新本机网络代理",
                                          target: self, action: #selector(onRefreshProxy))
        let proxySettings = makeIconButton("gearshape", tooltip: "网络代理设置",
                                            target: self, action: #selector(onProxySettings))
        let proxyActions = workspaceHorizontal([addServer, NSView(), refreshProxy, proxySettings], spacing: 5)
        let proxyStack = NSStackView(views: [proxyTitleRow, proxyRow, proxyActions])
        proxyStack.orientation = .vertical
        proxyStack.alignment = .leading
        proxyStack.spacing = 6
        proxyStack.translatesAutoresizingMaskIntoConstraints = false
        proxyCard.addSubview(proxyStack)

        // 账号切换与全局设置相邻，服务器操作保留在列表下方。
        let codexButton = makeTintButton("Codex 账号切换", symbol: "person.2.fill",
                                         target: self, action: #selector(onOpenCodexSwitchFromSidebar(_:)),
                                         height: 32, flexibleWidth: true)
        codexButton.toolTip = "查看 Codex 账号额度、登录新账号并切换恢复对话"
        codexButton.translatesAutoresizingMaskIntoConstraints = false
        sidebar.addSubview(codexButton)

        let main = NSView()
        main.translatesAutoresizingMaskIntoConstraints = false
        content.addSubview(main)
        workspacePage = main
        let settings = AgentManagementView()
        settings.translatesAutoresizingMaskIntoConstraints = false
        settings.isHidden = true
        content.addSubview(settings)
        mcpSettings = settings
        let helpers = HelperDashboard()
        helpers.onModeChanged = { [weak self] in
            self?.codexCoordinator.modeChanged()
            self?.syncQuotaBridge()
        }
        helpers.isHidden = true
        helpers.translatesAutoresizingMaskIntoConstraints = false
        content.addSubview(helpers)
        helperPage = helpers
        let collaboration = makeTintButton("Agent 协作", symbol: "point.3.connected.trianglepath.dotted",
                                           target: self, action: #selector(openHelpers), height: 32, flexibleWidth: true)
        collaboration.translatesAutoresizingMaskIntoConstraints = false
        sidebar.addSubview(collaboration)
        helperButton = collaboration
        let gear = makeTintButton("设置", symbol: "gearshape", target: self,
                                  action: #selector(onOpenAgentManagement), height: 32, flexibleWidth: true)
        gear.toolTip = "设置 · Agent 集成、技能库、余额弹窗与 Herdr"
        gear.translatesAutoresizingMaskIntoConstraints = false
        sidebar.addSubview(gear)
        settingsButton = gear

        headerName.font = .systemFont(ofSize: 20, weight: .semibold)
        headerName.lineBreakMode = .byTruncatingTail
        headerName.maximumNumberOfLines = 1
        headerName.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)

        headerHost.font = .monospacedSystemFont(ofSize: 12, weight: .regular)
        headerHost.textColor = Theme.mutedText
        headerHost.lineBreakMode = .byTruncatingMiddle
        headerHost.maximumNumberOfLines = 1
        headerHost.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        pinView(headerHost, in: headerHostChip.body, horizontal: 8, vertical: 3)

        statusDot.radius = 3.5
        statusDot.fillColor = .tertiaryLabelColor
        statusDot.applyColors()
        statusDot.translatesAutoresizingMaskIntoConstraints = false
        statusPill.body.addSubview(statusDot)
        statusLabel.font = .systemFont(ofSize: 12, weight: .medium)
        statusLabel.lineBreakMode = .byTruncatingTail
        statusLabel.maximumNumberOfLines = 1
        statusLabel.translatesAutoresizingMaskIntoConstraints = false
        statusPill.body.addSubview(statusLabel)

        let edit = makeIconButton("pencil", tooltip: "编辑这台服务器",
                                  target: self, action: #selector(onEditServer))
        let refreshSSH = makeIconButton("arrow.clockwise", tooltip: "刷新 SSH 状态与配置预览",
                                        target: self, action: #selector(onRefreshSSH))
        let remove = makeIconButton("trash", tooltip: "从 Ferret 移除这台服务器",
                                    target: self, action: #selector(onRemoveServer), tint: Theme.menuRed)
        serverActionButtons = [edit, refreshSSH, remove]
        let tools = glassGroup([glassControl(edit), glassControl(refreshSSH), glassControl(remove)], spacing: 4)
        let heroRow = NSStackView(views: [headerName, headerHostChip, statusPill, NSView(), tools])
        heroRow.orientation = .horizontal
        heroRow.alignment = .centerY
        heroRow.spacing = 4
        heroRow.setCustomSpacing(7, after: headerName)
        heroRow.setCustomSpacing(7, after: headerHostChip)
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

        let trailingInset: CGFloat = -24
        NSLayoutConstraint.activate([
            floatingSidebar.leadingAnchor.constraint(equalTo: content.leadingAnchor, constant: 9),
            floatingSidebar.topAnchor.constraint(equalTo: content.topAnchor, constant: 9),
            floatingSidebar.bottomAnchor.constraint(equalTo: content.bottomAnchor, constant: -9),
            floatingSidebar.widthAnchor.constraint(equalToConstant: 222),
            main.leadingAnchor.constraint(equalTo: floatingSidebar.trailingAnchor, constant: 9),
            main.trailingAnchor.constraint(equalTo: content.trailingAnchor),
            main.topAnchor.constraint(equalTo: content.topAnchor),
            main.bottomAnchor.constraint(equalTo: content.bottomAnchor),

            brand.topAnchor.constraint(equalTo: sidebar.topAnchor, constant: 39),
            brand.leadingAnchor.constraint(equalTo: sidebar.leadingAnchor, constant: 16),
            brandIcon.widthAnchor.constraint(equalToConstant: 18),
            brandIcon.heightAnchor.constraint(equalToConstant: 18),
            sectionLabel.topAnchor.constraint(equalTo: brand.bottomAnchor, constant: 20),
            sectionLabel.leadingAnchor.constraint(equalTo: sidebar.leadingAnchor, constant: 16),
            serverScroll.topAnchor.constraint(equalTo: sectionLabel.bottomAnchor, constant: 6),
            serverScroll.leadingAnchor.constraint(equalTo: sidebar.leadingAnchor),
            serverScroll.trailingAnchor.constraint(equalTo: sidebar.trailingAnchor),
            serverScroll.bottomAnchor.constraint(equalTo: proxyCard.topAnchor, constant: -8),
            gear.leadingAnchor.constraint(equalTo: codexButton.leadingAnchor),
            gear.trailingAnchor.constraint(equalTo: codexButton.trailingAnchor),
            gear.bottomAnchor.constraint(equalTo: sidebar.bottomAnchor, constant: -8),
            settings.leadingAnchor.constraint(equalTo: main.leadingAnchor),
            settings.trailingAnchor.constraint(equalTo: main.trailingAnchor, constant: -6),
            settings.topAnchor.constraint(equalTo: main.topAnchor, constant: 20),
            settings.bottomAnchor.constraint(equalTo: main.bottomAnchor),
            serverListStack.topAnchor.constraint(equalTo: serverScroll.body.topAnchor),
            serverListStack.leadingAnchor.constraint(equalTo: serverScroll.body.leadingAnchor, constant: 10),
            serverListStack.trailingAnchor.constraint(equalTo: serverScroll.body.trailingAnchor, constant: -10),
            serverListStack.bottomAnchor.constraint(lessThanOrEqualTo: serverScroll.body.bottomAnchor),

            codexButton.leadingAnchor.constraint(equalTo: sidebar.leadingAnchor, constant: 8),
            codexButton.trailingAnchor.constraint(equalTo: sidebar.trailingAnchor, constant: -8),
            codexButton.bottomAnchor.constraint(equalTo: gear.topAnchor, constant: -8),
            proxyCard.leadingAnchor.constraint(equalTo: sidebar.leadingAnchor, constant: 8),
            proxyCard.trailingAnchor.constraint(equalTo: sidebar.trailingAnchor, constant: -8),
            proxyCard.bottomAnchor.constraint(equalTo: collaboration.topAnchor, constant: -8),
            collaboration.bottomAnchor.constraint(equalTo: codexButton.topAnchor, constant: -8),
            collaboration.leadingAnchor.constraint(equalTo: codexButton.leadingAnchor),
            collaboration.trailingAnchor.constraint(equalTo: codexButton.trailingAnchor),
            helpers.leadingAnchor.constraint(equalTo: settings.leadingAnchor),
            helpers.trailingAnchor.constraint(equalTo: settings.trailingAnchor),
            helpers.topAnchor.constraint(equalTo: settings.topAnchor),
            helpers.bottomAnchor.constraint(equalTo: settings.bottomAnchor),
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
            heroRow.leadingAnchor.constraint(equalTo: main.leadingAnchor, constant: 18),
            heroRow.trailingAnchor.constraint(equalTo: main.trailingAnchor, constant: trailingInset),
            statusPill.heightAnchor.constraint(equalToConstant: 22),
            statusDot.leadingAnchor.constraint(equalTo: statusPill.body.leadingAnchor, constant: 10),
            statusDot.centerYAnchor.constraint(equalTo: statusPill.body.centerYAnchor),
            statusDot.widthAnchor.constraint(equalToConstant: 7),
            statusDot.heightAnchor.constraint(equalToConstant: 7),
            statusLabel.leadingAnchor.constraint(equalTo: statusDot.trailingAnchor, constant: 5),
            statusLabel.trailingAnchor.constraint(equalTo: statusPill.body.trailingAnchor, constant: -10),
            statusLabel.centerYAnchor.constraint(equalTo: statusPill.body.centerYAnchor),

            subRow.topAnchor.constraint(equalTo: heroRow.bottomAnchor, constant: 6),
            subRow.leadingAnchor.constraint(equalTo: main.leadingAnchor, constant: 18),
            subRow.trailingAnchor.constraint(equalTo: main.trailingAnchor, constant: trailingInset),
            mainRule.topAnchor.constraint(equalTo: subRow.bottomAnchor, constant: 12),
            mainRule.leadingAnchor.constraint(equalTo: main.leadingAnchor, constant: 18),
            mainRule.trailingAnchor.constraint(equalTo: main.trailingAnchor, constant: trailingInset),
            workspace.topAnchor.constraint(equalTo: mainRule.bottomAnchor, constant: 12),
            workspace.leadingAnchor.constraint(equalTo: main.leadingAnchor, constant: 18),
            workspace.trailingAnchor.constraint(equalTo: main.trailingAnchor, constant: trailingInset),
            workspace.bottomAnchor.constraint(equalTo: main.bottomAnchor, constant: -14),
        ])
    }
}
