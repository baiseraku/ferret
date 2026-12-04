import Cocoa

private final class WorkspaceListDocument: AdaptiveView {
    override var isFlipped: Bool { true }
}

/// 工作区页：双列 Bento 概览卡 + 远端镜像卡片列表。
final class WorkspaceSettingsView: NSView {
    let bento: WorkspaceBentoView
    var scope: NSPopUpButton { bento.scope }
    let showAll = NSButton(checkboxWithTitle: "显示全部服务器镜像", target: nil, action: nil)
    private let createMirror: NSButton
    private let clearAll: NSButton
    private let list = NSStackView()
    private var rows: [String: MainWorkspaceRowView] = [:]

    init(target: AppDelegate) {
        bento = WorkspaceBentoView(target: target)
        createMirror = makeTintButton("新建远端镜像", symbol: "plus", target: target,
                                      action: #selector(AppDelegate.onNewRemoteWorkspace),
                                      fill: Theme.primaryFill, label: .white, height: 26,
                                      tooltip: "从远端目录创建新的本机镜像")
        clearAll = makeTintButton("清空全部缓存", symbol: "eraser", target: target,
                                  action: #selector(AppDelegate.onClearAllWorkspaceCaches),
                                  fill: .clear, label: Theme.mutedText, height: 26,
                                  tooltip: "清空全部镜像的本机缓存，远端文件保留")
        super.init(frame: .zero)

        showAll.target = target
        showAll.action = #selector(AppDelegate.reloadWorkspaceList)
        showAll.font = .systemFont(ofSize: 12)
        let listTitle = makeLabel("远端镜像列表", size: 13, weight: .semibold)
        listTitle.setContentCompressionResistancePriority(.defaultHigh, for: .horizontal)
        let listToolbar = NSStackView(views: [listTitle, NSView(), showAll, clearAll, createMirror])
        listToolbar.orientation = .horizontal
        listToolbar.alignment = .centerY
        listToolbar.spacing = 8

        let scroll = NSScrollView()
        scroll.drawsBackground = false
        scroll.hasVerticalScroller = true
        scroll.autohidesScrollers = true
        scroll.scrollerStyle = .overlay
        scroll.borderType = .noBorder
        scroll.translatesAutoresizingMaskIntoConstraints = false
        let document = WorkspaceListDocument()
        document.fillColor = Theme.windowBG
        document.applyColors()
        scroll.documentView = document
        document.translatesAutoresizingMaskIntoConstraints = false
        list.orientation = .vertical
        list.alignment = .leading
        list.spacing = 8
        list.translatesAutoresizingMaskIntoConstraints = false
        document.addSubview(list)

        let listSection = NSStackView(views: [listToolbar, scroll])
        listSection.orientation = .vertical
        listSection.alignment = .leading
        listSection.spacing = 8

        let sections = NSStackView(views: [bento, listSection])
        sections.orientation = .vertical
        sections.alignment = .leading
        sections.spacing = 14
        sections.distribution = .fill
        bento.setContentHuggingPriority(.required, for: .vertical)
        listSection.setContentHuggingPriority(.defaultLow, for: .vertical)
        scroll.setContentHuggingPriority(.defaultLow, for: .vertical)
        sections.translatesAutoresizingMaskIntoConstraints = false
        addSubview(sections)
        NSLayoutConstraint.activate([
            sections.leadingAnchor.constraint(equalTo: leadingAnchor),
            sections.trailingAnchor.constraint(equalTo: trailingAnchor),
            sections.topAnchor.constraint(equalTo: topAnchor),
            sections.bottomAnchor.constraint(equalTo: bottomAnchor),
            bento.widthAnchor.constraint(equalTo: sections.widthAnchor),
            listSection.widthAnchor.constraint(equalTo: sections.widthAnchor),
            listToolbar.widthAnchor.constraint(equalTo: listSection.widthAnchor),
            scroll.widthAnchor.constraint(equalTo: listSection.widthAnchor),
            scroll.heightAnchor.constraint(greaterThanOrEqualToConstant: 80),
            document.leadingAnchor.constraint(equalTo: scroll.contentView.leadingAnchor),
            document.topAnchor.constraint(equalTo: scroll.contentView.topAnchor),
            document.widthAnchor.constraint(equalTo: scroll.contentView.widthAnchor),
            list.leadingAnchor.constraint(equalTo: document.leadingAnchor),
            list.trailingAnchor.constraint(equalTo: document.trailingAnchor),
            list.topAnchor.constraint(equalTo: document.topAnchor, constant: 2),
            list.bottomAnchor.constraint(equalTo: document.bottomAnchor, constant: -10),
        ])
    }

    required init?(coder: NSCoder) { fatalError() }

    func reload(_ workspaces: [RemoteWorkspace], target: AppDelegate) {
        bento.showRoot(target.config.workspaceMirrorRoot)
        bento.selectScope(target.config.workspaceMagpieScope == "project" ? 1 : 0)
        list.arrangedSubviews.forEach { $0.removeFromSuperview() }
        rows.removeAll()
        for workspace in workspaces {
            let row = MainWorkspaceRowView(workspace, target: target)
            rows[workspace.localPath] = row
            list.addArrangedSubview(row)
            row.widthAnchor.constraint(equalTo: list.widthAnchor).isActive = true
        }
        if workspaces.isEmpty {
            let message = target.config.servers.isEmpty ? "还没有服务器，添加后即可创建远端镜像" : "这台服务器还没有远端镜像"
            let label = makeLabel(message, color: Theme.mutedText)
            list.addArrangedSubview(label)
            label.heightAnchor.constraint(equalToConstant: 50).isActive = true
            label.widthAnchor.constraint(lessThanOrEqualTo: list.widthAnchor).isActive = true
        }
        updateControls(target)
    }

    func updateSizes(_ stats: [MirrorStats]?, error: String? = nil) {
        bento.showTotal(stats, error: error)
        let byPath = Dictionary(stats?.map { ($0.mirrorPath, $0) } ?? [], uniquingKeysWith: { first, _ in first })
        for (path, row) in rows { row.showStats(byPath[path], failed: error != nil) }
    }

    func showMagpie(_ status: MagpieStatus?, error: String? = nil) {
        bento.showMagpie(status, error: error)
    }

    func updateControls(_ target: AppDelegate) {
        let idle = !target.workspaceBusy
        bento.updateControls(target)
        createMirror.isEnabled = idle && target.current != nil
        createMirror.toolTip = target.current == nil ? "添加服务器后才能创建远端镜像" : "从远端目录创建新的本机镜像"
        clearAll.isEnabled = idle && !(target.config.workspaces ?? []).isEmpty
        for row in rows.values { row.setBusy(!idle) }
    }
}
