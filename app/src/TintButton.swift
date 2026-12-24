import Cocoa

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
    weak var glassSurface: GlassSurface? { didSet { applyStyle() } }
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
        layer?.cornerCurve = .continuous
        let enabled = isEnabled
        glassSurface?.updateControl(enabled: enabled)
        effectiveAppearance.performAsCurrentDrawingAppearance {
            let base = enabled && glassSurface == nil ? fill : NSColor.clear
            let liftsOnHover = hovering && enabled && glassSurface?.handlesNativeHover != true
            let shown = liftsOnHover ? (glassSurface?.hoverFill ?? Theme.hoverLifted) : base
            let tint = enabled ? labelColor : Theme.mutedText
            layer?.backgroundColor = shown.cgColor
            attributedTitle = NSAttributedString(string: self.title, attributes: [
                .font: fontForTitle,
                .foregroundColor: tint,
            ])
            standaloneIcon = tintedSymbol(symbol, tint: tint)
            contentTintColor = tint
        }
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

    private func tintedSymbol(_ name: String?, tint: NSColor) -> NSImage? {
        guard let name else { return nil }
        let configuration = NSImage.SymbolConfiguration(pointSize: 12, weight: .medium)
            .applying(.init(paletteColors: [tint]))
        return NSImage(systemSymbolName: name, accessibilityDescription: nil)?
            .withSymbolConfiguration(configuration)
    }
}

/// 图标 + 文字的轻按钮：宽度按符号与文字的实测宽度写死，窄窗下不会把容器撑宽。
/// 左边缘到图标、图标到文字、文字到右边缘分别由 inset 与 ButtonMetrics.iconGap 决定。
func makeTintButton(_ title: String, symbol: String? = nil, target: AnyObject?, action: Selector,
                    fill: NSColor = Theme.hover, label: NSColor = .labelColor,
                    height: CGFloat = 26, inset: CGFloat = ButtonMetrics.horizontalInset,
                    tooltip: String? = nil, flexibleWidth: Bool = false) -> TintButton {
    let button = TintButton(title: title, target: target, action: action)
    button.installInsetCell()
    button.isBordered = false
    button.fontForTitle = .systemFont(ofSize: 12, weight: .medium)
    button.fill = fill
    button.labelColor = label
    button.symbol = symbol
    button.inset = inset
    button.corner = height / 2
    button.applyStyle()
    button.toolTip = tooltip ?? title
    button.setAccessibilityLabel(title)
    button.translatesAutoresizingMaskIntoConstraints = false
    // 符号宽度按实测取：不同 SF Symbol 的绘制宽度从 12 pt 到 18 pt 不等。
    let text = ceil((title as NSString).size(withAttributes: [.font: button.fontForTitle]).width)
    let icon = button.iconWidth
    let width = icon + (icon > 0 ? ButtonMetrics.iconGap : 0) + text + inset * 2
    button.heightAnchor.constraint(equalToConstant: height).isActive = true
    if !flexibleWidth { button.widthAnchor.constraint(equalToConstant: width).isActive = true }
    return button
}

/// 纯图标按钮：正方形，图标在热区正中，带 tooltip 与 accessibilityLabel。
func makeIconButton(_ symbol: String, tooltip: String, target: AnyObject?, action: Selector,
                    tint: NSColor = .labelColor, size: CGFloat = ButtonMetrics.iconSide) -> TintButton {
    let button = TintButton(title: "", target: target, action: action)
    button.installInsetCell()
    button.isBordered = false
    button.fill = .clear
    button.corner = size / 2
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
