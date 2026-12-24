import Cocoa

func selectBoardView(_ page: HelperDashboard, active: Bool) {
    page.displayMode.selectedSegment = active ? 1 : 0
    page.displayMode.sendAction(page.displayMode.action, to: page.displayMode.target)
}

func sampleBoard(now: Double) -> ProgressBoard {
    ProgressBoard(choices: [.init(id: "first", title: "数据分析 · t1"),
                            .init(id: "other", title: "项目审查 · t8")], selected: "first",
                  notes: [
                    .init(sender: "supervisor", name: "主 Agent", body: "按样本编号核对两批数据。请把缺失项单独列出。", stamp: now - 420),
                    .init(sender: "t20", name: "数据核对", body: "两批样本已核对，找到了 3 条缺失记录。清单保存在 missing.csv。", stamp: now - 200),
                    .init(sender: "t21", name: "日志排查", body: "已确认 3 条缺失记录都来自第二批导入，正在核对原始文件。", stamp: now - 60)
                  ], bytes: 525, limit: 5000)
}

func runBoardViewTests() {
    let page = HelperDashboard()
    let now = Date().timeIntervalSince1970
    let parent = Collaboration.Member(id: "t1", name: "主会话", state: "idle", model: "codex",
                                      effort: nil, address: "t1", canSend: true, createdAt: now - 4000)
    let group = Collaboration.Team(key: "work", team: "1 个 Agent", project: "/Demo", members: [], leader: parent)
    var data = Collaboration(groups: [group], notes: [], key: "work", launch: false, core: "online")
    page.setFrameSize(NSSize(width: 534, height: 460))
    page.display(data)
    page.layoutSubtreeIfNeeded()
    page.message.stringValue = "草稿"
    let pinned = now - 600
    page.diagram.timeline.move(to: pinned)
    precondition(page.board.isHidden && !page.diagram.isHidden && !page.latest.isHidden)
    selectBoardView(page, active: true)
    data.board = sampleBoard(now: now)
    page.display(data)
    for size in [NSSize(width: 534, height: 460), NSSize(width: 754, height: 700)] {
        page.setFrameSize(size)
        page.layoutSubtreeIfNeeded()
        precondition(!page.board.isHidden && page.diagram.isHidden && page.diagram.timeline.isHidden && page.latest.isHidden)
        precondition(page.board.frame.minY == page.diagram.frame.minY)
        precondition(page.board.frame.maxY < page.caption.frame.minY && !page.history.isHidden)
        precondition(page.board.picker.numberOfItems == 2 && page.board.empty.isHidden)
        precondition(!page.displayMode.frame.intersects(page.launch.frame))
        precondition(!page.displayMode.frame.intersects(page.title.frame))
        precondition(!page.board.usage.frame.intersects(page.board.picker.frame))
        precondition(page.board.usage.stringValue.hasSuffix("/ 5 KB"))
    }
    let picker = page.board.picker
    picker.selectItem(at: 1)
    picker.sendAction(picker.action, to: picker.target)
    precondition(page.board.selected == "other" && !page.board.empty.isHidden && page.board.usage.isHidden)
    precondition(page.graph.selected == "t1" && page.message.stringValue == "草稿")
    data.board?.selected = "other"
    data.board?.notes = []
    page.display(data)
    precondition(page.board.empty.stringValue == "暂无共享留言" && !page.board.usage.isHidden)
    selectBoardView(page, active: false)
    precondition(!page.diagram.isHidden && !page.latest.isHidden && page.diagram.timeline.pinnedEnd == pinned)
    precondition(page.message.stringValue == "草稿" && page.board.isHidden)
    selectBoardView(page, active: true)
    page.display(Collaboration(groups: [], notes: [], key: nil, launch: false, mode: .desktop))
    precondition(!page.board.empty.isHidden && page.board.picker.isHidden)
    page.display(Collaboration(groups: [], notes: [], key: nil, launch: false, mode: .native))
    precondition(page.board.isHidden && page.displayMode.isHidden && page.diagram.isHidden)
    print("PASS: board view, drafts, timeline position, family picker and empty state")
}
