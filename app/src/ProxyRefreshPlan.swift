import Foundation

enum ProxyRefreshPlan {
    static func checkingResult(mode: ProxyMode) -> ProxyHealthResult {
        let label: String
        switch mode {
        case .auto: label = "自动"
        case .tun: label = "TUN"
        case .system: label = "系统代理"
        case .manual: label = "手动代理"
        }
        return ProxyHealthResult(kind: .checking, modeLabel: label, summaryText: "检查中…",
                                 detailText: "正在检查本机网络代理…", latencyMs: nil, checkedAt: Date())
    }

    static func afterSettingsChange(inFlight: Bool, mode: ProxyMode) -> ProxyHealthResult? {
        inFlight ? checkingResult(mode: mode) : nil
    }
}
