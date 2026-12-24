import Cocoa

enum WorkspaceSandbox: String, CaseIterable {
    case workspaceWrite = "workspace-write"
    case readOnly = "read-only"
    case fullAccess = "full-access"

    var pickerLabel: String {
        let note = self == .fullAccess ? "可按远端账号权限执行命令" : "禁止执行命令"
        return "\(label) (\(rawValue)) · \(note)"
    }

    var label: String {
        switch self {
        case .workspaceWrite: return "工作区写"
        case .readOnly: return "只读"
        case .fullAccess: return "全放行"
        }
    }
}

final class RemoteDirPickerController: NSWindowController, NSTableViewDataSource, NSTableViewDelegate, NSTextFieldDelegate {
    private let client: WorkspaceClient
    private let server: SavedServer
    private let mirrorRoot: String
    private let onCreate: (String, String) -> Void
    private var home = "/"
    private var folder: String?
    private var entries: [RemoteDirEntry] = []
    private var loading = false

    private let pathField = NSTextField(string: "/")
    private let goButton = NSButton(title: "前往", target: nil, action: nil)
    private let upButton = NSButton(title: "上级目录", target: nil, action: nil)
    private let refreshButton = NSButton(title: "刷新", target: nil, action: nil)
    private let table = NSTableView()
    private let sandbox = NSPopUpButton(frame: .zero, pullsDown: false)
    private let remotePreview = NSTextField(labelWithString: "")
    private let localPreview = NSTextField(labelWithString: "")
    private let feedback = NSTextField(labelWithString: "")
    private let createButton = NSButton(title: "创建镜像", target: nil, action: nil)
    private let cancelButton = NSButton(title: "取消", target: nil, action: nil)

