import AppKit

final class PreviewAnnotationToolbar: NSView {
    enum Action: Int, CaseIterable {
        case undo, redo, clear, cancel, done
    }

    private var tools: [PreviewAnnotationTool: TintButton] = [:]
    private var colors: [PreviewAnnotationColor: AnnotationSwatch] = [:]
    private var actions: [Action: TintButton] = [:]
    var onTool: ((PreviewAnnotationTool) -> Void)?
    var onColor: ((PreviewAnnotationColor) -> Void)?
    var onAction: ((Action) -> Void)?

    init() {
        super.init(frame: .zero)
        let toolGroup = PreviewAnnotationTool.allCases.enumerated().map { index, tool in
            let info = tool.presentation
            let button = makeIconButton(info.symbol, tooltip: info.label, target: self, action: #selector(toolClicked(_:)))
            button.tag = index
            tools[tool] = button
            let plate = GlassPlate(radius: GlassRadius.button, fill: .clear, stroke: .clear)
            pinView(button, in: plate, horizontal: 0, vertical: 0)
            return plate
        }
        let palette = PreviewAnnotationColor.allCases.enumerated().map { index, color in
            let button = AnnotationSwatch(color: color, target: self, action: #selector(colorClicked(_:)))
            button.tag = index
            colors[color] = button
            return button
        }
        let swatchGroup = GlassPlate(radius: GlassRadius.button)
        pinView(workspaceHorizontal(palette, spacing: 1), in: swatchGroup, horizontal: 3, vertical: 0)

        let history = [
            icon(.undo, "arrow.uturn.backward", "撤回 ⌘Z"),
            icon(.redo, "arrow.uturn.forward", "重做 ⇧⌘Z"),
            icon(.clear, "eraser", "清空当前标注"),
        ]
        let cancel = makeTintButton("取消", target: self, action: #selector(actionClicked(_:)), tooltip: "取消 Esc")
        let done = makeTintButton("完成", target: self, action: #selector(actionClicked(_:)),
                                  label: .white, tooltip: "完成 ⌘↩")
        actions[.cancel] = cancel
        actions[.done] = done
        cancel.tag = Action.cancel.rawValue
        done.tag = Action.done.rawValue

        let row = workspaceHorizontal([
            glassGroup(toolGroup, spacing: 3), swatchGroup, glassGroup(history, spacing: 3),
            glassGroup([glassControl(cancel), glassControl(done, tint: Theme.accent)], spacing: 4),
        ], spacing: 8)
        pinView(row, in: self, horizontal: 0, vertical: 0)
        setAccessibilityRole(.toolbar)
        setAccessibilityLabel("标注工具")
    }

    required init?(coder: NSCoder) { fatalError() }

    private func icon(_ action: Action, _ symbol: String, _ label: String) -> NSView {
        let button = makeIconButton(symbol, tooltip: label, target: self, action: #selector(actionClicked(_:)))
        button.tag = action.rawValue
        actions[action] = button
        return glassControl(button)
    }

    func render(_ draft: PreviewAnnotationDraft, pendingText: Bool, ready: Bool = true, isPDF: Bool = false) {
        for (tool, button) in tools {
            let selected = tool == draft.tool
            button.labelColor = selected ? Theme.accent : .labelColor
            button.fill = selected ? Theme.accentSoft : .clear
            button.setAccessibilityValue(selected ? 1 : 0)
        }
        for (color, button) in colors { button.selected = color == draft.color }
        actions[.undo]?.isEnabled = draft.canUndo
        actions[.redo]?.isEnabled = draft.canRedo
        actions[.clear]?.isEnabled = !draft.pages.isEmpty || pendingText
        actions[.done]?.isEnabled = ready && (!draft.pages.isEmpty || pendingText)
        if isPDF, !draft.annotatedPages.isEmpty {
            let detail = draft.annotatedPages.map { String($0 + 1) }.joined(separator: "、")
            actions[.done]?.toolTip = "完成并导出已标注的 \(draft.annotatedPages.count) 页（第 \(detail) 页） ⌘↩"
        } else {
            actions[.done]?.toolTip = ready ? "完成 ⌘↩" : "正在准备标注底图…"
        }
    }

    @objc private func toolClicked(_ sender: NSButton) { onTool?(PreviewAnnotationTool.allCases[sender.tag]) }
    @objc private func colorClicked(_ sender: NSButton) { onColor?(PreviewAnnotationColor.allCases[sender.tag]) }
    @objc private func actionClicked(_ sender: NSButton) {
        if let action = Action(rawValue: sender.tag) { onAction?(action) }
    }
}

private final class AnnotationSwatch: NSButton {
    private let color: PreviewAnnotationColor
    var selected = false {
        didSet {
            setAccessibilityValue(selected ? 1 : 0)
            needsDisplay = true
        }
    }

    init(color: PreviewAnnotationColor, target: AnyObject, action: Selector) {
        self.color = color
        super.init(frame: .zero)
        self.target = target
        self.action = action
        title = ""
        isBordered = false
        toolTip = color.label
        setAccessibilityLabel(color.label)
        translatesAutoresizingMaskIntoConstraints = false
        NSLayoutConstraint.activate([
            widthAnchor.constraint(equalToConstant: 21),
            heightAnchor.constraint(equalToConstant: 26),
        ])
    }

    required init?(coder: NSCoder) { fatalError() }

    override func draw(_ dirtyRect: NSRect) {
        super.draw(dirtyRect)
        let dot = NSBezierPath(ovalIn: NSRect(x: bounds.midX - 5.5, y: bounds.midY - 5.5, width: 11, height: 11))
        color.swatch.setFill()
        dot.fill()
        Theme.mutedText.withAlphaComponent(0.55).setStroke()
        dot.lineWidth = 0.65
        dot.stroke()
        if selected {
            Theme.accent.setStroke()
            let ring = NSBezierPath(ovalIn: NSRect(x: bounds.midX - 8.5, y: bounds.midY - 8.5,
                                                  width: 17, height: 17))
            ring.lineWidth = 1.5
            ring.stroke()
        }
    }
}
