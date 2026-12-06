import AppKit

private func iconBitmap(width: Int, height: Int) -> CGContext {
    CGContext(data: nil, width: width, height: height, bitsPerComponent: 8, bytesPerRow: 0,
              space: CGColorSpace(name: CGColorSpace.sRGB)!,
              bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue | CGBitmapInfo.byteOrder32Big.rawValue)!
}

private func drawIcon(_ image: NSImage, scale: Int) -> CGContext {
    let context = iconBitmap(width: Int(image.size.width) * scale, height: Int(image.size.height) * scale)
    context.scaleBy(x: CGFloat(scale), y: CGFloat(scale))
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = NSGraphicsContext(cgContext: context, flipped: false)
    image.draw(in: NSRect(origin: .zero, size: image.size))
    NSGraphicsContext.restoreGraphicsState()
    return context
}

private func iconAlpha(_ bitmap: CGContext) -> [UInt8] {
    let bytes = bitmap.data!.assumingMemoryBound(to: UInt8.self)
    return (0..<bitmap.height).flatMap { row in
        (0..<bitmap.width).map { column in bytes[row * bitmap.bytesPerRow + column * 4 + 3] }
    }
}

func runStatusBarIconTests() throws {
    var checks = 0
    func expect(_ condition: @autoclosure () -> Bool, _ message: String) throws {
        checks += 1
        guard condition() else { throw NSError(domain: "StatusBarIconTests", code: 1,
                                               userInfo: [NSLocalizedDescriptionKey: message]) }
    }

    let idle = FerretIcon.statusBarImage()
    let reminder = FerretIcon.statusBarPreviewStaticImage()
    let frames = FerretIcon.statusBarAnimatedFrames()
    let size = NSSize(width: 20, height: 18)
    try expect(idle.size == size && idle.isTemplate, "Idle icon is a 20 × 18 pt template")
    try expect(reminder.size == size && reminder.isTemplate, "Reminder is a 20 × 18 pt template")
    try expect((6...8).contains(frames.count), "Animation has six to eight frames")
    try expect(frames.allSatisfy { $0.size == size && $0.isTemplate }, "All frames are 20 × 18 pt templates")
    try expect(zip(frames, FerretIcon.statusBarAnimatedFrames()).allSatisfy { $0 === $1 }, "Animation images are cached")

    for scale in 1...3 {
        let width = Int(size.width) * scale
        let height = Int(size.height) * scale
        let masks = frames.map { iconAlpha(drawIcon($0, scale: scale)) }
        for (index, mask) in masks.enumerated() {
            try expect(mask != masks[(index + 1) % masks.count], "Frame \(index) changes at \(scale)×, including the loop seam")
            let edgeRows = mask.prefix(width) + mask.suffix(width)
            try expect(edgeRows.allSatisfy { $0 == 0 } && (0..<height).allSatisfy {
                mask[$0 * width] == 0 && mask[$0 * width + width - 1] == 0
            }, "Frame \(index) leaves all four edges transparent at \(scale)×")
        }
        try expect(iconAlpha(drawIcon(reminder, scale: scale)) != iconAlpha(drawIcon(idle, scale: scale)),
                   "Reminder differs from idle at \(scale)×")
    }

    _ = NSApplication.shared
    var reducedMotion = false
    let controller = StatusBarController(quotaClient: QuotaClient(), reduceMotion: { reducedMotion })
    let idleButtonImage = controller.statusButton?.image
    try expect(idleButtonImage != nil && !controller.isPreviewAnimating, "Menu bar begins idle")
    controller.setPreviewActive(true, count: 2)
    try expect(controller.isPreviewAnimating && controller.statusButton?.image === frames[0], "Nonempty list starts animation")
    try expect(controller.statusButton?.toolTip?.hasSuffix("\n文件预览：2 个文件") == true, "Tooltip includes preview count")

    let deadline = Date(timeIntervalSinceNow: 1)
    while controller.statusButton?.image === frames[0] && Date() < deadline {
        RunLoop.current.run(until: Date(timeIntervalSinceNow: 0.01))
    }
    let runningFrame = controller.statusButton?.image
    try expect(runningFrame !== frames[0] && frames.contains { $0 === runningFrame }, "Timer advances to another cached frame")
    controller.setPreviewActive(true, count: 1)
    controller.update(serverName: "Lab", sshText: "SSH 正常", sshOK: true, proxy: nil)
    try expect(controller.statusButton?.image === runningFrame && controller.isPreviewAnimating,
               "Changes to a nonempty count preserve the current frame")
    try expect(controller.statusButton?.toolTip == "Ferret · Lab\nSSH 正常\n代理尚未检查\n文件预览：1 个文件",
               "Connection updates preserve the current preview count")

    controller.setSleeping(true)
    try expect(!controller.isPreviewAnimating && controller.statusButton?.image === reminder, "Sleep pauses the timer")
    controller.setSleeping(false)
    try expect(controller.isPreviewAnimating, "Wake with files resumes animation")

    func postDisplayOptionsChange() {
        NSWorkspace.shared.notificationCenter.post(name: NSWorkspace.accessibilityDisplayOptionsDidChangeNotification,
                                                   object: NSWorkspace.shared)
    }
    reducedMotion = true
    postDisplayOptionsChange()
    try expect(!controller.isPreviewAnimating && controller.statusButton?.image === reminder,
               "Enabling Reduce Motion immediately shows the reminder")
    controller.setSleeping(true)
    controller.setSleeping(false)
    try expect(!controller.isPreviewAnimating && controller.statusButton?.image === reminder,
               "Waking with Reduce Motion keeps the reminder")
    reducedMotion = false
    postDisplayOptionsChange()
    try expect(controller.isPreviewAnimating, "Disabling Reduce Motion resumes animation")

    controller.setPreviewActive(false, count: 0)
    try expect(!controller.isPreviewAnimating && controller.statusButton?.image === idleButtonImage,
               "Empty list stops animation and restores the idle image synchronously")
    try expect(controller.statusButton?.toolTip?.contains("文件预览") == false, "Empty list removes preview count")
    reducedMotion = true
    postDisplayOptionsChange()
    try expect(controller.statusButton?.image === idleButtonImage, "Reduce Motion leaves an empty list idle")
    controller.setPreviewActive(true, count: 1)
    try expect(!controller.isPreviewAnimating && controller.statusButton?.image === reminder,
               "Opening files with Reduce Motion starts with the reminder")

    var clickReduced = false
    let clickController = StatusBarController(quotaClient: QuotaClient(), frameInterval: 0.015,
                                              reduceMotion: { clickReduced })
    let clickIdle = clickController.statusButton?.image
    clickController.playClickAnimation()
    try expect(clickController.isPreviewAnimating && clickController.isOneShotAnimating
               && clickController.statusButton?.image === frames[0],
               "Clicking idle icon starts a one-shot animation from frame 0")
    var seenFrames: [Int] = [0]
    let oneShotDeadline = Date(timeIntervalSinceNow: 1.5)
    while clickController.isPreviewAnimating && Date() < oneShotDeadline {
        RunLoop.current.run(until: Date(timeIntervalSinceNow: 0.005))
        if let current = clickController.statusButton?.image,
           let idx = frames.firstIndex(where: { $0 === current }),
           seenFrames.last != idx {
            seenFrames.append(idx)
        }
    }
    try expect(!clickController.isPreviewAnimating && !clickController.isOneShotAnimating
               && clickController.statusButton?.image === clickIdle,
               "One-shot click animation stops after one cycle and restores idle image")
    try expect(seenFrames.count >= 4 && seenFrames.last == frames.count - 1,
               "One-shot animation plays through to the final frame before stopping")

    clickController.playClickAnimation()
    let restartDeadline = Date(timeIntervalSinceNow: 0.5)
    while clickController.statusButton?.image === frames[0] && Date() < restartDeadline {
        RunLoop.current.run(until: Date(timeIntervalSinceNow: 0.005))
    }
    clickController.playClickAnimation()
    try expect(clickController.isOneShotAnimating && clickController.statusButton?.image === frames[0],
               "Clicking again mid-cycle restarts one-shot from frame 0")

    clickController.setPreviewActive(true, count: 1)
    try expect(clickController.isPreviewAnimating && !clickController.isOneShotAnimating,
               "Opening preview files during one-shot promotes it to continuous loop")
    let loopDeadline = Date(timeIntervalSinceNow: 0.25)
    while Date() < loopDeadline {
        RunLoop.current.run(until: Date(timeIntervalSinceNow: 0.01))
    }
    try expect(clickController.isPreviewAnimating && !clickController.isOneShotAnimating,
               "Promoted loop keeps running past one cycle")
    clickController.playClickAnimation()
    try expect(clickController.isPreviewAnimating && !clickController.isOneShotAnimating,
               "Clicking while preview files exist preserves continuous loop")

    clickController.setPreviewActive(false, count: 0)
    clickController.playClickAnimation()
    clickController.setSleeping(true)
    try expect(!clickController.isPreviewAnimating && !clickController.isOneShotAnimating
               && clickController.statusButton?.image === clickIdle,
               "Sleep cancels an in-flight one-shot and restores idle image")
    clickController.playClickAnimation()
    try expect(!clickController.isPreviewAnimating && clickController.statusButton?.image === clickIdle,
               "Clicking while sleeping does not start animation")
    clickController.setSleeping(false)
    try expect(!clickController.isPreviewAnimating && clickController.statusButton?.image === clickIdle,
               "Waking after cancelled one-shot stays idle")

    clickController.playClickAnimation()
    clickReduced = true
    postDisplayOptionsChange()
    try expect(!clickController.isPreviewAnimating && !clickController.isOneShotAnimating
               && clickController.statusButton?.image === clickIdle,
               "Enabling Reduce Motion cancels one-shot and restores idle image")
    clickController.playClickAnimation()
    try expect(!clickController.isPreviewAnimating && clickController.statusButton?.image === clickIdle,
               "Clicking with Reduce Motion enabled stays idle")

    print("PASS: \(checks) status bar icon checks")
}

