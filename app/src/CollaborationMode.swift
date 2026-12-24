import Cocoa

enum CollaborationMode: String, Codable, CaseIterable {
    case native, desktop, herdr, t3code

    var label: String {
        switch self {
        case .native: return "原生"
        case .desktop: return "桌面端"
        case .herdr: return "Herdr"
        case .t3code: return "T3Code"
        }
    }

    var managed: Bool { self == .desktop || self == .herdr }
}

extension Collaboration {
    var selection: CollaborationMode { mode ?? (core == nil ? .desktop : .herdr) }
}

/// The thumb follows the drag. Only the final detent writes agent configuration.
final class CollaborationSlider: NSSlider {
    private let modes = CollaborationMode.allCases
    private var preview: CGFloat? { didSet { needsDisplay = true } }
    override var mouseDownCanMoveWindow: Bool { false }

    var selection: CollaborationMode {
        get { modes[Int(integerValue)] }
        set {
            integerValue = modes.firstIndex(of: newValue)!
            setAccessibilityValueDescription(newValue.label)
            needsDisplay = true
        }
    }

    init() {
        super.init(frame: .zero)
        minValue = 0
        maxValue = Double(modes.count - 1)
        numberOfTickMarks = modes.count
        allowsTickMarkValuesOnly = true
        isContinuous = false
        selection = .herdr
        identifier = NSUserInterfaceItemIdentifier("collaboration-mode")
        setAccessibilityLabel("协作模式")
        toolTip = "切到非 Herdr 档会关闭 Herdr Core 并中断其终端。原生和 T3Code 停用 Ferret 协作技能与专用 MCP。T3Code 使用 Ferret 启动本机 Agent，保留自定义路径。"
    }

    required init?(coder: NSCoder) { fatalError() }

    private var step: CGFloat { bounds.width / CGFloat(modes.count) }

    func position(at x: CGFloat) -> CGFloat {
        min(CGFloat(modes.count - 1), max(0, x / max(1, step) - 0.5))
    }

    override func mouseDown(with event: NSEvent) {
        guard isEnabled, let window else { return }
        let movable = window.isMovableByWindowBackground
        window.isMovableByWindowBackground = false
        defer { window.isMovableByWindowBackground = movable }
        window.makeFirstResponder(self)
        preview = position(at: convert(event.locationInWindow, from: nil).x)
        defer { preview = nil }
        while let next = window.nextEvent(matching: [.leftMouseDragged, .leftMouseUp]) {
            let point = convert(next.locationInWindow, from: nil)
            let value = position(at: point.x)
            preview = value
            if next.type == .leftMouseUp {
                guard bounds.insetBy(dx: -16, dy: -18).contains(point) else { return }
                selection = modes[Int(value.rounded())]
                sendAction(action, to: target)
                return
            }
        }
    }

    override func draw(_ dirtyRect: NSRect) {
        let offset = preview ?? CGFloat(integerValue)
        let index = Int(offset.rounded())
        NSColor.labelColor.withAlphaComponent(0.075).setFill()
        NSBezierPath(roundedRect: bounds, xRadius: 9, yRadius: 9).fill()
        let thumb = NSRect(x: step * offset, y: 0, width: step, height: bounds.height).insetBy(dx: 2, dy: 2)
        Theme.accent.withAlphaComponent(isEnabled ? 1 : 0.6).setFill()
        NSBezierPath(roundedRect: thumb, xRadius: 7, yRadius: 7).fill()
        for (i, mode) in modes.enumerated() {
            let attributes: [NSAttributedString.Key: Any] = [
                .font: NSFont.systemFont(ofSize: 12, weight: index == i ? .semibold : .medium),
                .foregroundColor: index == i ? Theme.adaptive(.white, .black) : NSColor.labelColor
            ]
            let size = mode.label.size(withAttributes: attributes)
            let x = step * (CGFloat(i) + 0.5) - size.width / 2
            mode.label.draw(at: NSPoint(x: x, y: (bounds.height - size.height) / 2), withAttributes: attributes)
        }
    }
}

final class CollaborationPlaceholder: NSStackView {
    private let symbol = NSImageView()
    private let heading = makeLabel("", size: 18, weight: .semibold)
    private let descriptionLabel = makeLabel("", size: 13, color: .secondaryLabelColor)
    private let note = makeLabel("Ferret 协作技能和专用 MCP 已停用", size: 12, color: .secondaryLabelColor)

    init() {
        super.init(frame: .zero)
        orientation = .vertical
        alignment = .centerX
        spacing = 10
        symbol.contentTintColor = Theme.accent
        symbol.symbolConfiguration = .init(pointSize: 30, weight: .medium)
        for view in [symbol, heading, descriptionLabel, note] { addArrangedSubview(view) }
        isHidden = true
    }

    required init?(coder: NSCoder) { fatalError() }

    func show(_ mode: CollaborationMode) {
        isHidden = mode.managed
        guard !isHidden else { return }
        let native = mode == .native
        symbol.image = NSImage(systemSymbolName: native ? "terminal" : "rectangle.connected.to.line.below",
                               accessibilityDescription: nil)
        heading.stringValue = native ? "原生协作" : "T3Code"
        descriptionLabel.stringValue = native ? "在各客户端内使用自带的 Agent 协作功能。" : "在「账号与重启」切换共享的 Codex 账号，无需重启 T3 Code。"
    }
}
