import Foundation

func runProxyHealthRouteReviewTests() {
    let disabled = parseIPv4Routes("""
    default 192.168.0.1 UGScg en0
    104.16.132.229/32 198.18.0.1 GSc utun1024
    """)
    if case .matched(let route) = matchIPv4Route(ip: "104.16.132.229", routes: disabled) {
        expect(route.netif == "en0", "停用路由不参与最长前缀匹配")
        expect(route.cidr == "0.0.0.0/0", "停用 /32 不覆盖默认路由")
    } else {
        fatalError("FAIL: 停用路由样本应命中默认路由")
    }

    let quarterGateway = parseIPv4Routes("64/2 198.18.0.1 UGSc utun9\n")
    expect(detectTUNInterfaces(quarterGateway) == ["utun9"], "单独的 64/2 假网关识别")

    let overlap = parseIPv4Routes("""
    default 192.168.0.1 UGScg en0
    0/1 198.18.0.1 UGSc utun7
    64/2 198.18.0.1 UGSc utun7
    128/1 198.18.0.1 UGSc utun7
    """)
    expect(detectTUNInterfaces(overlap) == ["utun7"], "分段覆盖与假网关重叠只报一次")

    let globalAndScoped = parseSystemProxy("""
    <dictionary> {
      HTTPEnable : 0
      HTTPSEnable : 1
      HTTPSProxy : 127.0.0.1
      HTTPSPort : 7897
      __SCOPED__ : {
        en0 : {
          HTTPEnable : 1
          HTTPProxy : 10.0.0.8
          HTTPPort : 8080
          HTTPSEnable : 1
          HTTPSProxy : 10.0.0.9
          HTTPSPort : 8080
        }
      }
    }
    """)
    expect(globalAndScoped.kind == .https, "全局 HTTPS 优先")
    expect(globalAndScoped.proxyURL == "http://127.0.0.1:7897", "忽略 __SCOPED__ 覆盖")

    let scopedOnly = parseSystemProxy("""
    <dictionary> {
      HTTPEnable : 0
      HTTPSEnable : 0
      SOCKSEnable : 0
      __SCOPED__ : {
        en0 : {
          HTTPEnable : 1
          HTTPProxy : 10.0.0.8
          HTTPPort : 8080
          HTTPSEnable : 1
          HTTPSProxy : 10.0.0.9
          HTTPSPort : 8080
        }
      }
    }
    """)
    expect(!scopedOnly.isEnabled && scopedOnly.kind == nil, "仅 __SCOPED__ 不当作全局代理")
}
