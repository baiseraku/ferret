import Cocoa

// MARK: - 自适应外观组件（切换深浅色时自动重设 CALayer 颜色）
class AdaptiveView: NSView {
    var fillColor: NSColor = .clear { didSet { applyColors() } }
    var strokeColor: NSColor = .clear { didSet { applyColors() } }
    var radius: CGFloat = 0 { didSet { applyColors() } }

    override init(frame frameRect: NSRect) {
        super.init(frame: frameRect)
        wantsLayer = true
        layer?.masksToBounds = true
    }
    required init?(coder: NSCoder) { fatalError() }

    override func viewDidChangeEffectiveAppearance() {
        super.viewDidChangeEffectiveAppearance()
        applyColors()
    }

    func applyColors() {
        guard let layer = layer else { return }
        effectiveAppearance.performAsCurrentDrawingAppearance {
            layer.backgroundColor = self.fillColor.cgColor
            layer.borderColor = self.strokeColor.cgColor
            layer.borderWidth = self.strokeColor == .clear ? 0 : 1
            layer.cornerRadius = self.radius
            layer.cornerCurve = .continuous
        }
    }
}

/// 1 pt 分隔线：宽度由调用方约束，颜色跟随外观。
func makeHairline(_ color: NSColor = Theme.separator) -> AdaptiveView {
    let line = AdaptiveView()
    line.fillColor = color
    line.applyColors()
    line.translatesAutoresizingMaskIntoConstraints = false
    line.heightAnchor.constraint(equalToConstant: 1).isActive = true
    return line
}

/// 把视图四边钉进容器，带统一内边距。
func pinView(_ view: NSView, in container: NSView, horizontal: CGFloat, vertical: CGFloat) {
    view.translatesAutoresizingMaskIntoConstraints = false
    container.addSubview(view)
    NSLayoutConstraint.activate([
        view.leadingAnchor.constraint(equalTo: container.leadingAnchor, constant: horizontal),
        view.trailingAnchor.constraint(equalTo: container.trailingAnchor, constant: -horizontal),
        view.topAnchor.constraint(equalTo: container.topAnchor, constant: vertical),
        view.bottomAnchor.constraint(equalTo: container.bottomAnchor, constant: -vertical),
    ])
}

/// 单行标签：字号、字重、颜色与截断方式由调用方决定；默认尾部截断且可被压缩。
func makeLabel(_ text: String, size: CGFloat = 12, weight: NSFont.Weight = .regular,
               color: NSColor = .labelColor, monospaced: Bool = false,
               truncating: NSLineBreakMode = .byTruncatingTail, font: NSFont? = nil) -> NSTextField {
    let label = NSTextField(labelWithString: text)
    label.font = font ?? (monospaced ? .monospacedDigitSystemFont(ofSize: size, weight: weight)
                                     : .systemFont(ofSize: size, weight: weight))
    label.textColor = color
    label.lineBreakMode = truncating
    label.maximumNumberOfLines = 1
    label.cell?.usesSingleLineMode = true
    label.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
    return label
}

/// 模板符号图标：尺寸固定、不参与压缩，颜色跟随外观。
func makeSymbolView(_ name: String, tint: NSColor = Theme.mutedText, size: CGFloat = 12) -> NSImageView {
    let view = NSImageView()
    view.image = NSImage(systemSymbolName: name, accessibilityDescription: nil)?
        .withSymbolConfiguration(NSImage.SymbolConfiguration(pointSize: size, weight: .medium))
    view.image?.isTemplate = true
    view.contentTintColor = tint
    view.translatesAutoresizingMaskIntoConstraints = false
    view.setContentHuggingPriority(.required, for: .horizontal)
    view.setContentCompressionResistancePriority(.required, for: .horizontal)
    return view
}

// MARK: - 微型徽标

/// 圆角底色 + 一行文字：套餐名、权限、SSH 地址等内联微标。
final class BadgeView: AdaptiveView {
    let label = NSTextField(labelWithString: "")

    init(_ text: String, fill: NSColor = Theme.raisedBG, color: NSColor = Theme.mutedText,
         monospaced: Bool = false) {
        super.init(frame: .zero)
        fillColor = fill
        radius = GlassRadius.badge
        label.stringValue = text
        label.font = monospaced ? .monospacedSystemFont(ofSize: 12, weight: .regular)
                                : .systemFont(ofSize: 12, weight: .medium)
        label.textColor = color
        label.lineBreakMode = .byTruncatingTail
        label.maximumNumberOfLines = 1
        label.setContentCompressionResistancePriority(.defaultHigh, for: .horizontal)
        label.translatesAutoresizingMaskIntoConstraints = false
        addSubview(label)
        NSLayoutConstraint.activate([
            label.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 6),
            label.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -6),
            label.topAnchor.constraint(equalTo: topAnchor, constant: 2),
            label.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -2),
        ])
        applyColors()
    }

    required init?(coder: NSCoder) { fatalError() }
}

// MARK: - 滚动容器

/// 水平堆叠：默认垂直居中对齐，间距可调。
func workspaceHorizontal(_ views: [NSView], spacing: CGFloat = 8) -> NSStackView {
    let stack = NSStackView(views: views)
    stack.orientation = .horizontal
    stack.alignment = .centerY
    stack.spacing = spacing
    return stack
}

/// 带 1 pt 描边的滚动容器：远端目录选择器等表格用。
final class BorderedScrollView: NSScrollView {
    override init(frame frameRect: NSRect) {
        super.init(frame: frameRect)
        applyBorder()
    }

