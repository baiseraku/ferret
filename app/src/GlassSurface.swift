import Cocoa

enum GlassRadius {
    static let sidebar: CGFloat = 18
    static let card: CGFloat = 14
    static let telemetry: CGFloat = 12
    static let badge: CGFloat = 9
    static let button: CGFloat = ButtonMetrics.iconSide / 2
}

/// 浮动导航与操作控件。内容通过 AppKit 的 contentView 参与玻璃合成。
final class GlassSurface: NSView {
    let body = AdaptiveView()
    private let effect: NSView
    private let interactive: Bool
    private let controlTint: NSColor?

    init(radius: CGFloat, clear: Bool = false, interactive: Bool = false, tint: NSColor? = nil) {
        self.interactive = interactive
        controlTint = tint
        if #available(macOS 26.0, *) {
            let glass = NSGlassEffectView()
            glass.style = clear ? .clear : .regular
            glass.cornerRadius = radius
            glass.contentView = body
            effect = glass
        } else {
            let material = NSVisualEffectView()
            material.material = .popover
            material.blendingMode = .withinWindow
            material.wantsLayer = true
            material.layer?.cornerRadius = radius
            material.layer?.cornerCurve = .continuous
            material.layer?.masksToBounds = true
            material.addSubview(body)
            effect = material
        }
        super.init(frame: .zero)
        translatesAutoresizingMaskIntoConstraints = false
        pinView(effect, in: self, horizontal: 0, vertical: 0)

        // 内容与外框等宽等高，让内部控件参与 fittingSize。
        body.translatesAutoresizingMaskIntoConstraints = false
        NSLayoutConstraint.activate([
            body.leadingAnchor.constraint(equalTo: leadingAnchor),
            body.trailingAnchor.constraint(equalTo: trailingAnchor),
            body.topAnchor.constraint(equalTo: topAnchor),
            body.bottomAnchor.constraint(equalTo: bottomAnchor),
        ])
        body.radius = radius
        updateControl(enabled: true)
    }

    required init?(coder: NSCoder) { fatalError() }

    var handlesNativeHover: Bool {
        if #available(macOS 27.0, *), let glass = effect as? NSGlassEffectView {
            return glass.effectIsInteractive
        }
        return false
    }

    var hoverFill: NSColor { controlTint == nil ? Theme.hoverLifted : Theme.primaryHoverLifted }

    func updateControl(enabled: Bool) {
        let tint = enabled ? controlTint : nil
        body.fillColor = tint == nil ? .clear : Theme.primaryBacking
        if #available(macOS 26.0, *), let glass = effect as? NSGlassEffectView {
            glass.tintColor = tint
            if #available(macOS 27.0, *) { glass.effectIsInteractive = interactive && enabled }
        }
    }
}

/// 内层内容共享画布材质，以半透明衬底和连续高光边缘区分层次。
class GlassPlate: AdaptiveView {
    init(radius: CGFloat = GlassRadius.card, fill: NSColor = Theme.cardBG, stroke: NSColor = Theme.glassRim) {
        super.init(frame: .zero)
        self.radius = radius
        fillColor = fill
        strokeColor = stroke
        translatesAutoresizingMaskIntoConstraints = false
    }

    required init?(coder: NSCoder) { fatalError() }
}

func glassControl(_ button: TintButton, radius: CGFloat = GlassRadius.button,
                  tint: NSColor? = nil) -> GlassSurface {
    let glass = GlassSurface(radius: radius, interactive: true, tint: tint)
    pinView(button, in: glass.body, horizontal: 0, vertical: 0)
    button.glassSurface = glass
    return glass
}

func glassGroup(_ views: [NSView], spacing: CGFloat = 5) -> NSView {
    let stack = workspaceHorizontal(views, spacing: spacing)
    if #available(macOS 26.0, *) {
        let container = NSGlassEffectContainerView()
        container.contentView = stack
        stack.translatesAutoresizingMaskIntoConstraints = false
        NSLayoutConstraint.activate([
            stack.leadingAnchor.constraint(equalTo: container.leadingAnchor),
            stack.trailingAnchor.constraint(equalTo: container.trailingAnchor),
            stack.topAnchor.constraint(equalTo: container.topAnchor),
            stack.bottomAnchor.constraint(equalTo: container.bottomAnchor),
        ])
        return container
    }
    return stack
}

func installWindowMaterial(in window: NSWindow, material: NSVisualEffectView.Material) -> NSView {
    let canvas = NSVisualEffectView()
    canvas.material = material
    canvas.blendingMode = .behindWindow
    canvas.state = .followsWindowActiveState
    window.isOpaque = false
    window.backgroundColor = .clear
    window.contentView = canvas

    let content = AdaptiveView()
    content.fillColor = Theme.windowWash
    pinView(content, in: canvas, horizontal: 0, vertical: 0)
    return content
}

func styleSheetButton(_ button: NSButton) {
    if #available(macOS 26.0, *) { button.bezelStyle = .glass }
}
