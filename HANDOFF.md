# Ferret 交接记录

最后更新 **2026-12-24 12:39:40 +08:00**

## 当前状态

- **2026-12-24 12:39:40 +08:00** 本次发布从 058f010 起，0e8ced0 收录账号切换、协作、预览与镜像更新，重新登录修复单独提交。git log -2 --oneline 查看两项。暂存区导出到 .cache/rp 复测，见 log/relogin-staged-{tests,build}.log。

- **2026-12-24 12:34:53 +08:00** app/src/CodexAlertCards.swift:129、CodexAlertPanel.swift:363 为过期或凭据无效的已登记账号提供「重新登录」，默认浏览器打开授权页，也可复制链接。scripts/codex_switch/login_flow.py:88 在库锁内复核原 ID、身份和凭据变化，当前账号同时更新使用中的凭据。已安装验签，备份 app/.cache/backup/Ferret.app-20261224-123318。旧进程已退出，重启脚本等待超时后用 open -g 启动新版，服务正常，4 账号中 1 备用待本人授权。随包包含 12 月 22 日已同步的 Herdr 启动器修复。bash app/scripts/test.sh 的 Swift 通过，Python 437 项跳过 1 项，其余通过。另跑 13 项登录测试全过，真实 Codex 获取链接后取消，完成授权用模拟账号，见 log/relogin-{tests,installed,python}.log。

- **2026-12-22 14:23:32 +08:00** scripts/remote_mcp/remote_ops.py:91 预览关闭时停止写后自动缓存，保留手动拉取。展示指令移至 ferret-preview 技能，已更新启动 Hook 和 4 个本机镜像的 8 份规则及远端技能。当前关闭，旧 MCP 会话需重开。安装验签备份 20261222-142323，71 项测试通过，见 log/preview-cache-tests.log。

- **2026-12-22 14:12:34 +08:00** app/src/AgentManagementView.swift:110 统一预览开关，scripts/remote_mcp/agents/preview_component.py:18 同一事务调整预览 MCP 和共享 ferret-preview 技能，冲突时保留原配置。技能库不再单装预览。已验签安装重启，备份 20261222-141039。实机开启 Codex、agy、MiniMax、ZCode，DSH 未安装，重开 Agent 会话生效。Swift 通过，Python 426 项中 425 通过、1 跳过，见 log/preview-toggle-tests.log、log/preview-switch-python.log。

- **2026-12-22 13:07:04 +08:00** app/src/AppMenu.swift:118 每 60 秒强制采集四卡，睡眠暂停，唤醒、手动或切号重计时。scripts/quota/reader.py 有效期 60 秒。安装验签，36 测试通过，实测两轮落盘相隔 59 秒，连读 10 次未改缓存，见 log/quota-minute-{live,tests}.log。

- **2026-12-22 12:40:35 +08:00** scripts/quota/reader.py:1 提供各模式通用的只读 HTTP Unix socket 与离线 CLI，调用见 README.md「本机只读额度 API」。仅读菜单栏快照，切号后可能仍是旧记录。已安装验签并重启，备份 20261222-124015。35 项测试通过，四卡及单项 HTTP/CLI 实测一致，缓存未改、均已过期，T3 额度源重载成功。见 log/quota-reader-{tests,live,t3}.log。

- **2026-12-22 01:54:34 +08:00** scripts/quota/t3_bridge.py:1 与 app/src/AppDelegate.swift 的 syncQuotaBridge 在 T3Code 模式随 Ferret 启停，仅向本机 T3 提供 MiniMax Coding Plan 周与周期限额，缓存 30 秒。T3 自动托管 Bearer 并掩码，清理时兼容该格式。已安装验签，备份 20261222-015408。54 项测试通过，实测 T3 解码、发布、Ferret 退出清理与重启恢复，见 log/t3-plan-{tests,live}.log。未核对界面显示。

