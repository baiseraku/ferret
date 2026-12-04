import Cocoa

/// Shared confirmation/result alert rendering: capped text or a scrolling area.
enum SessionAlertPresenter {
    static func configure(_ alert: NSAlert, summary: String, lines: [String]) {
        guard !lines.isEmpty else {
            alert.informativeText = summary
            return
        }
        if SessionDeletionPlan.needsScroll(lines) {
            alert.informativeText = summary
            alert.accessoryView = detailScroll(lines)
        } else {
            alert.informativeText = lines.joined(separator: "\n")
        }
    }

    static func detailScroll(_ lines: [String],
                             size: NSSize = NSSize(width: 480, height: 220)) -> NSScrollView {
        let scroll = NSScrollView(frame: NSRect(origin: .zero, size: size))
        scroll.hasVerticalScroller = true
        scroll.borderType = .bezelBorder
        scroll.drawsBackground = false
        let text = NSTextView(frame: NSRect(origin: .zero, size: size))
        text.isEditable = false
        text.isSelectable = true
        text.font = .monospacedSystemFont(ofSize: 11, weight: .regular)
        text.textColor = .labelColor
        text.backgroundColor = Theme.windowBG
        text.textContainerInset = NSSize(width: 8, height: 8)
        text.string = lines.joined(separator: "\n")
        text.minSize = NSSize(width: 0, height: size.height)
        text.maxSize = NSSize(width: CGFloat.greatestFiniteMagnitude,
                              height: CGFloat.greatestFiniteMagnitude)
        text.isVerticallyResizable = true
        text.isHorizontallyResizable = false
        text.textContainer?.widthTracksTextView = true
        text.autoresizingMask = [.width]
        scroll.documentView = text
        return scroll
    }
}
