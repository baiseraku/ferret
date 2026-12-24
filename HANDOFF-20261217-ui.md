# 12 月 17 日界面与安装记录

- **2026-12-17 21:58:04 +08:00** app/src/WindowUI.swift:106 去掉账号外框，设置和切号同宽高。已写 DESIGN.md。240 项玻璃检查通过，见 log/trim-tests.log 及 .cache/trim/after/。已验签重启，备份 app/.cache/backup/Ferret.app-20261217-215751。

- **2026-12-17 21:56:19 +08:00** 精简主窗口、集成范围说明和登录弹窗。app/src/CodexAlertCards.swift 隐藏空终端卡，CodexAlertPanel.swift 删除无反馈的常驻页脚，QuotaCardView.swift 将实时采样时间并入标题。规则见 DESIGN.md。模拟截图见 .cache/trim/{before,after}，复验 bash app/scripts/test.sh --preview-liquid-glass .cache/trim/check，Swift 测试通过见 log/trim-tests.log。已验签安装重启，备份 app/.cache/backup/Ferret.app-20261217-215603。

- **2026-12-17 21:50:34 +08:00** app/src/WindowUI.swift:223 侧栏顺序为服务器、网络代理及添加服务器、Codex 账号切换、设置。设置距底部 8 pt。bash app/scripts/test.sh --swift-only 通过，含 1000×700 和 780×460 布局验证，见 log/sidebar-tests.log。已验签安装并重启 Ferret，备份 app/.cache/backup/Ferret.app-20261217-215022。

- **2026-12-17 21:48:08 +08:00** 账号管理低于 10% 时显示低额度窗口中最早的有效下次重置时间，不估算，缺失或已过期时隐藏。入口 app/src/CodexAlertCards.swift:86。bash app/scripts/test.sh --swift-only 通过，含账号卡片布局、双窗口与阈值测试，日志 log/reset-tests.log。已验签安装并仅重启 Ferret，备份 app/.cache/backup/Ferret.app-20261217-214754。

- **2026-12-17 21:42:00 +08:00** 已验签安装并更新 agy Skill，备份 app/.cache/backup/Ferret.app-20261217-214147。scripts/codex_mcp/archive.py 只读 Codex 归档状态，已接入项目每 3 秒核对，访问时也检查，解绑后记录移至 detached，停止唤醒和通信，取消归档不自动恢复。DSH 已核实 01a2840e 和 01a28419 两条记录保留，活动组为 0。desktop.py 的 ensure_running 在主动创建和派发时按需后台启动 ChatGPT，不带会话 URL。已验证本机运行态，未退出用户应用，冷启动以模拟命令验证。/usr/bin/python3 -B -m unittest discover -s app/tests -p test_helper_archive.py 4 项，test_codex_mcp.py 8 项含隔离 Codex 归档，test_preview_mcp.py 11 项均通过。现有两个旧 MCP 进程未强制结束，需重载 agy MCP。

- **2026-12-17 21:16:02 +08:00** 已验签安装并更新 agy Skill，备份 app/.cache/backup/Ferret.app-20261217-211547。scripts/codex_mcp/teams.py 按对话元数据或连接分组，共用连接时 Skill 用 team=new 后续沿用组号，codex_list(scope=teams) 可找回。组内互发和主收件箱筛选，旧 2 条在 legacy，非权限隔离。warm.py 每 MCP 缓存 4 空闲进程 90 秒，配置或身份文件变化重建。默认 lean，按需 full，codex_create 可附单个 prompt。取代首次自动打开策略，桌面交接用 codex_release(show_desktop=true)。安装包握手列出 9 工具，旧 MCP 进程未终止，需重载。复验 /usr/bin/python3 -B -m unittest discover -s app/tests -p test_codex_mcp.py 8 通过，test_preview_mcp.py 11 通过。隔离 .cache/agy-test/perf.py shape 模拟 8 个延迟 1 秒的 MCP，首次发任务 full 1.021 秒与 lean 0.020 秒，复用均约 0.020 秒。未测付费线上延迟。