- **2026-12-22 01:43:30 +08:00** 核查 T3 Code 额度耗尽后切号仍需重启的原因：实机日志（`~/.t3/userdata/logs/server.trace.ndjson.1`、`events.ab58*`）确认 01:31 与 01:33 两次失败时，运行中的 `codex app-server` 均启动于 01:32:57 新版安装之前（分别启动于 01:27:19、01:32:26），不含 `t3_idle.py`。01:33:29 重启后的首个新版进程（PID 73741/73796）在 01:35:42 触发 `usageLimitExceeded` 后，于 01:36:38 切号后 1 秒内（01:36:38.872）由 `t3_idle.py` 自动释放，T3 自动移除旧会话无需重启。全量回放本机 5 份 T3 provider 日志（4,550 条消息）无 `uncertain`。同时在 scripts/codex_switch/t3_idle.py:51 补齐 `turn/start` 返回 JSON-RPC error 或非 `inProgress` 状态时置 `finished=True` 的兜底，并补充 app/tests/test_t3_idle.py 两条回归测试。28 项测试通过（log/t3-limit-tests.log），已构建验签安装（备份 20261222-014315，log/t3-limit-build.log）；模拟 Plus 与 Workspace 额度耗尽切号重试均已验证（log/t3-limit.log、log/t3-workspace-limit.log），真实账号下一次额度耗尽后直接重试待实机确认。

- **2026-12-22 01:34:01 +08:00** scripts/codex_switch/t3_idle.py:1 跟踪 stdio 活动，身份变化且共享进程任务全部结束后关闭输入，交由 T3 恢复。已安装验签，备份 20261222-013257。35 项测试通过，见 log/t3-idle-tests.log。安装版隔离实测排队消息在完成后 0.35 秒发往 B，并发等待最后一轮，见 log/t3-installed-{queued,parallel}.log。真实 Codex + 模拟 WebSocket，未重启共享 daemon、未实切。T3 可记录退出警告，旧进程首次仍需自然回收。

- **2026-12-22 01:24:32 +08:00** log/t3-switch-live-report.log 记录隔离 T3 0.1.17 + 真实 Codex 0.179.0-alpha.5.1 + 模拟 HTTP SSE/WebSocket。请求中通过安装版 CLI 切 A→B，禁用共享 daemon 重启，原进程完成，约 1 秒后仍用 A。闲置 120 秒触发 releaseIfStillIdle，恢复同一原生会话后用 B。未测前台窗口、真实登录或 MCP 全流程。测试服务已退出。

- **2026-12-22 00:52:17 +08:00** 用户只要改图标，不改主题。已撤回 ferret-minimax 主题、颜色标记及生成逻辑，恢复原主题，发布列表为空。安装验签，6 项测试通过。当前 T3 ACP 仅接受官方 CDN 图标，MiniMax Code 保留注册表 M，无法直接设置 Herdr 波形 SVG。

- **2026-12-22 00:51:13 +08:00** scripts/remote_mcp/agents/t3code.py:14 为受管 MiniMax Code 指定 #d64567。T3 主题 ferret-minimax 用该标记匹配图标，遮罩取自 Herdr 的 my-icons/minimax.svg。已回读当前主题及 CSS、运行快照 ready 5 模型，未目视确认。切换其他主题或不带标记处仍显示注册表图标。安装验签，备份 20261222-005105，6 项测试见 log/herdr-icon-tests.log。

- **2026-12-22 00:48:40 +08:00** scripts/remote_mcp/agents/t3code.py:14 将原有 MiniMax Code 实例关联 ACP 注册表 minimax-code，保留本地 commandPath。已安装验签，备份 20261222-004831。T3 运行快照 ready、5 模型、iconUrl 指向可下载的 minimax-code.svg，未目视客户端。17 项通过，见 log/mcode-icon-{tests,status}.log。

- **2026-12-22 00:45:08 +08:00** scripts/remote_mcp/agents/t3code.py:1 随滑块注册 MiniMax Code 本地 ACP，scripts/codex_switch/t3code.py 补齐 nvm 的 Node 路径。已验签安装，备份 20261222-004436。实机只新增 ferret-minimax-code，T3 热加载 ready，5 个模型，mcode 0.9.0 ACP 1 握手成功。未发模型请求，auth 为 unknown。16 项测试见 log/mcode-t3-tests.log。

