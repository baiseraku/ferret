import Cocoa
import QuartzCore

/// 静止双层视口容器：外层负责上下柔和渐隐，内层负责精确连续圆角裁切。
/// 不在 `NSClipView` 上挂 mask，避免真机 `displayIfNeeded` 翻转 `NSClipView.layer`
/// 或异步滚动线程导致底部圆角失效与直角裁断。
final class QuotaScrollViewport: NSView {
    static let cardInset: CGFloat = 12
    static let fadeLength: CGFloat = 22

    private struct MaskState: Equatable {
        let top: Bool
        let bottom: Bool
        let flipped: Bool
        let width: CGFloat
        let height: CGFloat
    }

    let scroll = QuotaScrollView()
    private let cornerHost = NSView()

    private let fadeMaskRoot = CALayer()
    private let cardFade = CAGradientLayer()
    private let fadeScrollerStrip = CALayer()

    private let cornerMaskRoot = CALayer()
    private let roundedCard = CALayer()
    private let squareTop = CALayer()
    private let cornerScrollerStrip = CALayer()

    private var maskState: MaskState?
    private var isFadeActive = false

    override init(frame frameRect: NSRect) {
        super.init(frame: frameRect)
        translatesAutoresizingMaskIntoConstraints = false
        wantsLayer = true

        cornerHost.translatesAutoresizingMaskIntoConstraints = false
        cornerHost.wantsLayer = true
        addSubview(cornerHost)

        scroll.translatesAutoresizingMaskIntoConstraints = false
        cornerHost.addSubview(scroll)

        NSLayoutConstraint.activate([
            cornerHost.leadingAnchor.constraint(equalTo: leadingAnchor),
            cornerHost.trailingAnchor.constraint(equalTo: trailingAnchor),
            cornerHost.topAnchor.constraint(equalTo: topAnchor),
            cornerHost.bottomAnchor.constraint(equalTo: bottomAnchor),
            scroll.leadingAnchor.constraint(equalTo: cornerHost.leadingAnchor),
            scroll.trailingAnchor.constraint(equalTo: cornerHost.trailingAnchor),
            scroll.topAnchor.constraint(equalTo: cornerHost.topAnchor),
            scroll.bottomAnchor.constraint(equalTo: cornerHost.bottomAnchor),
        ])

        let opaque = NSColor.black.cgColor
        fadeScrollerStrip.backgroundColor = opaque
        fadeMaskRoot.addSublayer(cardFade)
        fadeMaskRoot.addSublayer(fadeScrollerStrip)

        roundedCard.backgroundColor = opaque
        roundedCard.cornerRadius = GlassRadius.card
        roundedCard.cornerCurve = .continuous
        squareTop.backgroundColor = opaque
        cornerScrollerStrip.backgroundColor = opaque
        cornerMaskRoot.addSublayer(roundedCard)
        cornerMaskRoot.addSublayer(squareTop)
        cornerMaskRoot.addSublayer(cornerScrollerStrip)

        scroll.onScrollGeometryChange = { [weak self] in self?.updateMasks() }
    }

    required init?(coder: NSCoder) { fatalError() }

    override func layout() {
        super.layout()
        updateMasks()
    }