    init(server: SavedServer, mirrorRoot: String, client: WorkspaceClient,
         onCreate: @escaping (String, String) -> Void) {
        self.client = client
        self.server = server
        self.mirrorRoot = mirrorRoot
        self.onCreate = onCreate
        let sheet = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 760, height: 470),
                             styleMask: [.titled], backing: .buffered, defer: false)
        sheet.title = "新建远端镜像 · \(server.name)"
        super.init(window: sheet)
        buildContent(in: sheet)
    }

    required init?(coder: NSCoder) { fatalError() }

    func loadHome() {
        loading = true
        showFeedback("正在读取远端主目录…")
        updateSelection()
        client.resolveRemoteHome(probeHost: server.probeHost) { [weak self] path in
            guard let self, self.window?.sheetParent != nil else { return }
            self.home = path
            self.load(path)
        }
    }

    private func buildContent(in sheet: NSWindow) {
        for (button, action) in [(goButton, #selector(go)), (upButton, #selector(goUp)),
                                 (refreshButton, #selector(refresh)), (createButton, #selector(confirm)),
                                 (cancelButton, #selector(cancel))] {
            button.target = self
            button.action = action
        }
        createButton.keyEquivalent = "\r"
        cancelButton.keyEquivalent = "\u{1b}"
        pathField.target = self
        pathField.action = #selector(go)
        pathField.delegate = self
        pathField.setAccessibilityLabel("远端绝对路径")
        pathField.font = .monospacedSystemFont(ofSize: 12, weight: .regular)
        pathField.cell?.usesSingleLineMode = true
        pathField.setContentHuggingPriority(.defaultLow, for: .horizontal)
        pathField.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        sandbox.addItems(withTitles: WorkspaceSandbox.allCases.map(\.pickerLabel))
        sandbox.setAccessibilityLabel("权限围栏")
        sandbox.toolTip = "工作区写只约束文件写入，不限制读取。全放行按远端账号权限执行命令，可访问工作区外路径。"

        for label in [remotePreview, localPreview, feedback] {
            label.font = .systemFont(ofSize: 12)
            label.textColor = Theme.mutedText
            label.lineBreakMode = .byTruncatingMiddle
            label.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        }

        let pathBar = workspaceHorizontal([pathField, goButton, upButton, refreshButton])
        let permissionRow = workspaceHorizontal([NSTextField(labelWithString: "权限围栏"), sandbox])
        let footer = workspaceHorizontal([feedback, NSView(), cancelButton, createButton])
        let list = makeDirectoryList()
        let root = NSStackView(views: [pathBar, list, permissionRow, remotePreview, localPreview, footer])
        root.orientation = .vertical
        root.alignment = .leading
        root.spacing = 10
        root.setCustomSpacing(4, after: remotePreview)

        [goButton, upButton, refreshButton, cancelButton, createButton].forEach(styleSheetButton)
        let content = installWindowMaterial(in: sheet, material: .sheet)
        root.translatesAutoresizingMaskIntoConstraints = false
        content.addSubview(root)
        NSLayoutConstraint.activate([
            root.leadingAnchor.constraint(equalTo: content.leadingAnchor, constant: 18),
            root.trailingAnchor.constraint(equalTo: content.trailingAnchor, constant: -18),
            root.topAnchor.constraint(equalTo: content.topAnchor, constant: 16),
            root.bottomAnchor.constraint(equalTo: content.bottomAnchor, constant: -16),
            pathBar.widthAnchor.constraint(equalTo: root.widthAnchor),
            list.widthAnchor.constraint(equalTo: root.widthAnchor),
            footer.widthAnchor.constraint(equalTo: root.widthAnchor),
            remotePreview.widthAnchor.constraint(lessThanOrEqualTo: root.widthAnchor),
            localPreview.widthAnchor.constraint(lessThanOrEqualTo: root.widthAnchor),
        ])
        sheet.initialFirstResponder = pathField
        updateSelection()
    }

    private func makeDirectoryList() -> NSScrollView {
        for (id, title, width) in [("name", "名称", 500.0), ("type", "类型", 90.0), ("size", "大小", 96.0)] {
            let column = NSTableColumn(identifier: NSUserInterfaceItemIdentifier(id))
            column.title = title
            column.width = width
            table.addTableColumn(column)
        }
        table.columnAutoresizingStyle = .firstColumnOnlyAutoresizingStyle
        table.backgroundColor = .clear
        table.rowHeight = 24
        table.dataSource = self
        table.delegate = self
        table.target = self
        table.doubleAction = #selector(enterDirectory)
        table.setAccessibilityLabel("远端目录内容")
        let scroll = BorderedScrollView()
        scroll.drawsBackground = false
        scroll.documentView = table
        scroll.hasVerticalScroller = true
        return scroll
    }

    private var selectedPath: String? {
        guard let folder, pathField.stringValue == folder else { return nil }
        let row = table.selectedRow
        guard entries.indices.contains(row), entries[row].type == "directory" else { return folder }
        return Self.absolutePath((folder == "/" ? "" : folder) + "/" + entries[row].name, home: home)
    }

    static func absolutePath(_ input: String, home: String) -> String? {
        let path = input == "~" || input.hasPrefix("~/") ? home + input.dropFirst() : input
        guard path.hasPrefix("/"), !path.unicodeScalars.contains(where: { $0.value < 32 }) else { return nil }
        var components: [Substring] = []
        for part in path.split(separator: "/") where part != "." {
            if part == ".." { _ = components.popLast() }
            else { components.append(part) }
        }
        return "/" + components.joined(separator: "/")
    }

    private func load(_ input: String) {
        guard let path = Self.absolutePath(input, home: home) else {
            showFeedback("请输入远端绝对路径，如 /home/user/project。")
            return
        }
        pathField.stringValue = path
        loading = true
        showFeedback("正在读取目录…")
        updateSelection()
        client.request([RemoteDirEntry].self, ["list-remote", "--host=\(server.probeHost)", "--path", path],
                       timeout: 40) { [weak self] result in
            guard let self, self.window?.sheetParent != nil else { return }
            self.loading = false
            switch result {
            case .success(let entries):
                self.folder = path
                self.entries = entries.sorted { a, b in
                    if (a.type == "directory") != (b.type == "directory") { return a.type == "directory" }
                    return a.name.localizedStandardCompare(b.name) == .orderedAscending
                }
                self.table.deselectAll(nil)
                self.table.reloadData()
                if !self.entries.isEmpty { self.table.scrollRowToVisible(0) }
                self.showFeedback(self.entries.isEmpty ? "目录为空" : "")
            case .failure(let error):
                self.showFeedback("读取失败：\(error.localizedDescription)")
            }
            self.updateSelection()
        }
    }

    private func showFeedback(_ text: String) {
        feedback.stringValue = text
        feedback.toolTip = text
    }

    private func updateSelection() {
        pathField.isEnabled = !loading
        goButton.isEnabled = !loading
        upButton.isEnabled = !loading && folder != nil && folder != "/"
        refreshButton.isEnabled = !loading
        table.isEnabled = !loading && pathField.stringValue == folder
        let path = selectedPath
        createButton.isEnabled = !loading && path != nil
        remotePreview.stringValue = path.map { "远端  \(server.probeHost):\($0)" } ?? "远端  —"
        localPreview.stringValue = path.map { path in
            let name = "remote-\(mirrorSegment(server.name))-\(mirrorSegment(path.split(separator: "/").last.map(String.init) ?? ""))"
            let destination = URL(fileURLWithPath: mirrorRoot).appendingPathComponent(name).path
            return "本机预计  \(destination)"
        } ?? "本机预计  —"
        remotePreview.toolTip = remotePreview.stringValue
        localPreview.toolTip = localPreview.stringValue + "\n名称冲突时会添加后缀。"
    }

    private func mirrorSegment(_ value: String) -> String {
        let substituted = value.replacingOccurrences(of: "[^A-Za-z0-9_-]+", with: "-", options: .regularExpression)
        let segment = substituted.trimmingCharacters(in: CharacterSet(charactersIn: "-_")).prefix(80)
        return segment.isEmpty ? "root" : String(segment)
    }

    func numberOfRows(in tableView: NSTableView) -> Int { entries.count }

    func tableView(_ tableView: NSTableView, shouldSelectRow row: Int) -> Bool {
        !loading && entries[row].type == "directory"
    }

    func tableView(_ tableView: NSTableView, viewFor tableColumn: NSTableColumn?, row: Int) -> NSView? {
        let entry = entries[row]
        let text: String
        switch tableColumn?.identifier.rawValue {
        case "type":
            text = ["directory": "目录", "file": "文件", "symlink": "链接"][entry.type] ?? "其他"
        case "size":
            text = entry.type == "directory" ? "—" : (entry.size.map(WorkspaceSizeFormatting.bytes) ?? "—")
        default:
            text = entry.name
        }
        let label = NSTextField(labelWithString: text)
        label.font = .systemFont(ofSize: 12)
        label.textColor = entry.type == "directory" ? .labelColor : .secondaryLabelColor
        label.lineBreakMode = .byTruncatingMiddle
        label.toolTip = text
        return label
    }

    func tableViewSelectionDidChange(_ notification: Notification) { updateSelection() }
    func controlTextDidChange(_ notification: Notification) { updateSelection() }

    @objc private func go() { load(pathField.stringValue) }
    @objc private func refresh() { load(folder ?? pathField.stringValue) }

    @objc private func goUp() {
        guard let folder, folder != "/" else { return }
        load(folder + "/..")
    }

    @objc private func enterDirectory() {
        let row = table.clickedRow
        guard !loading, entries.indices.contains(row), entries[row].type == "directory", let folder else { return }
        load((folder == "/" ? "" : folder) + "/" + entries[row].name)
    }

    @objc private func cancel() {
        guard let sheet = window else { return }
        sheet.sheetParent?.endSheet(sheet)
    }

    @objc private func confirm() {
        guard createButton.isEnabled, let path = selectedPath else { return }
        let mode = WorkspaceSandbox.allCases[sandbox.indexOfSelectedItem]
        cancel()
        onCreate(path, mode.rawValue)
    }
}
