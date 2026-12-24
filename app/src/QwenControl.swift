import Foundation

enum QwenOperation: String {
    case status = "status"
    case start = "v1/model/start"
    case stop = "v1/model/stop"
}

struct QwenReply: Decodable {
    let ok: Bool
    let model_running: Bool?
    let model_loaded: Bool?
    let vram_used_mb: Double?
    let last_tok_s: Double?

    var stateText: String {
        guard let running = model_running else { return "状态未知" }
        guard running else { return "已停止" }
        switch model_loaded {
        case true: return "运行中 · 已加载"
        case false: return "运行中 · 待命"
        default: return "运行中"
        }
    }

    var metrics: String {
        var parts = [String]()
        if let memory = vram_used_mb {
            parts.append(String(format: "显存 %.1f GB", memory / 1024))
        }
        if let speed = last_tok_s, speed > 0 {
            parts.append(String(format: "上次 %.1f tok/s", speed))
        }
        return parts.isEmpty ? "Qwen4-35B-A3B" : parts.joined(separator: "   ·   ")
    }
}

enum QwenFailure: String, Error {
    case config = "请检查 qwen-control.json"
    case auth = "控制令牌无效"
    case response = "控制接口返回异常"
    case offline = "无法连接控制服务"
    case timeout = "启停超时，请重新查询"
}

// 禁止跨地址重定向，避免转发自定义鉴权头。
private final class QwenSessionDelegate: NSObject, URLSessionTaskDelegate {
    func urlSession(_ session: URLSession, task: URLSessionTask,
                    willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest,
                    completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(nil)
    }
}

struct QwenControl: Decodable {
    let url: URL
    let token: String

    private static let session: URLSession = {
        let config = URLSessionConfiguration.ephemeral
        config.urlCache = nil
        config.connectionProxyDictionary = [:]
        config.timeoutIntervalForResource = 8
        return URLSession(configuration: config, delegate: QwenSessionDelegate(), delegateQueue: nil)
    }()

    func request(_ operation: QwenOperation) -> URLRequest {
        var request = URLRequest(url: url.appendingPathComponent(operation.rawValue))
        request.httpMethod = operation == .status ? "GET" : "POST"
        request.setValue(token, forHTTPHeaderField: "X-Auth-Token")
        request.setValue("close", forHTTPHeaderField: "Connection")
        return request
    }

    static func decode(_ data: Data, code: Int, operation: QwenOperation) throws -> QwenReply {
        if code == 401 || code == 403 { throw QwenFailure.auth }
        guard code == 200, let reply = try? JSONDecoder().decode(QwenReply.self, from: data),
              reply.ok, operation != .status || reply.model_running != nil else {
            throw QwenFailure.response
        }
        return reply
    }

    static func send(_ operation: QwenOperation) async throws -> QwenReply {
        let path = URL(fileURLWithPath: SUPPORT).appendingPathComponent("qwen-control.json")
        guard let data = try? Data(contentsOf: path),
              let control = try? JSONDecoder().decode(Self.self, from: data),
              ["http", "https"].contains(control.url.scheme), control.url.host != nil,
              !control.token.isEmpty else { throw QwenFailure.config }
        let (body, response) = try await session.data(for: control.request(operation))
        return try decode(body, code: (response as? HTTPURLResponse)?.statusCode ?? 0, operation: operation)
    }
}