    func updateMasks() {
        let width = bounds.width
        let height = bounds.height
        let inset = Self.cardInset
        let cardWidth = width - inset * 2
        guard cardWidth > 0, height > 0,
              let outerLayer = layer, let innerLayer = cornerHost.layer else {
            layer?.mask = nil
            cornerHost.layer?.mask = nil
            isFadeActive = false
            maskState = nil
            return
        }

        let clip = scroll.contentView
        let doc = scroll.documentView
        let top = doc.map { clip.bounds.minY > $0.frame.minY + 0.001 } ?? false
        let bottom = doc.map { clip.bounds.maxY < $0.frame.maxY - 0.001 } ?? false
        let flipped = outerLayer.contentsAreFlipped()
        let state = MaskState(top: top, bottom: bottom, flipped: flipped, width: width, height: height)
        if maskState == state, innerLayer.mask === cornerMaskRoot,
           (isFadeActive ? outerLayer.mask === fadeMaskRoot : outerLayer.mask == nil) {
            return
        }

        let opaque = NSColor.black.cgColor
        let clear = NSColor.clear.cgColor
        let edge = min(Self.fadeLength / height, 0.5)
        let capHeight = min(GlassRadius.card, height / 2)

        CATransaction.begin()
        CATransaction.setDisableActions(true)

        // 内层圆角遮罩：底部恒为 14 pt 连续圆角（无论卡片类型或弹性回弹均不会出现直角裁断）；
        // 顶部仅在已有内容滚出时启用圆角，右侧保留 12 pt 通道避免裁切系统 Overlay 滚动条。
        cornerMaskRoot.frame = CGRect(x: 0, y: 0, width: width, height: height)
        roundedCard.frame = CGRect(x: inset, y: 0, width: cardWidth, height: height)
        squareTop.frame = CGRect(x: inset, y: flipped ? 0 : height - capHeight, width: cardWidth, height: capHeight)
        squareTop.isHidden = top
        cornerScrollerStrip.frame = CGRect(x: width - inset, y: 0, width: inset, height: height)
        if innerLayer.mask !== cornerMaskRoot { innerLayer.mask = cornerMaskRoot }

        // 外层渐隐遮罩：仅在有内容滚出视口时生效，静止端保持完全不透明以保留 1 pt 描边。
        if top || bottom {
            fadeMaskRoot.frame = CGRect(x: 0, y: 0, width: width, height: height)
            cardFade.frame = CGRect(x: inset, y: 0, width: cardWidth, height: height)
            cardFade.startPoint = CGPoint(x: 0.5, y: flipped ? 0 : 1)
            cardFade.endPoint = CGPoint(x: 0.5, y: flipped ? 1 : 0)
            cardFade.locations = [0, NSNumber(value: edge), NSNumber(value: 1 - edge), 1]
            cardFade.colors = [top ? clear : opaque, opaque, opaque, bottom ? clear : opaque]
            fadeScrollerStrip.frame = CGRect(x: width - inset, y: 0, width: inset, height: height)
            if outerLayer.mask !== fadeMaskRoot { outerLayer.mask = fadeMaskRoot }
            isFadeActive = true
        } else {
            outerLayer.mask = nil
            isFadeActive = false
        }
        maskState = state
        CATransaction.commit()
    }

    var testFadeLayer: CAGradientLayer? { isFadeActive ? cardFade : nil }
    var testCornerMaskActive: Bool { cornerHost.layer?.mask === cornerMaskRoot }
    var testTopCornerRounded: Bool { testCornerMaskActive && squareTop.isHidden }
    var testBottomCornerRounded: Bool { testCornerMaskActive }
    var testBottomCornerRadius: CGFloat { testBottomCornerRounded ? roundedCard.cornerRadius : 0 }
    var testScrollerStripFrame: CGRect { cornerScrollerStrip.frame }
}

final class QuotaScrollView: NSScrollView {
    static let cardInset: CGFloat = QuotaScrollViewport.cardInset
    var onScrollGeometryChange: (() -> Void)?
    private var observers: [NSObjectProtocol] = []

    override init(frame frameRect: NSRect) {
        super.init(frame: frameRect)
        observeScrolling()
    }

    required init?(coder: NSCoder) { fatalError() }

    deinit {
        observers.forEach(NotificationCenter.default.removeObserver)
    }

    override func layout() {
        super.layout()
        onScrollGeometryChange?()
    }

    override func reflectScrolledClipView(_ clip: NSClipView) {
        super.reflectScrolledClipView(clip)
        onScrollGeometryChange?()
    }

    private func observeScrolling() {
        contentView.postsBoundsChangedNotifications = true
        let center = NotificationCenter.default
        let notify: (Notification) -> Void = { [weak self] _ in self?.onScrollGeometryChange?() }
        observers = [
            center.addObserver(forName: NSView.boundsDidChangeNotification, object: contentView, queue: nil, using: notify),
            center.addObserver(forName: NSScrollView.willStartLiveScrollNotification, object: self, queue: nil, using: notify),
            center.addObserver(forName: NSScrollView.didLiveScrollNotification, object: self, queue: nil, using: notify),
            center.addObserver(forName: NSScrollView.didEndLiveScrollNotification, object: self, queue: nil, using: notify),
        ]
    }
}
