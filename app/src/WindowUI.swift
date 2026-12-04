import Cocoa

extension AppDelegate {
    // MARK: UI
    // MARK: 样式辅助
    func pill(_ title: String, _ sel: Selector, primary: Bool = false, height: CGFloat = 28) -> PillButton {
        let font = NSFont.systemFont(ofSize: 12, weight: .medium)
        let w = ceil((title as NSString).size(withAttributes: [.font: font]).width) + 24
        let b = PillButton(title: title, target: self, action: sel)
        b.isBordered = false
        b.focusRingType = .none
        b.fontForTitle = font
        b.fill = primary ? Theme.accent : Theme.hover
        b.labelColor = primary ? NSColor.white : NSColor.labelColor
        b.applyStyle()
        b.translatesAutoresizingMaskIntoConstraints = false
        NSLayoutConstraint.activate([
            b.heightAnchor.constraint(equalToConstant: height),
            b.widthAnchor.constraint(equalToConstant: w),
        ])
        return b
    }

    func makeField(_ key: String) -> NSView {
        let f = NSTextField(string: "")
        f.font = .systemFont(ofSize: 12)
        f.isBezeled = false
        f.drawsBackground = false
        f.focusRingType = .none
        f.cell?.usesSingleLineMode = true
        f.cell?.wraps = false
        f.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        f.translatesAutoresizingMaskIntoConstraints = false
        fields[key] = f

        let box = AdaptiveView()
        box.fillColor = Theme.fieldBG
        box.radius = 6
        box.applyColors()
        box.translatesAutoresizingMaskIntoConstraints = false
        box.addSubview(f)
        NSLayoutConstraint.activate([
            box.heightAnchor.constraint(equalToConstant: 26),
            f.leadingAnchor.constraint(equalTo: box.leadingAnchor, constant: 8),
            f.trailingAnchor.constraint(equalTo: box.trailingAnchor, constant: -8),
            f.centerYAnchor.constraint(equalTo: box.centerYAnchor),
        ])
        return box
    }

    func makeTextView(_ tv: NSTextView) -> NSScrollView {
        tv.isEditable = false
        tv.isSelectable = true
        tv.font = .monospacedSystemFont(ofSize: 11, weight: .regular)
        tv.textContainerInset = NSSize(width: 10, height: 10)
        tv.textColor = .labelColor
        tv.insertionPointColor = .labelColor
        tv.autoresizingMask = [.width]
        tv.drawsBackground = true
        tv.backgroundColor = Theme.windowBG
        let sc = BorderedScrollView()
        sc.documentView = tv
        sc.hasVerticalScroller = true
        sc.borderType = .noBorder
        sc.drawsBackground = false
        sc.translatesAutoresizingMaskIntoConstraints = false
        sc.heightAnchor.constraint(greaterThanOrEqualToConstant: 80).isActive = true
        return sc
    }

