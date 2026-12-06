import Darwin
import Foundation

final class PreviewAnnotationStore {
    private let fm = FileManager.default
    let directory: URL
    private var runLock: Int32 = -1
    private var startupError: Error?
    private var batch = 0
    private(set) var exports: [PreviewAnnotationExport] = []

    init(root: URL? = nil) {
        let root = root ?? URL(fileURLWithPath: NSHomeDirectory(), isDirectory: true)
            .appendingPathComponent("Library/Caches/Ferret/annotations", isDirectory: true)
        directory = root.appendingPathComponent(UUID().uuidString, isDirectory: true)
        do {
            try fm.createDirectory(at: root, withIntermediateDirectories: true,
                                   attributes: [.posixPermissions: 0o700])
            let lock = try Self.openDirectory(root)
            defer { close(lock) }
            guard flock(lock, LOCK_EX) == 0 else { throw Self.posixError }
            try sweep(root)
            try fm.createDirectory(at: directory, withIntermediateDirectories: false,
                                   attributes: [.posixPermissions: 0o700])
            let current = try Self.openDirectory(directory)
            guard flock(current, LOCK_EX | LOCK_NB) == 0 else {
                let error = Self.posixError
                close(current)
                throw error
            }
            runLock = current
        } catch {
            startupError = error
        }
    }

    private func sweep(_ root: URL) throws {
        for child in try fm.contentsOfDirectory(at: root, includingPropertiesForKeys: nil)
        where UUID(uuidString: child.lastPathComponent) != nil {
            // A live instance owns its directory lock. Never follow symlinks.
            guard let lock = try? Self.openDirectory(child) else { continue }
            defer { close(lock) }
            if flock(lock, LOCK_EX | LOCK_NB) == 0 { try fm.removeItem(at: child) }
        }
    }

    private static func openDirectory(_ url: URL) throws -> Int32 {
        let fd = open(url.path, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC)
        guard fd >= 0 else { throw posixError }
        return fd
    }

    private static var posixError: POSIXError { POSIXError(POSIXErrorCode(rawValue: errno) ?? .EIO) }

    func save(_ images: [PreviewAnnotationExporter.PNG], for item: PreviewItem) throws {
        if let startupError { throw startupError }
        guard runLock >= 0 else { throw CocoaError(.fileNoSuchFile) }
        guard !images.isEmpty else { return }
        let sequence = batch + 1
        let stem = item.url.deletingPathExtension().lastPathComponent.replacingOccurrences(of: ":", with: "-")
        var safeStem = ""
        for character in stem {
            guard safeStem.utf8.count + String(character).utf8.count <= 180 else { break }
            safeStem.append(character)
        }
        if safeStem.isEmpty { safeStem = "annotation" }
        let displayStem = (item.title as NSString).deletingPathExtension
        var created: [PreviewAnnotationExport] = []
        do {
            for png in images {
                let suffix = png.page.map { "-p\($0)" } ?? ""
                let url = directory.appendingPathComponent("\(safeStem)\(suffix)-ann\(sequence).png")
                try png.data.write(to: url, options: .atomic)
                let title = png.page.map { "\(item.title) · 第 \($0) 页" } ?? "\(displayStem) · 标注 \(sequence)"
                created.append(.init(url: url, title: title, source: item, page: png.page,
                                     width: png.width, height: png.height, bytes: png.data.count))
            }
        } catch {
            for export in created { try? fm.removeItem(at: export.url) }
            throw error
        }
        batch = sequence
        exports.insert(contentsOf: created, at: 0)
    }

    func remove(_ url: URL) throws {
        guard let index = exports.firstIndex(where: { $0.url == url }) else { return }
        try removeIfPresent(url)
        exports.remove(at: index)
    }

    func clear() throws {
        var failure: Error?
        for export in exports {
            do { try remove(export.url) }
            catch { failure = error }
        }
        if let failure { throw failure }
    }

    func cleanup() {
        guard runLock >= 0 else { return }
        do {
            try removeIfPresent(directory)
            exports = []
        } catch {
            NSLog("Ferret annotation cleanup: %@", error.localizedDescription)
        }
        close(runLock)
        runLock = -1
    }

    private func removeIfPresent(_ url: URL) throws {
        do { try fm.removeItem(at: url) }
        catch let error as CocoaError where error.code == .fileNoSuchFile { }
    }

    deinit { cleanup() }
}
