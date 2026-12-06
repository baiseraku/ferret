import AppKit

enum PreviewAnnotationTool: String, CaseIterable {
    case oval, rectangle, arrow, pen, number, text

    var presentation: (symbol: String, label: String) {
        switch self {
        case .oval: ("oval", "椭圆圈")
        case .rectangle: ("rectangle", "矩形框")
        case .arrow: ("arrow.up.right", "箭头")
        case .pen: ("scribble", "自由画笔")
        case .number: ("number.circle", "编号圆点")
        case .text: ("textformat", "文字")
        }
    }
}

enum PreviewAnnotationColor: CaseIterable {
    case red, orange, blue, yellow

    var swatch: NSColor {
        switch self {
        case .red: Theme.hex(0xFF3B30)
        case .orange: Theme.hex(0xFF9500)
        case .blue: Theme.hex(0x007AFF)
        case .yellow: Theme.hex(0xFFCC00)
        }
    }

    var label: String {
        switch self {
        case .red: "红色"
        case .orange: "橙色"
        case .blue: "蓝色"
        case .yellow: "黄色"
        }
    }
}

struct PreviewAnnotation: Equatable {
    enum Shape: Equatable {
        case oval(CGPoint, CGPoint)
        case rectangle(CGPoint, CGPoint)
        case arrow(CGPoint, CGPoint)
        case pen([CGPoint])
        case number(Int, center: CGPoint, radius: CGFloat)
        case text(String, origin: CGPoint)
    }

    static let defaultRadius: CGFloat = 0.041
    static let radiusRange: ClosedRange<CGFloat> = 0.018...0.18

    let id: UUID
    let color: PreviewAnnotationColor
    var shape: Shape

    init(id: UUID = UUID(), color: PreviewAnnotationColor, shape: Shape) {
        self.id = id
        self.color = color
        self.shape = shape
    }

    static func unitPoint(_ point: CGPoint) -> CGPoint {
        CGPoint(x: min(max(0, point.x), 1), y: min(max(0, point.y), 1))
    }

    mutating func moveNumber(to center: CGPoint) {
        guard case let .number(value, _, radius) = shape else { return }
        shape = .number(value, center: Self.unitPoint(center), radius: radius)
    }

    mutating func resizeNumber(to radius: CGFloat) {
        guard case let .number(value, center, _) = shape else { return }
        shape = .number(value, center: center, radius: Self.clampRadius(radius))
    }

    static func clampRadius(_ radius: CGFloat) -> CGFloat {
        min(max(radius, radiusRange.lowerBound), radiusRange.upperBound)
    }
}

final class PreviewAnnotationDraft {
    typealias Pages = [Int: [PreviewAnnotation]]

    var tool: PreviewAnnotationTool = .oval
    var color: PreviewAnnotationColor = .red
    private(set) var pages: Pages = [:]
    private var undoStack: [Pages] = []
    private var redoStack: [Pages] = []

    var annotatedPages: [Int] { pages.keys.sorted() }
    var canUndo: Bool { !undoStack.isEmpty }
    var canRedo: Bool { !redoStack.isEmpty }
    var nextNumber: Int {
        let numbers = pages.values.joined().compactMap { mark -> Int? in
            if case let .number(value, _, _) = mark.shape { return value }
            return nil
        }
        return (numbers.max() ?? 0) + 1
    }

    func put(_ mark: PreviewAnnotation, on page: Int) {
        var updated = pages
        var marks = updated[page, default: []]
        if let index = marks.firstIndex(where: { $0.id == mark.id }) {
            marks[index] = mark
        } else {
            marks.append(mark)
        }
        updated[page] = marks
        change(to: updated)
    }

    func clear() { change(to: [:]) }

    func undo() {
        guard let previous = undoStack.popLast() else { return }
        redoStack.append(pages)
        pages = previous
    }

    func redo() {
        guard let next = redoStack.popLast() else { return }
        undoStack.append(pages)
        pages = next
    }

    private func change(to updated: Pages) {
        guard pages != updated else { return }
        undoStack.append(pages)
        redoStack.removeAll()
        pages = updated
    }
}

struct PreviewAnnotationExport {
    let url: URL
    let title: String
    let source: PreviewItem
    let page: Int?
    let width: Int
    let height: Int
    let bytes: Int
}