- **2026-12-22 00:42:32 +08:00** scripts/codex_mcp/herdr.py:27 非 Herdr 滑块提交后调用 server.stop；账号页跳过终端查询与通知。已安装验签重启，备份 20261222-004049。实机 T3Code 已停 Core，列表为空，Codex 进程有 Ferret 标记，agy 已配置脚本入口。Swift 通过，Python 406 项跳过 1，见 log/mode-verify.log、log/mode-core.log。

- **2026-12-22 00:35:22 +08:00** 已安装验签并重启 Ferret，保留 Herdr 选择，原包 app/.cache/backup/Ferret.app-20261222-003500。实机默认 T3 Codex 配置为共享目录，未实切或中断真实任务。bash app/scripts/test.sh 通过，Swift 通过，Python 404 项跳过 1 项，见 log/t3-tests.log。隔离安装包五次切档及启动路径恢复通过，见 log/t3-installed.log。后续从「Agent 协作」选 T3Code，在「账号与重启」切换后核对真实下一轮。独立 Shadow home、远程实例不跟随。

- **2026-12-22 00:34:03 +08:00** scripts/remote_mcp/agents/t3code.py:1 随协作滑块绑定或撤销 T3 的本地启动路径。scripts/codex_switch/t3code.py 检查默认 Codex 登录目录，委托 T3 监听 auth.json。隔离 T3 v0.1.17 服务与模拟 app-server 已验证 A→B、切回原生直启，见 log/t3-account-read.log。

- **2026-12-22 00:20:19 +08:00** app/src/CollaborationMode.swift:3 增加原生、桌面端、Herdr、T3Code 四档滑块，松手应用，原生及 T3Code 停用专用协作配置。已安装验签重启，仍用 Herdr，备份 20261222-002003。隔离包四档往返及 Swift 拖动通过，Python 401 项跳过 1，其余通过，见 log/four-mode.log、log/four-swift.log。

- **2026-12-21 23:26:47 至 23:34:00 +08:00** 协作模式切换及移除 agy 派发 Codex。scripts/remote_mcp/agents/collaboration.py:83 仅为 Codex 登记桌面 MCP 和技能，显示受管对话。Herdr 启动器拒绝 agy 派发或复用 Codex。旧偏好已清，隔离 Codex 验证 10 工具，见 log/remove-agy-helper.log。备份 232623、233346。

- **2026-12-21 20:11:47 至 20:56:30 +08:00** 工作区连线、拖窗修复、断开撤销并在空闲时通知双方，见 scripts/codex_mcp/peer_links.py。已发消息不可撤回。工作区菜单精简，idle/done 统一空闲。Herdr 0.1.23 拒绝 if=done，复核后非强制投递，非原子。已安装，备份 201051、202110、202955、205610。见 log/idle-unified.log，断开队列已清空。

- 2026-12-19 至 12-20 [账号管理、Herdr 与审查修复记录](HANDOFF-20261219-20.md)

- [12 月 18 日 Herdr 记录](HANDOFF-20261218-herdr.md)

- [12 月 17 日界面与安装记录](HANDOFF-20261217-ui.md)

- 2026-12-17 20:38:08 至 21:00:15 +08:00 [Helpers 启用与改名记录](HANDOFF-20261217-helpers.md)。

- 2026-12-17 19:59 至 20:18 +08:00 [账号切换与 Herdr 记录](HANDOFF-20261217-switch.md)。

- 2026-12-14 21:31:00 至 12-15 10:16:40 +08:00，历史 Herdr helper 权限与空闲恢复见[记录](HANDOFF-20261214-15-switch.md)。受管终端延迟切换入口 app/src/CodexDeferredSwitcher.swift。

- 2026-12-05 至 12-14 的菜单栏、账号库、启动器、通知、代理、Qwen、预览和远端规则详见[历史记录](HANDOFF-20261205-14.md)。


