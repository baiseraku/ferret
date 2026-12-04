#!/usr/bin/env swift
import AppKit

private enum ArtworkError: Error {
    case bitmap, cannotEncode
}

private let colorSpace = CGColorSpace(name: CGColorSpace.sRGB)!
private let designSize: CGFloat = 1024

private func rgb(_ hex: UInt32) -> CGColor {
    CGColor(
        srgbRed: CGFloat((hex >> 16) & 255) / 255,
        green: CGFloat((hex >> 8) & 255) / 255,
        blue: CGFloat(hex & 255) / 255,
        alpha: 1
    )
}

private extension CGMutablePath {
    func move(_ x: CGFloat, _ y: CGFloat) { move(to: CGPoint(x: x, y: y)) }

    func curve(_ x1: CGFloat, _ y1: CGFloat, _ x2: CGFloat, _ y2: CGFloat, _ x: CGFloat, _ y: CGFloat) {
        addCurve(to: CGPoint(x: x, y: y), control1: CGPoint(x: x1, y: y1), control2: CGPoint(x: x2, y: y2))
    }
}

private func platePath() -> CGPath {
    let path = CGMutablePath()
    path.move(296, 100)
    path.addLine(to: CGPoint(x: 728, y: 100))
    path.curve(847, 100, 924, 177, 924, 296)
    path.addLine(to: CGPoint(x: 924, y: 728))
    path.curve(924, 847, 847, 924, 728, 924)
    path.addLine(to: CGPoint(x: 296, y: 924))
    path.curve(177, 924, 100, 847, 100, 728)
    path.addLine(to: CGPoint(x: 100, y: 296))
    path.curve(100, 177, 177, 100, 296, 100)
    path.closeSubpath()
    return path
}

private func ferretSilhouette() -> CGPath {
    let path = CGMutablePath()

    // Round ear, sloping brow and a short, blunt nose.
    path.move(594, 403)
    path.curve(608, 385, 623, 370, 638, 362)
    path.curve(626, 347, 627, 323, 642, 312)
    path.curve(655, 302, 680, 305, 691, 319)
    path.curve(698, 328, 699, 341, 697, 348)
    path.curve(731, 347, 762, 362, 785, 388)
    path.curve(798, 401, 815, 406, 832, 411)
    path.curve(847, 416, 844, 431, 834, 439)
    path.curve(818, 450, 790, 455, 774, 456)

    // The throat tucks into a narrow neck before the foreleg turns forward.
    path.curve(750, 466, 736, 486, 723, 509)
    path.curve(713, 527, 703, 543, 690, 553)
    path.curve(692, 582, 701, 606, 728, 618)
    path.curve(743, 626, 737, 642, 720, 642)
    path.curve(675, 642, 650, 622, 634, 587)
    path.curve(598, 609, 552, 624, 500, 627)
    path.curve(471, 628, 443, 625, 418, 619)
    path.curve(411, 645, 417, 666, 442, 680)
    path.curve(455, 689, 451, 706, 433, 706)
    path.curve(399, 706, 370, 685, 362, 656)
    path.curve(358, 642, 357, 624, 359, 605)

    // Long, tapering tail sweeps up at the opposite end of the body.
    path.curve(311, 598, 263, 578, 227, 543)
    path.curve(188, 504, 174, 447, 188, 407)
    path.curve(193, 393, 204, 395, 207, 409)
    path.curve(215, 452, 234, 485, 268, 504)
    path.curve(295, 520, 323, 523, 349, 514)
    path.curve(384, 461, 444, 440, 518, 440)
    path.curve(551, 440, 573, 424, 594, 403)
    path.closeSubpath()
    return path
}

private func faceMark(small: Bool) -> CGPath {
    let path = CGMutablePath()
    path.move(654, 398)
    path.curve(677, 373, 723, 370, 755, 392)
    path.curve(774, 406, 790, 415, 819, 421)
    path.curve(800, 433, 771, 431, 749, 442)
    path.curve(726, 453, 719, 479, 691, small ? 486 : 478)
    path.curve(673, 477, 658, 470, 648, 460)
    path.curve(669, 450, 671, 438, 665, 429)
    path.curve(659, 421, 650, 418, 643, 415)
    path.curve(644, 408, 649, 402, 654, 398)
    path.closeSubpath()
    return path
}

