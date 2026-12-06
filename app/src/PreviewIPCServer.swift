import Darwin
import Foundation

final class PreviewIPCServer {
    static let requestLimit = 512 * 1024
    static let addressLength = MemoryLayout<sockaddr_un>.size
    private let path: String
    private let handler: (Data) -> Data
    private let queue = DispatchQueue(label: "ferret.preview.listener")
    private let queueKey = DispatchSpecificKey<Bool>()
    private let workers = DispatchQueue(label: "ferret.preview.connections", qos: .userInitiated,
                                        attributes: .concurrent)
    private let capacity = DispatchSemaphore(value: 8)
    private var listener: DispatchSourceRead?
    private var directory: Int32 = -1
    private var identity = stat()

    private static var standardPath: String {
        NSHomeDirectory() + "/Library/Application Support/Ferret/run/preview.sock"
    }

    static func defaultPath() -> String {
        let override = ProcessInfo.processInfo.environment["FERRET_PREVIEW_SOCKET"]
        return override.flatMap { $0.isEmpty ? nil : $0 } ?? standardPath
    }

    init(path: String = defaultPath(), handler: @escaping (Data) -> Data) {
        self.path = path
        self.handler = handler
        queue.setSpecific(key: queueKey, value: true)
    }

    func start() throws {
        guard listener == nil else { return }
        let address = try Self.address(for: path)
        let parent = (path as NSString).deletingLastPathComponent
        try FileManager.default.createDirectory(atPath: parent, withIntermediateDirectories: true,
                                                attributes: [.posixPermissions: 0o700])
        let lock = open(parent, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC)
        guard lock >= 0 else { throw Self.posixError() }

        var listening: Int32 = -1
        var bound = false
        do {
            var folder = stat()
            guard fstat(lock, &folder) == 0 else { throw Self.posixError() }
            guard folder.st_uid == getuid(), folder.st_mode & 0o022 == 0 else {
                throw POSIXError(.EACCES)
            }
            guard flock(lock, LOCK_EX | LOCK_NB) == 0 else { throw Self.posixError() }
            if path == Self.standardPath, folder.st_mode & 0o777 != 0o700 {
                guard fchmod(lock, 0o700) == 0 else { throw Self.posixError() }
            }
            try removeStaleSocket(address)
            listening = socket(AF_UNIX, SOCK_STREAM, 0)
            guard listening >= 0 else { throw Self.posixError() }
            try Self.configure(listening)
            let status = withUnsafePointer(to: address) {
                $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                    bind(listening, $0, socklen_t(Self.addressLength))
                }
            }
            guard status == 0 else { throw Self.posixError() }
            bound = true
            guard chmod(path, 0o600) == 0, lstat(path, &identity) == 0,
                  listen(listening, 16) == 0 else { throw Self.posixError() }

            let descriptor = listening
            let source = DispatchSource.makeReadSource(fileDescriptor: descriptor, queue: queue)
            source.setEventHandler { [weak self] in self?.acceptConnections(descriptor) }
            source.setCancelHandler { close(descriptor) }
            listener = source
            directory = lock
            source.resume()
        } catch {
            if listening >= 0 { close(listening) }
            if bound { unlink(path) }
            close(lock)
            throw error
        }
    }

    func stop() {
        guard let listener else { return }
        let teardown = {
            listener.cancel()
            var current = stat()
            if lstat(self.path, &current) == 0, current.st_ino == self.identity.st_ino,
               current.st_dev == self.identity.st_dev {
                unlink(self.path)
            }
            close(self.directory)
        }
        if DispatchQueue.getSpecific(key: queueKey) == true { teardown() }
        else { queue.sync(execute: teardown) }
        self.listener = nil
        directory = -1
    }

    deinit { stop() }

    private func removeStaleSocket(_ address: sockaddr_un) throws {
        var current = stat()
        if lstat(path, &current) != 0 {
            guard errno == ENOENT else { throw Self.posixError() }
            return
        }
        guard current.st_mode & S_IFMT == S_IFSOCK, current.st_uid == getuid() else {
            throw POSIXError(.EEXIST)
        }
        let probe = socket(AF_UNIX, SOCK_STREAM, 0)
        guard probe >= 0 else { throw Self.posixError() }
        defer { close(probe) }
        try Self.configure(probe)
        let status = withUnsafePointer(to: address) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                connect(probe, $0, socklen_t(Self.addressLength))
            }
        }
        guard status != 0, errno == ECONNREFUSED else { throw POSIXError(.EADDRINUSE) }
        guard unlink(path) == 0 else { throw Self.posixError() }
    }

    private func acceptConnections(_ listener: Int32) {
        // Yield to cancellation between batches if the listener stays busy.
        for _ in 0..<16 {
            let peer = accept(listener, nil, nil)
            guard peer >= 0 else { return }
            guard Self.isSameUser(peer), (try? Self.configure(peer)) != nil,
                  capacity.wait(timeout: .now()) == .success else {
                close(peer)
                continue
            }
            let handler = self.handler
            let capacity = self.capacity
            workers.async {
                defer { close(peer); capacity.signal() }
                let result: Data
                do {
                    let data = try Self.readRequest(peer)
                    result = DispatchQueue.main.sync { handler(data) }
                } catch {
                    result = PreviewReply.failure("INVALID_REQUEST", error.localizedDescription).encoded
                }
                Self.writeResponse(result, to: peer)
            }
        }
    }

    static func isSameUser(_ descriptor: Int32, uid: uid_t = getuid()) -> Bool {
        var peer: uid_t = 0
        var group: gid_t = 0
        return getpeereid(descriptor, &peer, &group) == 0 && peer == uid
    }

    private static func configure(_ descriptor: Int32) throws {
        var suppressSignal: Int32 = 1
        guard fcntl(descriptor, F_SETFL, O_NONBLOCK) == 0,
              fcntl(descriptor, F_SETFD, FD_CLOEXEC) == 0,
              setsockopt(descriptor, SOL_SOCKET, SO_NOSIGPIPE, &suppressSignal,
                         socklen_t(MemoryLayout<Int32>.size)) == 0 else { throw posixError() }
    }

    private static func readRequest(_ descriptor: Int32) throws -> Data {
        let deadline = DispatchTime.now() + 5
        var buffer = [UInt8](repeating: 0, count: 8192)
        var data = Data()
        while wait(descriptor, for: Int16(POLLIN), deadline: deadline) {
            let count = read(descriptor, &buffer, buffer.count)
            if count == 0 { break }
            if count < 0 {
                if errno == EINTR || errno == EAGAIN { continue }
                throw posixError()
            }
            if let newline = buffer[..<count].firstIndex(of: 10) {
                guard data.count + newline <= requestLimit else { throw POSIXError(.EMSGSIZE) }
                data.append(contentsOf: buffer[..<newline])
                return data
            }
            guard data.count + count <= requestLimit else { throw POSIXError(.EMSGSIZE) }
            data.append(contentsOf: buffer[..<count])
        }
        throw POSIXError(.ETIMEDOUT)
    }

    private static func writeResponse(_ data: Data, to descriptor: Int32) {
        var reply = data
        reply.append(10)
        let deadline = DispatchTime.now() + 5
        reply.withUnsafeBytes { bytes in
            guard let start = bytes.baseAddress else { return }
            var offset = 0
            while offset < bytes.count, wait(descriptor, for: Int16(POLLOUT), deadline: deadline) {
                let count = write(descriptor, start.advanced(by: offset), bytes.count - offset)
                if count > 0 { offset += count }
                else if count == 0 || (errno != EINTR && errno != EAGAIN) { return }
            }
        }
    }

    private static func wait(_ descriptor: Int32, for events: Int16, deadline: DispatchTime) -> Bool {
        var fd = pollfd(fd: descriptor, events: events, revents: 0)
        while true {
            let now = DispatchTime.now().uptimeNanoseconds
            guard now < deadline.uptimeNanoseconds else { return false }
            let remaining = deadline.uptimeNanoseconds - now
            let status = poll(&fd, 1, Int32(remaining / 1_000_000 + 1))
            if status >= 0 { return status > 0 && fd.revents & events != 0 }
            if errno != EINTR { return false }
        }
    }

    static func address(for path: String) throws -> sockaddr_un {
        var address = sockaddr_un()
        let bytes = Array(path.utf8)
        guard path.hasPrefix("/"), !bytes.contains(0), bytes.count < MemoryLayout.size(ofValue: address.sun_path)
        else { throw POSIXError(.ENAMETOOLONG) }
        address.sun_family = sa_family_t(AF_UNIX)
        address.sun_len = UInt8(addressLength)
        withUnsafeMutableBytes(of: &address.sun_path) { $0.copyBytes(from: bytes) }
        return address
    }

    private static func posixError() -> POSIXError {
        POSIXError(POSIXErrorCode(rawValue: errno) ?? .EIO)
    }
}
