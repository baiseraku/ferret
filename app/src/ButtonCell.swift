import Cocoa

/// 按钮绘制几何：左右内边距、图标到文字的间距与纯图标按钮的边长。
/// 统一收在一处，保证所有胶囊按钮与图标按钮的留白一致。
enum ButtonMetrics {
    /// 按钮左/右边缘到内容（图标或文字）的内边距。
    static let horizontalInset: CGFloat = 11
    /// 图标到文字的间距：几何 5 pt，叠加符号自带留白后视觉约 6 pt。
    static let iconGap: CGFloat = 5
    /// 纯图标按钮的边长：图标在热区正中，四周留出舒适余量。
    static let iconSide: CGFloat = 26
}

/// 带内边距的按钮单元格。
/// NSButtonCell 对无边框按钮把图标画在 x=0、图标到文字固定 2 pt。
/// 图标改由 TintButton 自己绘制，这里只负责把文字推到内边距与图标之后。
final class InsetButtonCell: NSButtonCell {
    var horizontalInset: CGFloat = ButtonMetrics.horizontalInset
    var iconGap: CGFloat = ButtonMetrics.iconGap
    /// 图标占位宽度：单元格据此决定文字从哪儿起画。
    var iconWidth: CGFloat = 0

    override func imageRect(forBounds cellFrame: NSRect) -> NSRect { .zero }

    override func titleRect(forBounds cellFrame: NSRect) -> NSRect {
        guard !title.isEmpty || attributedTitle.length > 0 else { return .zero }
        let x = cellFrame.minX + horizontalInset + iconWidth + (iconWidth > 0 ? iconGap : 0)
        return NSRect(x: x, y: cellFrame.minY,
                      width: max(0, cellFrame.maxX - horizontalInset - x),
                      height: cellFrame.height)
    }
}
