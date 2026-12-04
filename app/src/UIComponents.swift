import Cocoa

// MARK: - 自适应外观组件（切换深浅色时自动重设 CALayer 颜色）
class AdaptiveView: NSView {
    var fillColor: NSColor = .clear { didSet { applyColors() } }
    var strokeColor: NSColor = .clear { didSet { applyColors() } }
    var radius: CGFloat = 0 { didSet { applyColors() } }
    var onAppearanceChange: (() -> Void)?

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
        defer { onAppearanceChange?() }
        guard let layer = layer else { return }
        effectiveAppearance.performAsCurrentDrawingAppearance {
            layer.backgroundColor = self.fillColor.cgColor
            layer.borderColor = self.strokeColor.cgColor
            layer.borderWidth = self.strokeColor == .clear ? 0 : 1
            layer.cornerRadius = self.radius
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

// MARK: - 轻量按钮

/// 轻量按钮：可带 SF Symbol 图标与文字，悬停时浮起一层底色。
/// 禁用态退成无底色的次级文字，主操作按钮也随之不再冒充可用。
final class TintButton: NSButton {
    var fill: NSColor = Theme.hover { didSet { applyStyle() } }
    var labelColor: NSColor = .labelColor { didSet { applyStyle() } }
    var fontForTitle: NSFont = .systemFont(ofSize: 12, weight: .medium) { didSet { applyStyle() } }
    var symbol: String? { didSet { applyStyle() } }
    var corner: CGFloat = 6
    /// 左右内边距与图标到文字的间距：交给 InsetButtonCell 决定绘制矩形。
    var inset: CGFloat = ButtonMetrics.horizontalInset {
        didSet { (cell as? InsetButtonCell)?.horizontalInset = inset }
    }
    var iconGap: CGFloat = ButtonMetrics.iconGap {
        didSet { (cell as? InsetButtonCell)?.iconGap = iconGap }
    }
    private var hovering = false
    /// 符号图：由 draw(_:) 自己画，按钮自身不挂 image。
    /// 不挂 button.image，是因为 NSButton 内部的图像子视图会把按钮撑到「图像高度 + 18 pt」，
    /// 26 pt 见方的热区与 26 pt 高的胶囊就都保不住了。
    private var standaloneIcon: NSImage?
    /// 图标绘制宽度：makeTintButton 用它算按钮宽度。
    var iconWidth: CGFloat { ceil(standaloneIcon?.size.width ?? 0) }

    override init(frame frameRect: NSRect) {
        super.init(frame: frameRect)
        installInsetCell()
    }

    required init?(coder: NSCoder) { fatalError() }

    /// 换成带内边距的单元格：默认 NSButtonCell 把图标画在 x=0、图标到文字只有 2 pt。
    /// 已装过则原样返回；未装过时把旧单元格的标题、target 与 action 一起带过去。
    func installInsetCell() {
        guard !(cell is InsetButtonCell) else { return }
        let previous = cell
        let insetCell = InsetButtonCell(textCell: previous?.stringValue ?? "")
        insetCell.isBordered = false
        insetCell.horizontalInset = inset
        insetCell.iconGap = iconGap
        insetCell.target = previous?.target
        insetCell.action = previous?.action
        insetCell.isEnabled = previous?.isEnabled ?? true
        cell = insetCell
    }

    override var isEnabled: Bool { didSet { applyStyle() } }

    override func viewDidChangeEffectiveAppearance() {
        super.viewDidChangeEffectiveAppearance()
        applyStyle()
    }

    override func updateTrackingAreas() {
        super.updateTrackingAreas()
        trackingAreas.forEach(removeTrackingArea)
        addTrackingArea(NSTrackingArea(rect: .zero,
                                       options: [.mouseEnteredAndExited, .activeAlways, .inVisibleRect],
                                       owner: self, userInfo: nil))
    }

    override func mouseEntered(with event: NSEvent) { hovering = true; applyStyle() }
    override func mouseExited(with event: NSEvent) { hovering = false; applyStyle() }

    func applyStyle() {
        wantsLayer = true
        layer?.cornerRadius = corner
        let enabled = isEnabled
        let base = enabled ? fill : NSColor.clear
        let lifted = base.alphaComponent > 0.01
            ? (base.blended(withFraction: 0.07, of: .black) ?? base)
            : Theme.hover
        let shown = hovering && enabled ? lifted : base
        let tint = enabled ? labelColor : Theme.mutedText
        effectiveAppearance.performAsCurrentDrawingAppearance {
            layer?.backgroundColor = shown.cgColor
            attributedTitle = NSAttributedString(string: self.title, attributes: [
                .font: fontForTitle,
                .foregroundColor: tint,
            ])
            standaloneIcon = tintedSymbol(symbol, tint: tint)
        }
        contentTintColor = tint
        // 文字从 titleRect 左端起画：绘制矩形已经按内边距算好，不再二次居中。
        alignment = .left
        image = nil
        imagePosition = .noImage
        (cell as? InsetButtonCell)?.iconWidth = title.isEmpty ? 0 : iconWidth
        needsDisplay = true
    }

    override func draw(_ dirtyRect: NSRect) {
        super.draw(dirtyRect)
        guard let icon = standaloneIcon else { return }
        let size = icon.size
        // 纯图标按钮：图标在热区正中；带文字时图标从左内边距起画。
        let x = title.isEmpty ? bounds.midX - size.width / 2 : bounds.minX + inset
        icon.draw(in: NSRect(x: x, y: bounds.midY - size.height / 2,
                             width: size.width, height: size.height),
                  from: .zero, operation: .sourceOver, fraction: 1,
                  respectFlipped: true, hints: nil)
    }

    /// 把模板符号图按当前着色染成实色图，供 draw(_:) 直接绘制。
    private func tintedSymbol(_ name: String?, tint: NSColor) -> NSImage? {
        guard let name,
              let base = NSImage(systemSymbolName: name, accessibilityDescription: nil)?
                  .withSymbolConfiguration(NSImage.SymbolConfiguration(pointSize: 12, weight: .medium))
        else { return nil }
        let image = NSImage(size: base.size)
        image.lockFocus()
        base.draw(in: NSRect(origin: .zero, size: base.size), from: .zero, operation: .copy, fraction: 1)
        tint.set()
        NSRect(origin: .zero, size: base.size).fill(using: .sourceAtop)
        image.unlockFocus()
        image.isTemplate = false
        return image
    }
}

/// 图标 + 文字的轻按钮：宽度按符号与文字的实测宽度写死，窄窗下不会把容器撑宽。
/// 左边缘到图标、图标到文字、文字到右边缘分别由 inset 与 ButtonMetrics.iconGap 决定。
func makeTintButton(_ title: String, symbol: String? = nil, target: AnyObject?, action: Selector,
                    fill: NSColor = Theme.hover, label: NSColor = .labelColor,
                    height: CGFloat = 26, inset: CGFloat = ButtonMetrics.horizontalInset,
                    tooltip: String? = nil) -> TintButton {
    let button = TintButton(title: title, target: target, action: action)
    button.installInsetCell()
    button.isBordered = false
    button.focusRingType = .none
    button.fontForTitle = .systemFont(ofSize: 12, weight: .medium)
    button.fill = fill
    button.labelColor = label
    button.symbol = symbol
    button.inset = inset
    button.applyStyle()
    button.toolTip = tooltip ?? title
    button.setAccessibilityLabel(title)
    button.translatesAutoresizingMaskIntoConstraints = false
    // 符号宽度按实测取：不同 SF Symbol 的绘制宽度从 12 pt 到 18 pt 不等。
    let text = ceil((title as NSString).size(withAttributes: [.font: button.fontForTitle]).width)
    let icon = button.iconWidth
    let width = icon + (icon > 0 ? ButtonMetrics.iconGap : 0) + text + inset * 2
    NSLayoutConstraint.activate([
        button.heightAnchor.constraint(equalToConstant: height),
        button.widthAnchor.constraint(equalToConstant: width),
    ])
    return button
}

/// 纯图标按钮：正方形，图标在热区正中，带 tooltip 与 accessibilityLabel。
func makeIconButton(_ symbol: String, tooltip: String, target: AnyObject?, action: Selector,
                    tint: NSColor = .labelColor, size: CGFloat = ButtonMetrics.iconSide) -> TintButton {
    let button = TintButton(title: "", target: target, action: action)
    button.installInsetCell()
    button.isBordered = false
    button.focusRingType = .none
    button.fill = .clear
    button.labelColor = tint
    button.symbol = symbol
    button.applyStyle()
    button.toolTip = tooltip
    button.setAccessibilityLabel(tooltip)
    button.translatesAutoresizingMaskIntoConstraints = false
    NSLayoutConstraint.activate([
        button.widthAnchor.constraint(equalToConstant: size),
        button.heightAnchor.constraint(equalToConstant: size),
    ])
    return button
}

// MARK: - 微型徽标

/// 圆角底色 + 一行文字：套餐名、权限、SSH 地址等内联微标。
final class BadgeView: AdaptiveView {
    let label = NSTextField(labelWithString: "")

    init(_ text: String, fill: NSColor = Theme.raisedBG, color: NSColor = Theme.mutedText,
         monospaced: Bool = false) {
        super.init(frame: .zero)
        fillColor = fill
        radius = 5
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
        layer?.cornerRadius = 8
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
        wantsLayer = true
        layer?.cornerRadius = 8
        let fill = selectedState ? Theme.rowSelected : (hovering ? Theme.hover : NSColor.clear)
        // 高亮行上的次级文字改用主文字色：mutedText 在选中/悬停底色上达不到 6:1。
        subLabel.textColor = selectedState || hovering ? .labelColor : Theme.mutedText
        dot.fillColor = reachable == true ? Theme.accent : (reachable == false ? Theme.bad : .tertiaryLabelColor)
        effectiveAppearance.performAsCurrentDrawingAppearance {
            layer?.backgroundColor = fill.cgColor
        }
    }

    override func mouseDown(with event: NSEvent) { onSelect?() }
}

