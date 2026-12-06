import Cocoa

func runQuotaScrollTests() throws {
    var checks = 0
    func expect(_ condition: @autoclosure () -> Bool, _ message: String) {
        checks += 1
        guard condition() else { fatalError("FAIL quota scroll: " + message) }
    }

    func checkBottomGap(_ content: QuotaPopoverViewController) {
        let card = uiDescendants(content.view).compactMap { $0 as? QuotaCardView }.last!
        let frame = card.convert(card.bounds, to: content.view)
        expect(abs(frame.minY - 12) < 0.001, "last card is 12 pt above the shell")
        expect(frame.minX == 12 && content.view.bounds.maxX - frame.maxX == 12, "card has matching side gaps")
        expect(card.layer?.borderWidth == 1 && card.layer?.cornerCurve == .continuous, "card keeps its continuous rim")
    }

    let loading = QuotaPopoverViewController()
    _ = loading.view
    loading.testLayout()
    let loadingViewport = uiDescendants(loading.view).compactMap { $0 as? QuotaScrollViewport }.first!
    let loadingScroll = loadingViewport.scroll
    expect(loading.testDocumentHeight <= loading.testViewportHeight, "short content fits without scrolling")
    expect(loadingScroll.contentView.layer?.mask == nil, "clip view never holds a layer mask")
    expect(loadingViewport.testFadeLayer == nil && loadingViewport.testBottomCornerRounded,
           "fully visible cards skip edge fade while keeping concentric bottom rounding")
    expect(loading.cards.isEmpty, "discovery starts without hard-coded cards")

    let content = try LiquidGlassFixture.popover(appearance: NSAppearance(named: .aqua)!, short: true)
    let viewport = uiDescendants(content.view).compactMap { $0 as? QuotaScrollViewport }.first!
    let scroll = viewport.scroll
    let clip = scroll.contentView
    let scroller = scroll.verticalScroller!
    expect(clip.layer?.mask == nil, "NSClipView stays free of custom masks")
    expect(scroll.scrollerStyle == .overlay && !scroller.isDescendant(of: clip), "overlay scroller stays on scroll view")
    let scrollerFrame = scroller.convert(scroller.bounds, to: content.view)
    expect(scrollerFrame.maxX > content.view.bounds.maxX - 12, "scroller reaches outside the card column")
    expect(viewport.testScrollerStripFrame.minX == content.view.bounds.maxX - 12
           && viewport.testScrollerStripFrame.width == 12,
           "mask reserves an unclipped 12 pt pass-through strip for the overlay scroller")

    func checkMask(top: Bool, bottom: Bool) {
        let fade = viewport.testFadeLayer!
        let alpha = (fade.colors as! [CGColor]).map(\.alpha)
        let locations = fade.locations!.map(\.doubleValue)
        let viewportInRoot = viewport.convert(viewport.bounds, to: content.view)
        expect(abs(viewportInRoot.minY - 12) < 0.001, "viewport ends at the 12 pt bottom inset")
        expect(fade.frame == CGRect(x: 12, y: 0, width: viewport.bounds.width - 24, height: viewport.bounds.height),
               "fade stays stationary over the inset card column")
        expect(viewport.testTopCornerRounded == top && viewport.testBottomCornerRounded,
               "bottom always clips to 14 pt continuous corners and top rounds only when scrolled")
        expect(alpha == [top ? 0 : 1, 1, 1, bottom ? 0 : 1], "the intact end stays fully opaque")
        expect(abs(locations[1] * viewport.bounds.height - 22) < 0.001, "fade spans 22 pt")
    }

    checkMask(top: false, bottom: true)
    clip.setBoundsOrigin(NSPoint(x: 0, y: (content.testDocumentHeight - content.testViewportHeight) / 2))
    checkMask(top: true, bottom: true)
    let middleMask = viewport.layer!.mask!
    clip.setBoundsOrigin(NSPoint(x: 0, y: clip.bounds.minY + 1))
    expect(viewport.layer?.mask === middleMask && viewport.testFadeLayer?.frame.minY == 0,
           "ordinary scrolling keeps the stationary fade mask without rebuilding")

    let previousHeight = viewport.bounds.height
    content.screenHeight = 400
    content.refreshSize()
    content.testLayout()
    expect(viewport.bounds.height < previousHeight, "changing screens resizes the viewport")
    checkMask(top: true, bottom: true)

    content.testSetScrollOffset(content.testDocumentHeight)
    checkMask(top: true, bottom: false)
    checkBottomGap(content)

    content.scrollToTop()
    checkMask(top: false, bottom: true)

    // Real-window regression: displayIfNeeded() flips NSClipView.layer.isGeometryFlipped on macOS.
    // Verify via Core Animation layer.render(in:) that bottom rounding and fade never invert,
    // including when scrolling an arbitrary square extra card appended after MiniMax.
    let host = NSWindow(contentRect: NSRect(origin: .zero, size: NSSize(width: 350, height: 320)),
                        styleMask: .borderless, backing: .buffered, defer: false)
    let root = NSView(frame: NSRect(x: 0, y: 0, width: 350, height: 320))
    root.wantsLayer = true
    host.contentView = root

    let liveViewport = QuotaScrollViewport()
    liveViewport.scroll.drawsBackground = false
    liveViewport.scroll.hasVerticalScroller = true
    liveViewport.scroll.scrollerStyle = .overlay
    liveViewport.scroll.borderType = .noBorder

    final class FlippedDoc: NSView { override var isFlipped: Bool { true } }
    let doc = FlippedDoc(frame: NSRect(x: 0, y: 0, width: 350, height: 900))
    doc.wantsLayer = true
    // Card 1: simulates Antigravity/existing card crossing the bottom edge;
    // Card 2: simulates any future appended card with hard square corners.
    for (y, color) in [(0 as CGFloat, NSColor.systemBlue), (460 as CGFloat, NSColor.systemGreen)] {
        let card = NSView(frame: NSRect(x: 12, y: y, width: 326, height: 440))
        card.wantsLayer = true
        card.layer?.backgroundColor = color.cgColor
        doc.addSubview(card)
    }
    liveViewport.scroll.documentView = doc
    root.addSubview(liveViewport)
    NSLayoutConstraint.activate([
        liveViewport.topAnchor.constraint(equalTo: root.topAnchor, constant: 28),
        liveViewport.leadingAnchor.constraint(equalTo: root.leadingAnchor),
        liveViewport.trailingAnchor.constraint(equalTo: root.trailingAnchor),
        liveViewport.bottomAnchor.constraint(equalTo: root.bottomAnchor, constant: -12),
    ])
    host.layoutIfNeeded()
    host.displayIfNeeded()

    func renderViewportAlpha(scrollY: CGFloat) -> (topCorner: CGFloat, topMid: CGFloat, botCorner: CGFloat, botMid: CGFloat) {
        liveViewport.scroll.contentView.setBoundsOrigin(NSPoint(x: 0, y: scrollY))
        liveViewport.scroll.reflectScrolledClipView(liveViewport.scroll.contentView)
        host.displayIfNeeded()
        let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: 350, pixelsHigh: 320,
                                   bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
                                   colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
        root.layer!.render(in: NSGraphicsContext(bitmapImageRep: rep)!.cgContext)
        // liveViewport spans AppKit y=12..292 -> bitmap y=28..308 (28 = top, 307 = bottom).
        return (rep.colorAt(x: 13, y: 29)!.alphaComponent,
                rep.colorAt(x: 175, y: 29)!.alphaComponent,
                rep.colorAt(x: 13, y: 306)!.alphaComponent,
                rep.colorAt(x: 175, y: 306)!.alphaComponent)
    }

    let atTop = renderViewportAlpha(scrollY: 0)
    expect(atTop.topCorner > 0.95 && atTop.topMid > 0.95, "real display keeps intact top unclipped and opaque")
    expect(atTop.botCorner < 0.01 && atTop.botMid < 0.2, "real display rounds and fades clipped bottom after displayIfNeeded")

    let atMid = renderViewportAlpha(scrollY: 220)
    expect(atMid.topCorner < 0.01 && atMid.topMid < 0.2, "mid scroll rounds and fades top")
    expect(atMid.botCorner < 0.01 && atMid.botMid < 0.2, "mid scroll rounds and fades bottom even for appended square cards")

    let atBottom = renderViewportAlpha(scrollY: 900 - 280)
    expect(atBottom.topCorner < 0.01 && atBottom.topMid < 0.2, "bottom scroll keeps top rounded and faded")
    expect(atBottom.botCorner < 0.01 && atBottom.botMid > 0.95,
           "bottom scroll clips even a square appended card to 14 pt corners while keeping the bottom rim opaque")

    print("PASS: \(checks) quota scroll checks")
}
