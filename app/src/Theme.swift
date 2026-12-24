import Cocoa

enum Theme {
    static func adaptive(_ light: NSColor, _ dark: NSColor) -> NSColor {
        NSColor(name: nil) { appearance in
            appearance.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua ? dark : light
        }
    }

    static func hex(_ value: UInt32) -> NSColor {
        NSColor(srgbRed: CGFloat((value >> 16) & 0xFF) / 255,
                green: CGFloat((value >> 8) & 0xFF) / 255,
                blue: CGFloat(value & 0xFF) / 255,
                alpha: 1)
    }

    static let windowWash = adaptive(.white.withAlphaComponent(0.25), .black.withAlphaComponent(0.18))
    static let cardBG = adaptive(.white.withAlphaComponent(0.74), hex(0x111317).withAlphaComponent(0.89))
    static let raisedBG = adaptive(.black.withAlphaComponent(0.06), hex(0x555C66).withAlphaComponent(0.30))
    static let hover = adaptive(.black.withAlphaComponent(0.07), .white.withAlphaComponent(0.10))
    static let hoverLifted = adaptive(.black.withAlphaComponent(0.12), .white.withAlphaComponent(0.17))
    static let rowSelected = adaptive(.black.withAlphaComponent(0.11), .white.withAlphaComponent(0.14))
    static let rowSelectedBorder = adaptive(.black.withAlphaComponent(0.08), .white.withAlphaComponent(0.15))
    static let glassRim = adaptive(.white.withAlphaComponent(0.82), .white.withAlphaComponent(0.15))
    static let floatingCaptionWash = adaptive(.white.withAlphaComponent(0.32), hex(0x111317).withAlphaComponent(0.42))
    static let floatingCaptionRim = adaptive(.black.withAlphaComponent(0.10), .white.withAlphaComponent(0.18))
    static let sheetRowBG = adaptive(hex(0x636F83).withAlphaComponent(0.095), hex(0x30333A).withAlphaComponent(0.58))
    static let sheetRowBorder = adaptive(hex(0x373F4E).withAlphaComponent(0.25), .white.withAlphaComponent(0.16))
    static let border = adaptive(.black.withAlphaComponent(0.15), .white.withAlphaComponent(0.20))
    static let separator = adaptive(.black.withAlphaComponent(0.11), .white.withAlphaComponent(0.13))

    static let accent = adaptive(hex(0x1B7F5F), hex(0x4CC39A))
    static let accentSoft = adaptive(hex(0xCBEDDE).withAlphaComponent(0.70),
                                     hex(0x112F26).withAlphaComponent(0.74))
    static let primaryFill = adaptive(hex(0x0D4A39), hex(0x104D3F))
    static let primaryBacking = adaptive(hex(0x0D4A39).withAlphaComponent(0.94),
                                         hex(0x104D3F).withAlphaComponent(0.94))
    static let primaryHoverLifted = adaptive(hex(0x063B2C).withAlphaComponent(0.72),
                                             hex(0x22644F).withAlphaComponent(0.72))

    static let menuGreen = adaptive(hex(0x12492D), hex(0x8DE9AD))
    static let menuOrange = adaptive(hex(0x673000), hex(0xFFDCAF))
    static let menuRed = adaptive(hex(0x8B201C), hex(0xFFAAA4))
    static let bad = adaptive(hex(0xC0392B), hex(0xFF8A80))
    static let badSoft = adaptive(hex(0xF8DBD7).withAlphaComponent(0.73),
                                  hex(0x3B1F23).withAlphaComponent(0.76))

    static let mutedText = adaptive(hex(0x32353B), hex(0xDDE1E7))
    static let progressTrack = adaptive(hex(0xE1E5E9), hex(0x363B43))
    static let paceGlassShadow = adaptive(.black.withAlphaComponent(0.16), .black.withAlphaComponent(0.44))
    static let paceGlassTop = NSColor.white.withAlphaComponent(0.94)
    static let paceGlassMiddle = adaptive(hex(0xA3AFB8).withAlphaComponent(0.42),
                                          hex(0x465565).withAlphaComponent(0.54))
    static let paceGlassBottom = adaptive(hex(0xEDF5FF).withAlphaComponent(0.82),
                                          hex(0xC8E4F9).withAlphaComponent(0.76))
    static let paceGlassBorder = adaptive(hex(0x28333D).withAlphaComponent(0.81),
                                          hex(0xEAF6FF).withAlphaComponent(0.79))
    static let paceGlassHighlight = NSColor.white.withAlphaComponent(0.96)
    static let barGreen = adaptive(hex(0x176B50), hex(0x69D4AE))
    static let barAmber = adaptive(hex(0x864A00), hex(0xF2B947))
    static let barRed = adaptive(hex(0xA32720), hex(0xFF9F98))

    /// 剩余 > 40% 用绿，15–40% 用琥珀，< 15% 用红。
    static func barTint(for percent: Double) -> NSColor {
        if percent > 40 { return barGreen }
        if percent >= 15 { return barAmber }
        return barRed
    }
}
