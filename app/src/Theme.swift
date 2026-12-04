import Cocoa

// MARK: - 外观：浅色温润米白/暖灰纸感，深色深炭黑/暖黑曜石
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

    // 层阶：主画布 → 侧栏 → 卡片 → 内嵌块。深色侧栏比画布更暗，靠 1 pt 分隔线区分。
    static let windowBG = adaptive(hex(0xFBFAF7), hex(0x1A1918))
    static let sidebarBG = adaptive(hex(0xF2EFE9), hex(0x121110))
    static let cardBG = adaptive(hex(0xFFFFFF), hex(0x242322))
    static let raisedBG = adaptive(hex(0xF6F3EE), hex(0x2D2B29))
    static let hover = adaptive(hex(0xECE9E3), hex(0x2E2C2A))
    static let rowSelected = adaptive(hex(0xE4E0D8), hex(0x353331))
    static let border = adaptive(hex(0xE0DCD4), hex(0x34322F))
    // 1 pt 精细分隔线：比 border 更轻，用于列表行之间、分区之间。
    static let separator = adaptive(hex(0xEAE6DF), hex(0x2A2826))

    // 克制的森绿/松石主强调色：accent 用于填充与状态点，menuGreen 用于文字。
    static let accent = adaptive(hex(0x1B7F5F), hex(0x4CC39A))
    static let accentSoft = adaptive(hex(0xE4F1EC), hex(0x16302A))
    // 唯一主操作按钮的底色：配白字在两种外观下都 ≥ 5:1。
    static let primaryFill = adaptive(hex(0x17694E), hex(0x1F7A5C))

    // 语义状态色（文字）：正常绿、低额/旧态琥珀、异常红。
    static let menuGreen = adaptive(hex(0x185C36), hex(0x7EDBA0))
    static let menuOrange = adaptive(hex(0x894000), hex(0xFFBB78))
    static let menuRed = adaptive(hex(0xB3261E), hex(0xFF8A80))
    static let bad = adaptive(hex(0xC0392B), hex(0xFF8A80))
    static let badSoft = adaptive(hex(0xFBEAE7), hex(0x3A1D1A))

    // 次级文字：浅色 #565350 / 深色 #B0ACA3，在所有层阶上都 ≥ 6:1。
    static let mutedText = adaptive(hex(0x565350), hex(0xB0ACA3))

    // 进度条：轨道 + 按剩余比例语义化的填色，填色相对轨道 ≥ 4.5:1。
    static let progressTrack = adaptive(hex(0xE8E4DC), hex(0x3A3835))
    static let barGreen = adaptive(hex(0x1A6F54), hex(0x4CC39A))
    static let barAmber = adaptive(hex(0x8F5408), hex(0xE0A030))
    static let barRed = adaptive(hex(0xB3261E), hex(0xFF8A80))

    /// 进度条填色：剩余 > 40% 健康绿，15–40% 警示琥珀，< 15% 告急红。
    static func barTint(for percent: Double) -> NSColor {
        if percent > 40 { return barGreen }
        if percent >= 15 { return barAmber }
        return barRed
    }
}