    func buildUI() {
        let content = AdaptiveView()
        content.fillColor = Theme.windowBG
        content.applyColors()
        // 外观切换时统一刷新所有可编辑输入框与文本视图的文字颜色
        // （嵌套在 layer-backed 视图里的字段经常保留旧外观解析出的颜色，导致白底白字）
        content.onAppearanceChange = { [weak content] in
            guard let root = content else { return }
            let dark = NSApp.effectiveAppearance.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua
            let color = dark ? NSColor.white : NSColor.black
            func walk(_ v: NSView) {
                if let tf = v as? NSTextField, tf.isEditable {
                    tf.textColor = color
                    tf.needsDisplay = true
                }
                if let tv = v as? NSTextView {
                    tv.textColor = color
                    tv.needsDisplay = true
                }
                v.subviews.forEach(walk)
            }
            walk(root)
        }
        window.contentView = content
        window.contentMinSize = NSSize(width: 780, height: 460)
        window.setContentSize(NSSize(width: 1000, height: 700))

        // ---------- 左侧边栏 ----------
        let sidebar = AdaptiveView()
        sidebar.fillColor = Theme.sidebarBG
        sidebar.applyColors()
        sidebar.translatesAutoresizingMaskIntoConstraints = false
        content.addSubview(sidebar)

        let appTitle = NSTextField(labelWithString: "Ferret")
        appTitle.font = .systemFont(ofSize: 17, weight: .semibold)
        appTitle.translatesAutoresizingMaskIntoConstraints = false
        sidebar.addSubview(appTitle)

        let sectionLabel = NSTextField(labelWithString: "服务器")
        sectionLabel.font = .systemFont(ofSize: 12, weight: .medium)
        sectionLabel.textColor = .secondaryLabelColor
        sectionLabel.translatesAutoresizingMaskIntoConstraints = false
        sidebar.addSubview(sectionLabel)

        serverListStack.orientation = .vertical
        serverListStack.alignment = .leading
        serverListStack.spacing = 4
        serverListStack.translatesAutoresizingMaskIntoConstraints = false
        let serverScroll = VerticalScrollView()
        sidebar.addSubview(serverScroll)
        serverScroll.body.addSubview(serverListStack)

        let addServerBtn = fullWidthPill("添加服务器", #selector(onAddServer), height: 28)
        let launchers = makeSidebarLaunchers()
        let sideBtns = NSStackView(views: [addServerBtn, launchers])
        sideBtns.orientation = .vertical
        sideBtns.alignment = .leading
        sideBtns.spacing = 12
        sideBtns.translatesAutoresizingMaskIntoConstraints = false
        sidebar.addSubview(sideBtns)

        // ---------- 右侧主区 ----------
        let mainScroll = VerticalScrollView()
        content.addSubview(mainScroll)
        let main = mainScroll.body

        let preferredSidebarWidth = sidebar.widthAnchor.constraint(equalToConstant: 236)
        preferredSidebarWidth.priority = .defaultLow

        NSLayoutConstraint.activate([
            sidebar.leadingAnchor.constraint(equalTo: content.leadingAnchor),
            sidebar.topAnchor.constraint(equalTo: content.topAnchor),
            sidebar.bottomAnchor.constraint(equalTo: content.bottomAnchor),
            sidebar.widthAnchor.constraint(greaterThanOrEqualToConstant: 180),
            preferredSidebarWidth,
            mainScroll.widthAnchor.constraint(greaterThanOrEqualToConstant: 600),
            mainScroll.leadingAnchor.constraint(equalTo: sidebar.trailingAnchor),
            mainScroll.trailingAnchor.constraint(equalTo: content.trailingAnchor),
            mainScroll.topAnchor.constraint(equalTo: content.topAnchor),
            mainScroll.bottomAnchor.constraint(equalTo: content.bottomAnchor),
            appTitle.topAnchor.constraint(equalTo: sidebar.topAnchor, constant: 18),
            appTitle.leadingAnchor.constraint(equalTo: sidebar.leadingAnchor, constant: 18),
            sectionLabel.topAnchor.constraint(equalTo: appTitle.bottomAnchor, constant: 18),
            sectionLabel.leadingAnchor.constraint(equalTo: sidebar.leadingAnchor, constant: 18),
            serverScroll.topAnchor.constraint(equalTo: sectionLabel.bottomAnchor, constant: 6),
            serverScroll.leadingAnchor.constraint(equalTo: sidebar.leadingAnchor),
            serverScroll.trailingAnchor.constraint(equalTo: sidebar.trailingAnchor),
            serverScroll.bottomAnchor.constraint(equalTo: sideBtns.topAnchor, constant: -8),
            serverListStack.topAnchor.constraint(equalTo: serverScroll.body.topAnchor),
            serverListStack.leadingAnchor.constraint(equalTo: serverScroll.body.leadingAnchor, constant: 10),
            serverListStack.trailingAnchor.constraint(equalTo: serverScroll.body.trailingAnchor, constant: -10),
            serverListStack.bottomAnchor.constraint(lessThanOrEqualTo: serverScroll.body.bottomAnchor),
            sideBtns.leadingAnchor.constraint(equalTo: sidebar.leadingAnchor, constant: 12),
            sideBtns.trailingAnchor.constraint(equalTo: sidebar.trailingAnchor, constant: -12),
            sideBtns.bottomAnchor.constraint(equalTo: sidebar.bottomAnchor, constant: -12),
            addServerBtn.widthAnchor.constraint(equalTo: sideBtns.widthAnchor),
            launchers.widthAnchor.constraint(equalTo: sideBtns.widthAnchor),
        ])

        // 顶部标题
        headerName.font = .systemFont(ofSize: 20, weight: .semibold)
        headerName.lineBreakMode = .byTruncatingTail
        headerName.maximumNumberOfLines = 1
        headerName.cell?.usesSingleLineMode = true
        headerName.cell?.truncatesLastVisibleLine = true
        headerName.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        headerSub.font = .systemFont(ofSize: 12)
        headerSub.textColor = .secondaryLabelColor
        headerSub.lineBreakMode = .byTruncatingTail
        headerSub.maximumNumberOfLines = 1
        headerSub.cell?.usesSingleLineMode = true
        headerSub.cell?.truncatesLastVisibleLine = true
        headerSub.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        let headerStack = NSStackView(views: [headerName, headerSub])
        headerStack.orientation = .vertical
        headerStack.alignment = .leading
        headerStack.spacing = 2
        headerStack.translatesAutoresizingMaskIntoConstraints = false
        main.addSubview(headerStack)

        // 状态胶囊
        statusPill.fillColor = Theme.hover
        statusPill.radius = 12
        statusPill.applyColors()
        statusPill.translatesAutoresizingMaskIntoConstraints = false
        main.addSubview(statusPill)
        statusDot.fillColor = .tertiaryLabelColor
        statusDot.radius = 3.5
        statusDot.applyColors()
        statusDot.translatesAutoresizingMaskIntoConstraints = false
        statusPill.addSubview(statusDot)
        statusLabel.font = .systemFont(ofSize: 12, weight: .medium)
        statusLabel.translatesAutoresizingMaskIntoConstraints = false
        statusPill.addSubview(statusLabel)
        NSLayoutConstraint.activate([
            statusPill.trailingAnchor.constraint(equalTo: main.trailingAnchor, constant: -24),
            statusPill.centerYAnchor.constraint(equalTo: headerStack.centerYAnchor),
            statusPill.heightAnchor.constraint(equalToConstant: 24),
            statusDot.leadingAnchor.constraint(equalTo: statusPill.leadingAnchor, constant: 10),
            statusDot.centerYAnchor.constraint(equalTo: statusPill.centerYAnchor),
            statusDot.widthAnchor.constraint(equalToConstant: 7),
            statusDot.heightAnchor.constraint(equalToConstant: 7),
            statusLabel.leadingAnchor.constraint(equalTo: statusDot.trailingAnchor, constant: 6),
            statusLabel.trailingAnchor.constraint(equalTo: statusPill.trailingAnchor, constant: -10),
            statusLabel.centerYAnchor.constraint(equalTo: statusPill.centerYAnchor),
        ])

        // 操作按钮
        // 「更多」用和普通按钮一致的自绘胶囊，点开二级菜单
        let moreBtn = pill("更多 ▾", #selector(onMoreMenu(_:)))
        buildMoreMenu()

        let startTunnelBtn = pill("启动", #selector(onStart))
        startTunnelBtn.fill = Theme.accentSoft
        startTunnelBtn.labelColor = Theme.menuGreen
        startTunnelBtn.applyStyle()
        tunnelActionButtons = [
            startTunnelBtn,
            pill("停止", #selector(onStop)),
            pill("重启", #selector(onRestart)),
        ]
        let forwardingLabel = NSTextField(labelWithString: "端口映射")
        forwardingLabel.font = .systemFont(ofSize: 12, weight: .medium)
        portForwardingSwitch.controlSize = .small
        portForwardingSwitch.target = self
        portForwardingSwitch.action = #selector(onTogglePortForwarding(_:))
        portForwardingSwitch.setAccessibilityLabel("当前服务器端口映射开关")
        portForwardingSwitch.toolTip = "关闭后停止常驻 SSH 反向隧道并取消开机自启；远程工作区 SSH 不受影响。"
        let forwardingControls = NSStackView(views: [forwardingLabel, portForwardingSwitch])
        forwardingControls.orientation = .horizontal
        forwardingControls.alignment = .centerY
        forwardingControls.spacing = 6

        let actions = NSStackView(views: tunnelActionButtons.map { $0 as NSView } + [
            pill("刷新状态", #selector(onRefresh)),
            moreBtn,
            forwardingControls,
        ])
        actions.orientation = .horizontal
        actions.alignment = .centerY
        actions.spacing = 8
        actions.setCustomSpacing(12, after: moreBtn)
        actions.translatesAutoresizingMaskIntoConstraints = false
        main.addSubview(actions)

        // 分段控件
        segmented.target = self
        segmented.action = #selector(onSegmentChanged)
        segmented.segmentStyle = .rounded
        segmented.font = .systemFont(ofSize: 12, weight: .medium)
        segmented.selectedSegment = 0
        segmented.translatesAutoresizingMaskIntoConstraints = false
        main.addSubview(segmented)

        // 内容容器
        tabHost.translatesAutoresizingMaskIntoConstraints = false
        main.addSubview(tabHost)
        tabBoxes = [makeTunnelTab(), makeReportTab(), makeSetupTab(), makeSyncTab(), makeWorkspaceTab(), makeSessionTab()]
        showTab(at: 0)

        actionLabel.font = .systemFont(ofSize: 12)
        actionLabel.textColor = .secondaryLabelColor
        actionLabel.lineBreakMode = .byTruncatingTail
        actionLabel.maximumNumberOfLines = 1
        actionLabel.cell?.usesSingleLineMode = true
        actionLabel.cell?.truncatesLastVisibleLine = true
        actionLabel.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        actionLabel.translatesAutoresizingMaskIntoConstraints = false
        main.addSubview(actionLabel)

        NSLayoutConstraint.activate([
            headerStack.topAnchor.constraint(equalTo: main.topAnchor, constant: 22),
            headerStack.leadingAnchor.constraint(equalTo: main.leadingAnchor, constant: 24),
            headerStack.trailingAnchor.constraint(lessThanOrEqualTo: statusPill.leadingAnchor, constant: -12),
            actions.topAnchor.constraint(equalTo: headerStack.bottomAnchor, constant: 16),
            actions.leadingAnchor.constraint(equalTo: main.leadingAnchor, constant: 24),
            segmented.topAnchor.constraint(equalTo: actions.bottomAnchor, constant: 14),
            segmented.leadingAnchor.constraint(equalTo: main.leadingAnchor, constant: 24),
            segmented.trailingAnchor.constraint(lessThanOrEqualTo: main.trailingAnchor, constant: -24),
            tabHost.topAnchor.constraint(equalTo: segmented.bottomAnchor, constant: 10),
            tabHost.leadingAnchor.constraint(equalTo: main.leadingAnchor, constant: 24),
            tabHost.trailingAnchor.constraint(equalTo: main.trailingAnchor, constant: -24),
            tabHost.bottomAnchor.constraint(equalTo: actionLabel.topAnchor, constant: -10),
            actionLabel.leadingAnchor.constraint(equalTo: main.leadingAnchor, constant: 24),
            actionLabel.trailingAnchor.constraint(equalTo: main.trailingAnchor, constant: -24),
            actionLabel.bottomAnchor.constraint(equalTo: main.bottomAnchor, constant: -14),
        ])
    }

    func showTab(at index: Int) {
        let tab = tabBoxes[index]
        guard tab.superview !== tabHost else { return }
        tabHost.subviews.forEach { $0.removeFromSuperview() }
        tab.translatesAutoresizingMaskIntoConstraints = false
        tabHost.addSubview(tab)
        NSLayoutConstraint.activate([
            tab.topAnchor.constraint(equalTo: tabHost.topAnchor, constant: 12),
            tab.leadingAnchor.constraint(equalTo: tabHost.leadingAnchor, constant: 12),
            tab.trailingAnchor.constraint(equalTo: tabHost.trailingAnchor, constant: -12),
            tab.bottomAnchor.constraint(equalTo: tabHost.bottomAnchor, constant: -12),
        ])
    }
}
