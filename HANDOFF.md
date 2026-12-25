# Ferret 交接记录

最后更新 **2026-12-25 21:10:41 +08:00**

## 当前状态

- **2026-12-25 21:10:41 +08:00** 本次本地 main 提交包含 Herdr 三种主会话互派 helper 的改动、内置技能、升级兼容和测试。复测 60 项通过，未推送。运行 `git log -1 --oneline` 核对。

- **2026-12-25 21:09:22 +08:00** Herdr 已允许 codex、agy、mcode 主会话派发及复用全部三种模板，默认 codex，仍禁止嵌套委派。见 docs/skills/herdr-helper/scripts/launch.py:103 和 scripts/remote_mcp/agents/collaboration.py 的旧版摘要。源码、本机共享技能、agy 链接、构建和安装包一致。
  - 复测运行 `/usr/bin/python3 -B -m unittest app.tests.test_herdr_launch app.tests.test_collaboration_mode app.tests.test_helper_checks app.tests.test_herdr_collaboration`。60 项通过，含九种组合的模拟派发与复用。实际 agy 主终端 t2s 调用 plan 验证三种模板和默认 Codex gpt-6.3-astra medium 均通过，未投递任务。
  - 已同步技能、指南与升级逻辑，重签并通过 app/scripts/install.sh 安装，未重启。旧包备份 app/.cache/backup/Ferret.app-20261225-210848。严格验签、隔离升级、停用、恢复和自定义文件保护测试通过。旧会话若仍引用禁令，重读 SKILL.md。

- **2026-12-25 16:37:41 +08:00** 本次 main 提交整理了 [herdr-helper](docs/skills/herdr-helper/SKILL.md) 首章，统一说明唯一启动入口、委派条件、参数、回执、复用及 MCP 验收。未改启动脚本、模板或各 harness 全局指令。复测运行 `env -u FERRET_AGENT /usr/bin/python3 -B -m unittest app.tests.test_herdr_launch app.tests.test_collaboration_mode`。
  - 30 项通过，示例 JSON、shell 语法及 YAML 校验通过。更新前构建包与安装包一致，仅同步技能资源并重签，已核对去签名的可执行文件一致。已用 app/scripts/install.sh 安装，未重启，旧包备份在 app/.cache/backup/Ferret.app-20261225-163601。
  - 仓库、本机 ~/.agents/skills、agy 链接、构建包和 /Applications/Ferret.app 内置 SKILL.md 的 SHA-256 均为 f35e6fa4bf1569f4bf92a2edffe21be77eeda5701b0760e9018d0ae6b24e13f6。严格验签及临时目录内使用安装版进行的旧技能升级、停用和恢复测试通过。

- **2026-12-25 01:38:40 +08:00** 分支 `refactor/decouple-ferret` 完成解耦及审查的 5 项修复（未提交、未安装到 `/Applications/Ferret.app`）：
  - 新增公开镜像桥接 CLI [mirror_bridge.py](scripts/remote_mcp/mirror_bridge.py)（protocol v1）与 `app/tests/test_mirror_bridge.py`。
  - 新增 [studio_client.py](scripts/codex_switch/studio_client.py)（含进程内 `match_instance()`）；改造 `sessions.py`、`t3code.py`、`t3_entry.sh`、`herdr.py`（`agents_online`/`enable_keep` 每快照仅调 1 次 `list_instances`）、`herdr_board.py`、`docs/skills/herdr-helper/`（`managed()` 加 PID 检查与退避）及 `collaboration.py`（自动迁移指向旧 Ferret `agent_launcher.py` 的模板与 `programs.json`）。
  - 删除已迁至 Studio 的 7 个模块和 3 个旧测试；更新 `build.sh` 与 `install.sh`。
  - 验证：`env -u FERRET_AGENT /usr/bin/python3 -B -m unittest discover -s app/tests` **445 项通过（1 跳过，0 失败）**；`bash app/scripts/build.sh` 成功构建并验签 `app/build/Ferret.app`；23 个代码文件全部 `< 20,000` 字节。
  - 待用户确认后运行 `bash app/scripts/install.sh`（配套先安装 Studio 并执行 `runtime/setup.py --hooks`）。

- **2026-12-25 00:46:40 +08:00** 已本地提交休眠 4517fcb、共享进度板 35f586d、Herdr 编号管理 46a32ef。配套 herdr-studio 180c5f9 已包含 AGY 收件箱修复 87a9310。未推送。执行 `git log -4 --oneline` 核对，测试及安装证据见下。

- **2026-12-25 00:43:10 +08:00** 对话休眠已安装验签，未提交。接手运行 `cd /Users/seraku/Documents/DSH/ferret && /usr/bin/python3 -B -m unittest app.tests.test_dormancy`。scripts/codex_switch/dormancy.py:1 桥接 Studio 与三种启动器，sessions.py 排除切号，agent_supervisor.py、agent_history.py 核对 agy 锁与 mcode 历史。新增 ~/.minimax/hooks.json 的 SessionStart，mcode_session.py --install 已验证幂等。见 docs/HARNESS_RESTART.md 和 ../herdr-studio/SLEEP.md。安装前备份 app/.cache/backup/Ferret.app-20261225-003818，修复 mcode 提示符双空格前备份同目录 004231。Swift 全过，Python 459 项含 1 跳过，见 log/sleep-suite.log。修复后 5 项回归及真实 mcode 在独立 Core 的原地址休眠唤醒通过（模拟后台窗口，历史标题和原回复均恢复），见 log/sleep-cycle2.log、log/sleep-real-{core,mcode}.log。只读检查 7 个 Codex 有 6 个符合，1 个在忙。未手动暂停日常 Core 的对话。旧 agy/mcode 下次从新版 Herdr 入口启动才可休眠。真实 agy 与 Codex 的休眠仅模拟测试，若需实测，请用隔离会话对照历史 ID。

