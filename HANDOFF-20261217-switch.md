# 2026-12-17 账号切换与 Herdr 记录

- **2026-12-17 20:18:29 +08:00** 已停止 Herdr Core。Ferret 终端查询和通知只连已有本地套接字，不调用 hc。实测重启 Ferret 并查询后仍无 Core 进程。20:08 启动来源未确认。 入口 `scripts/codex_switch/sessions.py` 的 _rpc 与 `notify.py`。验证用 `/usr/bin/python3 -B -m unittest discover -s app/tests -p test_herdr_passive.py`，2 项通过。Codex 测试 39 通过、1 跳过。真实 Core 未重启，在线路径用模拟套接字验证。已验签安装，备份 `app/.cache/backup/Ferret.app-20261217-201813`。

- **2026-12-17 20:14:03 +08:00** Ferret 已安装账号加载优化。双账号联网单次 4.21→2.08 秒，命中缓存的三项本地检查中位数 0.16 秒，不含实际切号或重启。 入口 `app/src/CodexQuotaReuse.swift` 和 `scripts/codex_switch/quota_probe.py`。缓存不足 300 秒、账号与凭据修改时间匹配且未跨重置时间才复用。低额推荐和手动刷新强制联网。默认 Core 已停且无受管记录时跳过 hc ls。Swift 回归通过，Python 41 通过、1 跳过。已验签并重启 Ferret，备份 `app/.cache/backup/Ferret.app-20261217-201347`。未做真实切号。

- **2026-12-17 20:07:04 +08:00** Ferret 共用切号按钮只重启原先打开的 Codex 桌面端，取消指定会话、读任务和自动排队续接，受管 CLI 恢复保留。 入口 `app/src/CodexDesktopRestart.swift`。已移除 desktop.py 和 CLI desktop 子命令。旧版续接队列已空，原对话在 Codex 中为 idle。Swift 回归通过，Codex Python 测试 38 通过、1 跳过。已严格验签并安装，备份 `app/.cache/backup/Ferret.app-20261217-200648`，仅重启 Ferret，未做真实切号。

- **2026-12-17 20:01:09 +08:00** 已备份到 `app/.cache/backup/Ferret.app-20261217-200004`，安装并重启 Ferret，严格验签通过。Codex PID 14394 未变。运行 `/usr/bin/python3 -B /Applications/Ferret.app/Contents/Resources/codex_switch/cli.py desktop snapshot` 验证识别 1 个桌面用户任务。Swift 回归通过，实机跨账号续跑待下次切号观察。

- **2026-12-17 19:59:49 +08:00** 菜单栏低额提醒、账号面板与快捷入口统一走 CodexSwitchCoordinator。桌面正常退出后才切号，优先等原生恢复，再按原回合复核。起点见 [桌面重启](app/src/CodexDesktopRestart.swift)、旧版状态检查（已移除）、[使用说明](docs/FERRET_GUIDE.md#菜单栏切换账号)。仅用模拟账号测试，未对正在运行的 Codex 实际切号。