- 服务器只作为工作区的绑定键：`probeHost` 是 OpenSSH 别名或 `user@host`；HostName、端口、用户名、密钥、跳板全部交给 OpenSSH。
- 添加/编辑共用一个表单，后台用 `ssh -G` 预览有效主机；已有镜像绑定的服务器只允许改显示名。
- 删除服务器只改 Ferret 配置，不碰 `~/.ssh/config`、镜像、工作区或后台任务。
- 主窗口左侧是服务器列表 + 添加按钮 + 底部网络代理；右侧是服务器头、SSH 状态胶囊和直接挂载的 `WorkspaceSettingsView`。
- 代理状态支持 auto / tun / system / manual；主窗口可见且非休眠时每 30 秒刷新，隐藏、最小化或休眠时暂停。
- 菜单栏左键打开 350 pt `NSPopover` 额度面板，显示 DeepSeek、Codex、Antigravity 和 MiniMax；右键为刷新代理 / 打开主窗口 / 随窗口隐藏 Dock 图标（默认开启）/ 退出。关闭、最小化或隐藏主窗口时自动切换 `.accessory` 隐藏程序坞图标，打开主窗口恢复 `.regular`。打开时先显缓存再后台 `read --stream`，刷新按钮强制重查；面板可见时每分钟更新倒计时。


## 关键文件