func captureMenubarFrames(to destination: URL) throws {
    let images = [FerretIcon.statusBarImage(), FerretIcon.statusBarPreviewStaticImage()]
        + FerretIcon.statusBarAnimatedFrames()
    let labels = ["Idle", "Reduce Motion"] + (1...(images.count - 2)).map { "Frame \($0)" }
    let masks = images.map { drawIcon($0, scale: 2).makeImage()! }
    let sheet = iconBitmap(width: 1040, height: 436)
    sheet.setFillColor(CGColor(gray: 0.95, alpha: 1))
    sheet.fill(CGRect(x: 0, y: 0, width: sheet.width, height: sheet.height))

    func rect(_ x: Int, _ y: Int, _ width: Int, _ height: Int) -> CGRect {
        CGRect(x: x, y: sheet.height - y - height, width: width, height: height)
    }

    func label(_ caption: String, _ x: Int, _ y: Int, color: NSColor, font: NSFont, centered: Bool = false) {
        let string = NSAttributedString(string: caption, attributes: [.font: font, .foregroundColor: color])
        let size = string.size()
        string.draw(at: NSPoint(x: CGFloat(x) - (centered ? size.width / 2 : 0),
                                y: CGFloat(sheet.height - y) - size.height))
    }

    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = NSGraphicsContext(cgContext: sheet, flipped: false)
    label("Ferret menu bar frames", 24, 15, color: .black, font: .systemFont(ofSize: 22, weight: .semibold))
    for (top, title, background, foreground) in [
        (56, "Light", NSColor(srgbRed: 0.92, green: 0.93, blue: 0.93, alpha: 1), NSColor.black),
        (245, "Dark", NSColor(srgbRed: 0.14, green: 0.15, blue: 0.16, alpha: 1), NSColor.white)
    ] {
        sheet.setFillColor(background.cgColor)
        sheet.fill(rect(16, top, 1008, 175))
        label(title, 32, top + 11, color: foreground, font: .boldSystemFont(ofSize: 13))
        label("2×", 32, top + 52, color: foreground, font: .monospacedDigitSystemFont(ofSize: 13, weight: .medium))
        label("4×", 32, top + 121, color: foreground, font: .monospacedDigitSystemFont(ofSize: 13, weight: .medium))
        for (index, mask) in masks.enumerated() {
            let center = 124 + index * 94
            label(labels[index], center, top + 11, color: foreground, font: .systemFont(ofSize: 12), centered: true)
            let tint = iconBitmap(width: mask.width, height: mask.height)
            let bounds = CGRect(x: 0, y: 0, width: mask.width, height: mask.height)
            tint.draw(mask, in: bounds)
            tint.setBlendMode(.sourceIn)
            tint.setFillColor(foreground.cgColor)
            tint.fill(bounds)
            let image = tint.makeImage()!
            sheet.interpolationQuality = .none
            sheet.draw(image, in: rect(center - 20, top + 38, 40, 36))
            sheet.draw(image, in: rect(center - 40, top + 93, 80, 72))
        }
    }
    NSGraphicsContext.restoreGraphicsState()

    try FileManager.default.createDirectory(at: destination.deletingLastPathComponent(), withIntermediateDirectories: true)
    let png = NSBitmapImageRep(cgImage: sheet.makeImage()!).representation(using: .png, properties: [:])!
    try png.write(to: destination, options: .atomic)
}