    required init?(coder: NSCoder) { fatalError() }

    override func viewDidChangeEffectiveAppearance() {
        super.viewDidChangeEffectiveAppearance()
        applyBorder()
    }

    private func applyBorder() {
        wantsLayer = true
        layer?.cornerRadius = 8
        effectiveAppearance.performAsCurrentDrawingAppearance {
            layer?.borderWidth = 1
            layer?.borderColor = Theme.border.cgColor
        }
    }
}

final class VerticalScrollView: NSScrollView {
    let body = FlippedScrollDocument()

    init() {
        super.init(frame: .zero)
        drawsBackground = false
        hasVerticalScroller = true
        autohidesScrollers = true
        scrollerStyle = .overlay
        translatesAutoresizingMaskIntoConstraints = false
        documentView = body
        body.translatesAutoresizingMaskIntoConstraints = false

        let preferredHeight = body.heightAnchor.constraint(equalTo: contentView.heightAnchor)
        preferredHeight.priority = .fittingSizeCompression
        NSLayoutConstraint.activate([
            body.leadingAnchor.constraint(equalTo: contentView.leadingAnchor),
            body.topAnchor.constraint(equalTo: contentView.topAnchor),
            body.widthAnchor.constraint(equalTo: contentView.widthAnchor),
            body.heightAnchor.constraint(greaterThanOrEqualTo: contentView.heightAnchor),
            preferredHeight,
        ])
    }

    required init?(coder: NSCoder) { fatalError() }
}

final class FlippedScrollDocument: NSView {
    override var isFlipped: Bool { true }
}

// MARK: - 侧栏服务器条目

/// 现代边栏条目：主副两行 + 右侧极简连通状态点，选中态与 hover 态各自成底。
final class ServerRowView: NSView {
    private let nameLabel = NSTextField(labelWithString: "")
    private let subLabel = NSTextField(labelWithString: "")
    private let dot = AdaptiveView()
    var onSelect: (() -> Void)?
    private var selectedState = false
    private var hovering = false
    private var reachable: Bool?

    init() {
        super.init(frame: .zero)
        wantsLayer = true
        layer?.cornerRadius = 12
        layer?.cornerCurve = .continuous
        nameLabel.font = .systemFont(ofSize: 13, weight: .medium)
        nameLabel.lineBreakMode = .byTruncatingTail
        // 长名字截断而不是把侧栏撑宽，主区因此保得住自己的宽度。
        nameLabel.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        subLabel.font = .systemFont(ofSize: 12, weight: .regular)
        subLabel.lineBreakMode = .byTruncatingTail
        subLabel.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        dot.radius = 3.5
        dot.fillColor = .tertiaryLabelColor
        dot.translatesAutoresizingMaskIntoConstraints = false
        for view in [nameLabel, subLabel, dot] {
            view.translatesAutoresizingMaskIntoConstraints = false
            addSubview(view)
        }
        NSLayoutConstraint.activate([
            heightAnchor.constraint(equalToConstant: 48),
            dot.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -12),
            dot.centerYAnchor.constraint(equalTo: centerYAnchor),
            dot.widthAnchor.constraint(equalToConstant: 7),
            dot.heightAnchor.constraint(equalToConstant: 7),
            nameLabel.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 12),
            nameLabel.trailingAnchor.constraint(equalTo: dot.leadingAnchor, constant: -8),
            nameLabel.topAnchor.constraint(equalTo: topAnchor, constant: 9),
            subLabel.leadingAnchor.constraint(equalTo: nameLabel.leadingAnchor),
            subLabel.trailingAnchor.constraint(equalTo: nameLabel.trailingAnchor),
            subLabel.topAnchor.constraint(equalTo: nameLabel.bottomAnchor, constant: 2),
        ])
        applyColors()
    }
    required init?(coder: NSCoder) { fatalError() }

    func configure(name: String, sub: String, selected: Bool) {
        nameLabel.stringValue = name
        subLabel.stringValue = sub
        selectedState = selected
        applyColors()
    }

    /// 只有当前服务器做过 SSH 探测；其余条目保持中性点，不假装知道连通性。
    func setReachable(_ value: Bool?) {
        reachable = value
        applyColors()
    }

    override func updateTrackingAreas() {
        super.updateTrackingAreas()
        trackingAreas.forEach(removeTrackingArea)
        addTrackingArea(NSTrackingArea(rect: .zero,
                                       options: [.mouseEnteredAndExited, .activeAlways, .inVisibleRect],
                                       owner: self, userInfo: nil))
    }

    override func mouseEntered(with event: NSEvent) { hovering = true; applyColors() }
    override func mouseExited(with event: NSEvent) { hovering = false; applyColors() }

    override func viewDidChangeEffectiveAppearance() {
        super.viewDidChangeEffectiveAppearance()
        applyColors()
    }

    private func applyColors() {
        let fill = selectedState ? Theme.rowSelected : (hovering ? Theme.hover : NSColor.clear)
        subLabel.textColor = selectedState || hovering ? .labelColor : Theme.mutedText
        dot.fillColor = reachable == true ? Theme.accent : (reachable == false ? Theme.bad : .tertiaryLabelColor)
        effectiveAppearance.performAsCurrentDrawingAppearance {
            layer?.backgroundColor = fill.cgColor
            layer?.borderColor = Theme.rowSelectedBorder.cgColor
            layer?.borderWidth = selectedState ? 1 : 0
        }
    }

    override func mouseDown(with event: NSEvent) { onSelect?() }
}

