import Foundation

/// 把一组代理环境变量写进 shell 启动文件的带标记函数段。
///
/// 只包装指定命令；关闭时按字节还原原文件，不影响其它配置。
struct ShellProxyBlock {
    let startupFile: URL
    let beginMarker: String
    let endMarker: String
    let functions: [String]
    let environment: [(name: String, value: String)]

    var isEnabled: Bool {
        guard let contents = try? Data(contentsOf: startupFile) else { return false }
        return Self.blockStart(marker: beginMarker, in: contents) != nil
    }

    func setEnabled(_ enabled: Bool) throws {
        let file = startupFile.resolvingSymlinksInPath()
        let original: Data?
        do {
            original = try Data(contentsOf: file)
        } catch let error as CocoaError where error.code == .fileReadNoSuchFile {
            original = nil
        }
        let contents = original ?? Data()

        if let start = Self.blockStart(marker: beginMarker, in: contents) {
            guard let end = contents.range(of: Data("\n\(endMarker)\n".utf8),
                                           in: start..<contents.endIndex) else {
                throw StartupFileError.incompleteBlock(name: beginMarker)
            }
            if enabled { return }

            var restored = Data(contents[..<start])
            let following = contents[end.upperBound...]
            if let last = restored.last, let first = following.first, last != 10, first != 10 {
                restored.append(10)
            }
            restored.append(contentsOf: following)
            let createdFile = start == 0 && contents.first != 10
            if createdFile && restored.isEmpty {
                try FileManager.default.removeItem(at: file)
            } else {
                try restored.write(to: file, options: .atomic)
            }
        } else if enabled {
            var updated = contents
            // 额外换行属于 Ferret 的配置段，以便关闭时按原样还原已有文件。
            if original != nil { updated.append(10) }
            updated.append(contentsOf: text.utf8)
            try updated.write(to: file, options: .atomic)
        }
    }

    /// 由标记、函数和一个空行组成；末尾只有一个换行，关闭时才能精确还原。
    var text: String {
        var lines = [beginMarker]
        for name in functions { lines.append(functionBody(name)) }
        lines.append(endMarker)
        return lines.joined(separator: "\n") + "\n"
    }

    private func functionBody(_ name: String) -> String {
        let assignments = environment
            .map { "\($0.name)='\($0.value)'" }
            .joined(separator: " ")
        return [
            "function \(name) {",
            "    if /usr/bin/grep -Fqx '\(beginMarker)' \"$HOME/.zshrc\" 2>/dev/null; then",
            "        \(assignments) command \(name) \"$@\"",
            "    else",
            "        command \(name) \"$@\"",
            "    fi",
            "}",
        ].joined(separator: "\n")
    }

    private static func blockStart(marker: String, in contents: Data) -> Data.Index? {
        let needle = Data("\(marker)\n".utf8)
        if contents.starts(with: needle) { return contents.startIndex }
        return contents.range(of: Data([10]) + needle)?.lowerBound
    }
}

enum StartupFileError: LocalizedError {
    case incompleteBlock(name: String)

    var errorDescription: String? {
        switch self {
        case .incompleteBlock(let name):
            return "检测到不完整的 Ferret CLI 代理配置段（\(name)），请检查 .zshrc。"
        }
    }
}