- **2026-12-25 00:24:03 +08:00** 设置新增「Herdr」标签页（Herdr 对话编号重置与活跃对话记录），已构建安装验签，未提交，未重启本机运行中的 `herdr-core` 或 Ferret 进程。接手执行 `cd /Users/seraku/Documents/DSH/ferret && bash app/scripts/test.sh`。后端 [herdr_ids.py](scripts/codex_mcp/herdr_ids.py)（19,410 B）实现首位 `1-9` + 30 进制编解码、活跃对话持久化（`~/Library/Application Support/Ferret/herdr-id-reset.json`）及自动跳过全部现存/在线/文档引用编号（最小连续空档 256）；在线重置需确认后走 `server.stop` → 重读 `terminals.json` 复算 → 备份到 `herdr-terminals-backup.json` 并原子写回 → `herdr-core --json server start`（清除 `NO_COLOR`）并检测竞态。入口 [dashboard.py](scripts/codex_mcp/dashboard.py:97) 不限协作模式；UI [HerdrIDPreferences.swift](app/src/HerdrIDPreferences.swift) 挂在 [AgentManagementView.swift](app/src/AgentManagementView.swift) 第 4 标签，[build.sh](app/scripts/build.sh) 与 [install.sh](app/scripts/install.sh) 已校验打包。Swift 全过（含 `Herdr ID preferences UI`），Python 454 项通过、跳过 1 项（含独立 `/tmp` session 的真实 `herdr-core` 重置集成测试）；已装包只读探测本机 Core 正常（`t4j90` → `t1`，`safeRunway=103797`，`activeCount=8`，`occupiedCount=21`）。安装备份 `app/.cache/backup/Ferret.app-20261225-002356`，日志见 `log/herdr-id-{tests,build,install}.log`。重开 Ferret 即可看到新标签页；实机在线重置待用户确认后手动触发。

- **2026-12-25 00:01:10 +08:00** Ferret 已安装验签并正常重启，Herdr Core 在线，未提交。接手执行 `bash app/scripts/test.sh`。app/src/HelperDashboard.swift:15 和 ProgressBoard.swift:1 在原图区域切换「时间线 / 共享信息板」，保留时间线位置、收件人和草稿。scripts/codex_mcp/dashboard_boards.py:1 按当前成员选板，允许单独切换主 Agent，只读且自动刷新。安装前备份 app/.cache/backup/Ferret.app-20261225-000019。沙箱预览受 WindowServer 限制，已在隔离目录重跑 Swift 通过，深浅双色两尺寸预览见 .cache/board-ui/board-window-*.png。Python 447 项跳过 1 项，其余通过。实机仅验证读板，用模拟 Core 核对 MCP、CLI 到协作页和双主隔离，见 log/board-ui-{swift,tests,installed}.log。

- **2026-12-24 23:43:58 +08:00** 共享进度板已安装验签，未提交。接手执行 `/usr/bin/python3 -B -m unittest discover -s app/tests -p test_progress_board.py`。scripts/codex_mcp/board.py:1 每板独立读写锁和原子替换，UTF-8 JSON 限 5,000 字节，移除最早整条，单条超限拒绝。herdr_board.py 核对在线主终端、启动器和直属关系。桌面端 codex_board 与 ferret_board 按项目、主会话和组号隔离，缺标识仅限独立连接。已同步 Herdr 技能，未重启，旧会话可用命令行。备份 app/.cache/backup/Ferret.app-20261224-234329。Swift 通过，Python 445 项跳过 1 项，专项 57 项通过。16 进程和 750 次混合读写通过。实机读板，写入在模拟 Core、桌面端模拟模型上验证。见 log/board-{tests,focused,installed}.log。

- **2026-12-24 12:39:40 +08:00** 本次发布从 058f010 起，0e8ced0 收录账号切换、协作、预览与镜像更新，重新登录修复单独提交。git log -2 --oneline 查看两项。暂存区导出到 .cache/rp 复测，见 log/relogin-staged-{tests,build}.log。

- **2026-12-24 12:34:53 +08:00** app/src/CodexAlertCards.swift:129、CodexAlertPanel.swift:363 为过期或凭据无效的已登记账号提供「重新登录」，默认浏览器打开授权页，也可复制链接。scripts/codex_switch/login_flow.py:88 在库锁内复核原 ID、身份和凭据变化，当前账号同时更新使用中的凭据。已安装验签，备份 app/.cache/backup/Ferret.app-20261224-123318。旧进程已退出，重启脚本等待超时后用 open -g 启动新版，服务正常，4 账号中 1 备用待本人授权。随包包含 12 月 22 日已同步的 Herdr 启动器修复。bash app/scripts/test.sh 的 Swift 通过，Python 437 项跳过 1 项，其余通过。另跑 13 项登录测试全过，真实 Codex 获取链接后取消，完成授权用模拟账号，见 log/relogin-{tests,installed,python}.log。

- 2026-12-21 至 12-22 [协作模式、T3 Code、额度与预览记录](HANDOFF-20261221-22.md)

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
