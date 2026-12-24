import Cocoa

extension HelperDashboard {
    func layoutContent() {
        let w = bounds.width - 20
        let h = bounds.height
        guard w > 300, h > 220 else { return }
        title.frame = NSRect(x: 10, y: 0, width: 108, height: 30)
        displayMode.frame = NSRect(x: 124, y: 3, width: 172, height: 25)
        let checkWidth = ceil(launch.intrinsicContentSize.width) + 6
        launch.frame = NSRect(x: w + 10 - checkWidth, y: 4, width: checkWidth, height: 22)
        let availableLabel = launch.frame.minX - displayMode.frame.maxX - 18
        recovery.isHidden = displayMode.isHidden || availableLabel < recovery.intrinsicContentSize.width
        recovery.frame = NSRect(x: displayMode.frame.maxX + 8, y: 7, width: max(0, availableLabel), height: 20)
        let sliderWidth = min(318, max(260, w * 0.52))
        mode.frame = NSRect(x: 10, y: 39, width: sliderWidth, height: 30)
        teams.frame = NSRect(x: sliderWidth + 19, y: 41, width: w - sliderWidth - 7, height: 26)
        placeholder.frame = NSRect(x: 10, y: (h - 82) / 2, width: w, height: 130)
        let bar: CGFloat = diagram.timeline.hasHistory ? 24 : 0
        let available = min(h - 256 - bar, floor((h - 104) * 0.64))
        graph.spacing = h < 500 ? 48 : 52
        if graph.leader != nil && h < 500 { graph.spacing = 41 }
        let rows = floor((available - graph.headerHeight) / graph.spacing)
        let height = min(graph.requiredHeight, max(126, rows * graph.spacing + graph.headerHeight))
        diagram.frame = NSRect(x: 10, y: 76, width: w, height: height)
        graph.setFrameSize(NSSize(width: diagram.contentSize.width, height: graph.requiredHeight))
        diagram.timeline.frame = NSRect(x: 10, y: diagram.frame.maxY + 6, width: w - 84, height: 13)
        latest.frame = NSRect(x: w - 65, y: diagram.frame.maxY + 2, width: 78, height: 23)
        let boardHeight = max(126, min(h - 256, floor((h - 104) * 0.64)))
        board.frame = NSRect(x: 10, y: diagram.frame.minY, width: w, height: boardHeight)
        let y = (showingBoard ? board.frame.maxY : diagram.frame.maxY + bar) + 9
        divider.frame = NSRect(x: 10, y: y, width: w, height: 1)
        if !placeholder.isHidden {
            status.frame = NSRect(x: 10, y: h - 36, width: w, height: 20)
            return
        }
        caption.frame = NSRect(x: 10, y: y + 12, width: 100, height: 19)
        status.frame = NSRect(x: 110, y: y + 12, width: w - 100, height: 19)
        history.frame = NSRect(x: 10, y: y + 34, width: w, height: max(0, h - y - 82))
        cards.resize()
        recipients.frame = NSRect(x: 8, y: h - 38, width: 145, height: 26)
        message.frame = NSRect(x: 158, y: h - 38, width: w - 234, height: 26)
        send.frame = NSRect(x: w - 66, y: h - 39, width: 76, height: 28)
    }
}