| 文件 | 责任 |
| --- | --- |
| [Configuration.swift](app/src/Configuration.swift) | `SavedServer` 显式兼容解码、空 `servers: []`、损坏配置检测、首次写入备份、原子 `writeConfig`、代理字段 |
| [SystemSupport.swift](app/src/SystemSupport.swift) | 配置路径、`SSHCheck.arguments`、`ssh -G` 预览解析 |
| [ServerActions.swift](app/src/ServerActions.swift) | 添加/编辑表单、重复校验、按索引/身份保存与删除服务器 |
| [ServerConfigPlan.swift](app/src/ServerConfigPlan.swift) | 纯函数服务器保存/删除计划、身份核对、创建中锁定与交错校验 |
| [ServerSelection.swift](app/src/ServerSelection.swift) | 侧栏服务器列表、头部、选择、单行反馈 |
| [AppHealth.swift](app/src/AppHealth.swift) | SSH 探测、请求 token、状态胶囊、代理状态 UI |
| [AppDelegate.swift](app/src/AppDelegate.swift) | 状态、配置持久化、生命周期 |
| [WindowUI.swift](app/src/WindowUI.swift) | 浮动侧栏、代理区和主窗口布局 |
| [GlassSurface.swift](app/src/GlassSurface.swift) | AppKit 玻璃、系统悬停状态和旧版材质回退 |
| [TintButton.swift](app/src/TintButton.swift) | 图文按钮、自适应悬停和禁用状态 |
| [ProxyScheduler.swift](app/src/ProxyScheduler.swift) | 30 秒代理调度、请求版本合并、手动刷新 |
| [AppMenu.swift](app/src/AppMenu.swift) | 标准菜单、状态栏接线、休眠/唤醒 |
| [StatusBarController.swift](app/src/StatusBarController.swift) | 单色图标、左右键分发、NSPopover 生命周期、右键菜单 |
| [StatusBarPopover.swift](app/src/StatusBarPopover.swift) | 350 pt 面板、两行连接条、可滚动额度卡片、倒计时 |
| [QuotaClient.swift](app/src/QuotaClient.swift) / [QuotaSnapshot.swift](app/src/QuotaSnapshot.swift) / [QuotaPayload.swift](app/src/QuotaPayload.swift) | JSON v2 统一模型与 v1 兼容（[QuotaLegacy.swift](app/src/QuotaLegacy.swift)）、缓存、NDJSON、并发合并/force 排队 |
| [QuotaSanitizer.swift](app/src/QuotaSanitizer.swift) | 磁盘缓存错误码/套餐/窗口/分组/金额白名单、32 卡上限与重建 |
| [QuotaProcess.swift](app/src/QuotaProcess.swift) | `Process` 封装、stdout/stderr 独立读取、EOF 后结算、退出终止 |
| [QuotaCardView.swift](app/src/QuotaCardView.swift) / [QuotaCardComponents.swift](app/src/QuotaCardComponents.swift) / [QuotaWindowGroupsView.swift](app/src/QuotaWindowGroupsView.swift) | 通用动态卡片与独立正文渲染组件（余额、订阅、提示、5h/日/周/月/自定义周期窗口组） |
| [QuotaPace.swift](app/src/QuotaPace.swift) / [QuotaProgressBar.swift](app/src/QuotaProgressBar.swift) | 匀速理论剩余比例计算、6 pt 主轨叠加 3.5×10 pt 液态玻璃参考竖条与悬停/VoiceOver 对比 |
| [QuotaScrollView.swift](app/src/QuotaScrollView.swift) | Popover 12 pt 对称底边距、14 pt 同心圆角滚动裁切与 22 pt 渐隐遮罩 |
| [WorkspaceSettingsView.swift](app/src/WorkspaceSettingsView.swift) | 双列概览、Agent 管理入口和镜像列表 |
| [WorkspaceAgentActions.swift](app/src/WorkspaceAgentActions.swift) | 动态集成状态、范围切换、同步和旧注册解绑 |
| [WorkspaceActions.swift](app/src/WorkspaceActions.swift) | 镜像创建/删除/缓存/目录，配置保存走 `persistConfig` |
| [ProxyHealth.swift](app/src/ProxyHealth.swift) / [ProxyProbe.swift](app/src/ProxyProbe.swift) | ds-flash-2 编写的代理识别、路由解析与探测实现 |
| [app/scripts/build.sh](app/scripts/build.sh) | 干净暂存包、打包图标/remote_mcp/preview_mcp/remote_plugin/quota 与静默内置文档；暂存签名后替换 |
| [agent_launcher.py](scripts/codex_switch/agent_launcher.py) | `codex`/`agy`/`mcode` 统一 Herdr 启动器；Codex 切号恢复，`agy`/`mcode` 进程登记与沙箱识别 |
| [BalancePreferences.swift](app/src/BalancePreferences.swift) | 「设置 → 余额弹窗」本地模型管理开关（`ferret.localModelManagement`），联动 `QuotaPopoverContent` |
| [docs/FERRET_GUIDE.md](docs/FERRET_GUIDE.md) | 静默内置参考手册（服务器配置与免密约定、预览 MCP、标注工具与清理策略） |
| [app/scripts/install.sh](app/scripts/install.sh) | 备份完整旧包，目标旁暂存签名/校验后原子替换，失败回滚 |
| [app/scripts/test.sh](app/scripts/test.sh) | 编译配置/SSH/代理/额度/服务器计划 Swift 测试 + `python3 -B unittest` |
| [README.md](README.md) | 当前范围、构建、配置兼容和旧部署提示 |

## 配置兼容

配置文件仍是 `~/Library/Application Support/Ferret/config.json`。

- `servers: []` 是合法现代格式，不再掉进旧格式分支。
- 旧单服务器格式只在没有 `servers` 且存在 `sshHost` / `desktopHost` 时尝试迁移。
- 保留 `compression`、`syncPaths`、旧端口和 `portForwardingEnabled` 的编解码兼容；运行时不读取旧功能含义。
- `agentScope` 默认 `project`，`agentIntegrations` 保存每个 Agent 的范围和开关。`magpieScope` 仅解码。
- 代理配置使用 `proxyMode` 与 `proxyURL`。
- 现代配置损坏时返回错误、界面弹窗并暂停保存；不会覆盖原文件。
- 第一次成功修改前把原文件复制为 `config.json.bak`。
- 打开应用不回写配置。

## 历史

2026-11-03 至 2026-12-04 历史记录已归档（见 git 历史）。备注：`~/Documents` 受 TCC 保护，子进程访问遇 `EPERM` 时改用 `hc` 或授权命令。