private func fill(_ path: CGPath, color: CGColor, in context: CGContext) {
    context.addPath(path)
    context.setFillColor(color)
    context.fillPath()
}

private func renderIcon(pixels: Int) throws -> CGImage {
    guard let context = CGContext(
        data: nil, width: pixels, height: pixels,
        bitsPerComponent: 8, bytesPerRow: 0, space: colorSpace,
        bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue
    ) else { throw ArtworkError.bitmap }

    context.translateBy(x: 0, y: CGFloat(pixels))
    let ratio = CGFloat(pixels) / designSize
    context.scaleBy(x: ratio, y: -ratio)

    let plate = platePath()
    context.saveGState()
    context.addPath(plate)
    context.clip()
    let paper = CGGradient(
        colorsSpace: colorSpace, colors: [rgb(0xF5F3EA), rgb(0xE7E5D9)] as CFArray,
        locations: [0, 1]
    )!
    context.drawLinearGradient(paper, start: CGPoint(x: 512, y: 100), end: CGPoint(x: 512, y: 924), options: [])
    context.restoreGState()

    if pixels >= 128 {
        context.addPath(plate)
        context.setStrokeColor(rgb(0xD9D7CB))
        context.setLineWidth(1.5)
        context.strokePath()
    }

    let small = pixels <= 32
    let subjectScale: CGFloat = 1.22
    context.translateBy(x: 512, y: 512)
    context.scaleBy(x: subjectScale, y: subjectScale)
    context.translateBy(x: -512, y: -506)
    context.setBlendMode(.sourceAtop)
    let ink = rgb(0x293238)
    fill(ferretSilhouette(), color: ink, in: context)
    fill(faceMark(small: small), color: rgb(0xF3F0E1), in: context)

    let eye: CGFloat = pixels == 16 ? 46 : (small ? 31 : 25)
    context.setFillColor(ink)
    context.fillEllipse(in: CGRect(x: 719 - eye / 2, y: 413 - eye / 2, width: eye, height: eye))

    if pixels >= 64 {
        let ear = CGMutablePath()
        ear.move(644, 346)
        ear.curve(640, 332, 654, 321, 667, 325)
        ear.curve(677, 327, 684, 334, 681, 342)
        ear.curve(670, 339, 658, 340, 644, 346)
        ear.closeSubpath()
        fill(ear, color: rgb(0xA89C86), in: context)
    }

    guard let image = context.makeImage() else { throw ArtworkError.bitmap }
    return image
}

private func png(_ image: CGImage) throws -> Data {
    guard let data = NSBitmapImageRep(cgImage: image).representation(using: .png, properties: [:]) else {
        throw ArtworkError.cannotEncode
    }
    return data
}

private let arguments = Array(CommandLine.arguments.dropFirst())
guard arguments.count <= 2 else {
    FileHandle.standardError.write(Data("Usage: makeicon.swift [AppIcon.iconset] [preview-directory]\n".utf8))
    exit(64)
}
private let iconset = URL(fileURLWithPath: arguments.first ?? "AppIcon.iconset", isDirectory: true)
private let previews = arguments.dropFirst().first.map { URL(fileURLWithPath: $0, isDirectory: true) }

try FileManager.default.createDirectory(at: iconset, withIntermediateDirectories: true)
if let previews { try FileManager.default.createDirectory(at: previews, withIntermediateDirectories: true) }

private var images = [Int: Data]()
for points in [16, 32, 128, 256, 512] {
    for scale in [1, 2] {
        let pixels = points * scale
        let data: Data
        if let rendered = images[pixels] {
            data = rendered
        } else {
            data = try png(renderIcon(pixels: pixels))
            images[pixels] = data
        }
        let suffix = scale == 2 ? "@2x" : ""
        try data.write(to: iconset.appendingPathComponent("icon_\(points)x\(points)\(suffix).png"), options: .atomic)
        if let previews, [16, 32, 64, 256, 1024].contains(pixels) {
            try data.write(to: previews.appendingPathComponent("Ferret-\(pixels).png"), options: .atomic)
        }
    }
}
