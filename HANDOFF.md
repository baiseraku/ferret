# Ferret 交接记录

最后更新 **2026-12-04 03:27:40 +08:00**

## 状态快照

更新于 2026-12-04 03:27:40 +08:00

- **2026-12-04 03:27:40 +08:00** 修复两处实测 bug：① `actionLabel` / `headerName` / `headerSub` 缺少水平低压缩阻力与单行截断导致清理长回执把窗口从 900 pt 拉宽至 3,999 pt（修复后 `StretchRepro` 复测 `900.0 → 900.0`，零拉伸），`reportSessionFeedback` 底部仅展示单行摘要、完整明细放 `toolTip` 与反馈日志（[WindowUI.swift](app/src/WindowUI.swift)、[SessionActions.swift](app/src/SessionActions.swift)）；② 原生删除已清空共享库/历史行后，Codex/AGY 补清仍先全局 `open_holders` 导致误报「部分残留」，改为逐库/逐文件先通过快照确认是否真有残留行再查占用（[codex_cleanup.py](scripts/session_manager/codex_cleanup.py)、[agy_support.py](scripts/session_manager/agy_support.py)、[agy_cleanup.py](scripts/session_manager/agy_cleanup.py)）。Swift 185 项、Python 会话 75 项（3.9 与 3.15.2 零警告）通过；已安装 `/Applications/Ferret.app`（严格签名与构建版 SHA-256 `acc801de7e01c2b001d5d87d35ffa0c73ca7b709cca0dd6fbd4e6fe84253658f` 一致、随包 `session_manager/` 零差异）并重启（PID `10531`）。
- **2026-12-04 02:37:20 +08:00** 将 Codex CLI 代理开关集成到侧栏「启动 ChatGPT | CLI 开/关 ▾」分段按钮下拉菜单（单勾选项），并按 `de-slop` 完成整页减法精简与交互补齐，经 `sol-review` 最终签字 **通过**（[de-slop-review.md](.cache/de-slop-review.md)）。主要改动：侧栏去掉冗余外框/眉标/副标题「远程隧道」与全角「＋」；ChatGPT/Antigravity 启动补齐忙碌守卫、原位「启动中…」、后台状态探测与退出超时中止、键盘焦点及窗口激活刷新；会话列表去掉双重圆角边框、常驻提示、来源彩色胶囊与逐行橙字，「显示」改为「在 Finder 中显示」；全页字号收束为 12/13/17/20 pt 四档；主区「启动」改为 `Theme.accentSoft` + `Theme.menuGreen`（浅色 7.18∶1、深色 6.13∶1）。Swift 185 项全过，全部改动文件 ≤ 20,000 字节；已安装到 `/Applications/Ferret.app`（严格签名通过，主程序 SHA-256 `f429f9ebc0f5422138e4c6fe4fe277faf1f5a986f17f8b08292a85a926e8164d` 与构建版一致）并重启（PID `3553`）。
- **2026-12-03 23:49:30 +08:00** Ferret 新增第 6 个标签页「会话管理」，支持查看与彻底清理本机 **Codex**、**AGY（CLI 与桌面端）**、**DSH** 历史会话及关联文件/索引记录。后端模块位于 [scripts/session_manager/](scripts/session_manager/)（11 个文件），Swift/AppKit 前端位于 [SessionManagerView.swift](app/src/SessionManagerView.swift)、[SessionClient.swift](app/src/SessionClient.swift)、[SessionActions.swift](app/src/SessionActions.swift)、[SessionDeletionPlan.swift](app/src/SessionDeletionPlan.swift)、[SessionDetailController.swift](app/src/SessionDetailController.swift)、[SessionAlertHelper.swift](app/src/SessionAlertHelper.swift)、[SessionRetryActions.swift](app/src/SessionRetryActions.swift)，全部新增/修改代码文件均 ≤ 20,000 字节。经独立审核 `sol-review` 最终签字通过（[session-manager-final-review.md](.cache/session-manager-final-review.md)）。验证：系统 Python 3.9 与本机 Python 3.15.2（`-W error::ResourceWarning`）全量 **194/194** 通过（含 74 项会话管理隔离测试，零警告）；Swift 全量 **185/185** 通过（31 流量 + 50 工作区 + 80 会话 + 24 Antigravity）；AppKit 1000×700 浅色与 780×460 深色截图验收通过；已通过 `install.sh` 安装到 `/Applications/Ferret.app`（严格签名通过、主程序 SHA-256 `98a628280458481d2c8908219c96b786c04137359c1a8d541e8db3cb0f8d77cd` 与构建版逐字节一致、随包 `session_manager/` 零差异，旧版备份于 [Ferret.app-20261203-234840](app/.cache/backup/Ferret.app-20261203-234840)），新进程已启动（PID `91728`）并通过安装版 `cli.py list` 四端只读冒烟。
- **2026-12-03 17:48:51 +08:00** 主窗口最小内容区从 900 × 640 点降到 780 × 460 点。窄窗口收窄服务器栏和隧道输入框，服务器列表与右侧内容可分别滚动。窗口尺寸和页面挂载见 [WindowUI.swift](app/src/WindowUI.swift#L95)，滚动容器见 [UIComponents.swift](app/src/UIComponents.swift#L68)。新版已安装到 `/Applications/Ferret.app` 并重启。
- **2026-12-03 17:40:48 +08:00** 「远端工作区」的远端镜像列表每行新增「复制路径」，写入该行本机镜像的绝对路径，窗口底部显示复制结果。入口在 [WorkspaceSettingsView.swift:220](app/src/WorkspaceSettingsView.swift#L220)，处理逻辑在 [WorkspaceActions.swift:124](app/src/WorkspaceActions.swift#L124)。已构建、安装并启动 `/Applications/Ferret.app`。

- Antigravity 进程级代理：第二张卡片与菜单栏「启动 Antigravity」，入口见 [AntigravityCard.swift](app/src/AntigravityCard.swift)、[AntigravityLauncher.swift](app/src/AntigravityLauncher.swift)，纯参数逻辑在 [AntigravityProxy.swift](app/src/AntigravityProxy.swift)。直接 `Process` 启动，注入 `HTTP(S)_PROXY`、`ALL_PROXY=socks5://…`、`NO_PROXY=localhost,127.0.0.1,::1` 与 `--proxy-server`，并移除 `ELECTRON_RUN_AS_NODE`；日志写入 `log/antigravity-launch.log`。`open --env/--args` 收不到参数，已弃用。
- 已代理实例只切前台；直连实例确认后 `osascript quit`，15 秒未退则放弃。端口取 `localClashPort`（默认 7897）。预检端口不通直接拦、Google 204 不通仅警告。`agy` CLI 代理开关已删除，统一走 Clash TUN；[ShellProxyBlock.swift](app/src/ShellProxyBlock.swift) 仍供 codex 开关使用，当前 `~/.zshrc` 无 agy/codex 段。
- T3 Code 的 Antigravity 已统一走 Clash TUN，`providerInstances.antigravity.environment` 为空；Codex provider 仍有 4 个冗余代理变量，可在 Provider Variables 清掉后重启 T3。
- 2026-11-26 13:30 版签名/安装通过，19 个文件哈希一致；旧版备份 [Ferret.app-20261126-132932](app/.cache/backup/Ferret.app-20261126-132932)。
- 测试：Python 3.15.2 与系统 3.9.6 各 120 项、Swift 105 项通过；E2EProbe 复测通过，截图见 [antigravity-e2e-20261126.png](log/antigravity-e2e-20261126.png)。
- 2026-11-26 版后 `contentMinSize` 为 640，新增源码均 ≤ 20,000 字节。
- 远端 MCP、缓存、镜像工作区、Skills、端口映射逻辑未改；Magpie 仍绑定 12 个 Agent（含 antigravity/codex/dsh/zcode）。
- 会话管理两轮改动尚未提交 git；工作区还有此前未提交的修改和未跟踪文件，提交时只挑对应文件。

## 目标、范围与运行方式

更新于 2026-11-26 14:43:48 +08:00

- Ferret 是原生 macOS 菜单栏应用：显示当前服务器状态和最近 60 秒 SSH 流量，提供端口映射、启动 ChatGPT/Antigravity、远端工作区、同步和日志。流量每秒采样，健康检查每 20 秒一次。
- 本机统一用 Clash TUN；Ferret 仍保留 Antigravity/ChatGPT 的进程级代理启动作为兜底。Antigravity 的 Go `language_server` 只读 `HTTP(S)_PROXY`，Chromium 层读 `--proxy-server`；`NO_PROXY` 保护本地 OAuth 回调。
- 配置位于 `~/Library/Application Support/Ferret/config.json`。每台服务器的 `localClashPort` 同时用于 SSH RemoteForward 和本机代理启动。
- Swift/AppKit 应用由 [main.swift](app/src/main.swift) 启动，构建脚本编译 `app/src/*.swift` 到 `app/build/Ferret.app`，安装脚本备份旧版后复制到 `/Applications/Ferret.app`。

```bash
cd /Users/seraku/Documents/DSH/ferret
CLANG_MODULE_CACHE_PATH="$PWD/.cache/swift-module-cache" bash app/scripts/build.sh
CLANG_MODULE_CACHE_PATH="$PWD/.cache/swift-module-cache" bash app/scripts/test.sh
python3 -B -m unittest discover -s app/tests -p 'test_*.py'
```

测试需读取真实 `launchctl` 和 `/bin/ps`；沙盒内会失败，需在非沙盒环境执行。常驻 SSH 由 launchd 管理，测试时勿停止、修复或重启真实隧道。

## 完成记录

- **2026-12-03 23:34:27 +08:00** 完成 Round 4 六项收尾：新增 [SessionAlertHelper.swift](app/src/SessionAlertHelper.swift)、[SessionRetryActions.swift](app/src/SessionRetryActions.swift)、[test_session_manager_round4.py](app/tests/test_session_manager_round4.py)、[SessionManagerRound4Tests.swift](app/tests/SessionManagerRound4Tests.swift)；Python 73 项、Swift 185 项通过。
- **2026-12-03 23:05:09 +08:00** 完成 Round 3 收尾：新增 [test_session_manager_round3.py](app/tests/test_session_manager_round3.py)；Python 65 项、Swift 178 项通过，build + codesign 通过。
- **2026-12-03 22:37:25 +08:00** 完成复审 Round 2：10 项阻碍全部修复，Python 50 项与 Swift 167 项通过，构建和严格签名通过。
- **2026-12-03 22:14:36 +08:00** 完成会话管理安全审核 14 项修复与回归测试：新增 [fs_safe.py](scripts/session_manager/fs_safe.py)、[agy_support.py](scripts/session_manager/agy_support.py)、[dsh_cleanup.py](scripts/session_manager/dsh_cleanup.py)、[SessionDeletionPlan.swift](app/src/SessionDeletionPlan.swift) 和 [test_session_manager_safety.py](app/tests/test_session_manager_safety.py)。Python 25 项、Swift 151 项通过；`codesign --verify --deep --strict` 通过。按分工，`unittest discover` 全量与 `launchctl`/`lsof` 相关测试由主 agent 在非沙盒环境复跑。
- **2026-12-03 17:48:51 +08:00** macOS AppKit 探针验证五个标签页在 780 × 460 和 1000 × 700 点之间往返缩放，覆盖叠加和常驻滚动条、20 台测试服务器的列表滚动、8 条测试镜像和输入框横向布局。105 项现有 Swift 检查通过。安装版签名校验通过，主程序与构建版逐字节一致，新进程已启动。旧版备份于 [Ferret.app-20261203-174841](app/.cache/backup/Ferret.app-20261203-174841)。
- **2026-12-03 17:40:48 +08:00** Swift 流量、工作区和 Antigravity 共 105 项检查通过。AppKit 探针使用独立剪贴板，验证两条镜像分别复制含中文或空格的完整路径，且显示成功提示。安装版严格签名校验通过，主程序与构建版逐字节一致，已确认启动新进程。旧版备份于 [Ferret.app-20261203-174019](app/.cache/backup/Ferret.app-20261203-174019)。
- **2026-11-26 14:43:48 +08:00** 按用户要求删除 Ferret 的 agy CLI 代理功能：`AgyCLIProxy.swift` 移除，[AntigravityLauncher.swift](app/src/AntigravityLauncher.swift) 删除 `agyInstalledPath`/`onToggleAgyCLIProxy`，[AntigravityProxy.swift](app/src/AntigravityProxy.swift) 删除 `agyCandidates`，[AntigravityCard.swift](app/src/AntigravityCard.swift) 移除「agy 走代理」开关并更新副标题，[AntigravityTests.swift](app/tests/AntigravityTests.swift) 删除 agy 用例（24 项通过）。`ShellProxyBlock` 仍供 codex CLI 开关使用；`~/.zshrc` 当前无 agy/codex 段。构建/安装成功，`/Applications/Ferret.app` PID 43625，19 个文件 SHA-256 与构建版一致，主程序 `257804ff9431b9489f0ece9ae54c33da5d84ade7206293def9fab5f2b25d0bd7`，旧版备份 `Ferret.app-20261126-144303`。截图见 [ferret-no-agy-20261126.png](log/ferret-no-agy-20261126.png)。
- **2026-11-26 14:05:59 +08:00** 代理恢复后 E2E 复测通过：Google 204、Antigravity 登录态与模型选择器正常，`language_server` 14 条连接 7897，退出干净；未实际发消息。截图见 [antigravity-e2e-20261126.png](log/antigravity-e2e-20261126.png)。
- **2026-11-26 13:30:13 +08:00** 完成 Antigravity 桌面端与 CLI 代理：新增 [AntigravityProxy.swift](app/src/AntigravityProxy.swift)、[AntigravityLauncher.swift](app/src/AntigravityLauncher.swift)、[AntigravityCard.swift](app/src/AntigravityCard.swift)，[ShellProxyBlock.swift](app/src/ShellProxyBlock.swift) 抽取 `.zshrc` 标记段，菜单栏接入启动项；[AntigravityTests.swift](app/tests/AntigravityTests.swift) 26 项。启动方式与代理变量见状态快照。
- **2026-11-26 09:05:09 +08:00** 完成 `ferret-remote` 的 7 项复审修复：[server.py](scripts/remote_mcp/server.py) 的关闭写 stdout、`close()` 返回 `clean`、超时 `os._exit(0)`、拒绝重复 `request_id`；[ssh_pool.py](scripts/remote_mcp/ssh_pool.py) 的 EOF 等待、selector 提前创建、按 dev/ino 校验、任意大整数超时；[remote_ops.py](scripts/remote_mcp/remote_ops.py) 的 `push_blob` 共用路径锁。两套 Python 各 120 项、Swift 31 + 50 项通过；构建版与安装版 20 个文件一致，完整清单见 [install-manifest-20261126-090328.txt](log/install-manifest-20261126-090328.txt)。
- **2026-11-26 08:28:29 +08:00** 完成 `ferret-remote` 并发与取消改造：8 线程 dispatcher、写锁与状态锁、`notifications/cancelled` 清理、`serve()` 的 `shutdown(wait=True)`；`ssh_pool` 有 token 时用 `Popen` 并可取消，`TimeoutExpired` 只检查 mux 后重抛，`MUX_BUSY` 直连重试。新增 [test_remote_concurrency.py](app/tests/test_remote_concurrency.py)，两套 Python 各 87 项通过。
- **2026-11-26 07:56:39 +08:00** 完成远端缓存 Option 1 Enhanced 收尾：`_record` 在落盘前按 4 MiB 上限校验索引，`hash_cached_file` 用 dirfd + `O_NOFOLLOW` 流式 SHA-256，`_plan` 在 `force` 或内容变化时跳过哈希。新增 [test_remote_cache_limits.py](app/tests/test_remote_cache_limits.py)，两套 Python 各 80 项通过。
- **2026-11-25 23:10:01 +08:00** 完成安装版 stdio 搜索、hook 判定和缓存清理回归：真实镜像搜索 1.572 秒返回 5 条，`rm -rf cache` 被拒、`cache/.cache` 放行；两套 Python 各 49 项通过。
- **2026-11-25 22:24:05 +08:00** 完成 12 个 MCP 工具的 annotations、安装版 `initialize`/`tools/list`/`remote_info` 冒烟和严格签名校验；两套 Python 各 41 项通过。
- **2026-11-25 21:42:00 +08:00** 隔离验证 Magpie 0.1.4762 的 `--local` 参数位置、`agents=` 留空和 `all` 拒绝；Ferret 从插件导入动态 Agent 名单并复核绑定。两套 Python 各 39 项通过。
- **2026-11-25 20:13:59 +08:00** 完成工作区 MCP、JSON CLI、Magpie hook 和「远端工作区」第五个标签页；Python 3.15 与系统 3.9 各 31 项通过。
- **2026-11-25 19:59 至 20:53** 完成端口映射开关（卸载/恢复 LaunchAgent、SSH-only 健康检查）和 Phase 1B 安装版；Swift 31 项流量、50 项工作区检查通过。
- **2026-11-23 13:39:20 +08:00** 「CLI 走代理」开关通过 AppKit 布局、同 zsh 开启/关闭、启动文件逐字节还原和 Codex Doctor HTTP/WebSocket 验证；构建、签名、安装、重启通过。见 [cli-proxy-build.log](log/cli-proxy-build.log)。
- **2026-11-22 13:49:59 +0800** Skills 双端对比与单项上传完成：按含 `SKILL.md` 的直接子目录配对，比较相对路径、内容和执行权限，更新前备份服务器旧目录；真实服务器只读扫描通过。见 [skills-comparison-validation.md](log/skills-comparison-validation.md)。
- **2026-11-16（安装时间未记录）** 菜单加入「启动 ChatGPT」，沿用 [ChatGPTLauncher.swift](app/src/ChatGPTLauncher.swift) 的代理启动动作；重建、签名、安装和哈希核对通过。见 [menu-chatgpt-validation.md](log/menu-chatgpt-validation.md)。
- **2026-11-14 至 2026-11-15** 原生信息区、60 秒流量曲线、Dock 随窗口隐藏和配色调整完成；原 113,459 字节主文件按功能拆分，源码最大 14,926 字节；31 项检查和真实隧道采样通过。见 [menu-bar-validation.md](log/menu-bar-validation.md)、[menu-readability-validation.md](log/menu-readability-validation.md) 和 [DESIGN.md](DESIGN.md)。
- **2026-11-03 至 2026-11-13（时间未记录）** 初始隧道菜单、SSH 状态与流量采样、日志读取和窗口基础结构搭建；早期记录保存在 [HANDOFF.html](HANDOFF.html)。

## 阻塞与下一步

更新于 2026-11-26 14:43:48 +08:00

1. **桌面端已复测通过**：代理恢复后 Antigravity 能正常登录、显示模型选择器，`language_server` 有 14 条到 7897 的连接。尚未实际发送对话消息；下次打开 Antigravity 发一条消息即可完成最后验证。
2. **Codex 代理清理（可选）**：TUN 开启后 T3 的 Codex provider 不再需要 `HTTP_PROXY`/`HTTPS_PROXY`/`ALL_PROXY`/`NO_PROXY`；当前四项仍在，清掉后需重启 T3 Code。Ferret 的「CLI 走代理」当前关闭，`.zshrc` 无 codex 段。
3. **可选**：ChatGPT 仍走 `open --env/--args`。本次发现 Antigravity 经 `open` 收不到 `--args`，若 ChatGPT 代理也异常，可评估把 [ChatGPTLauncher.swift](app/src/ChatGPTLauncher.swift) 改成同样的直接 spawn；本轮未改。
4. **测试环境**：`app/scripts/test.sh` 和探针需要非沙盒执行（`launchctl`、`/bin/ps`、`lsof`）。沙盒内只会看到环境限制导致的失败。
5. **提交**：2026-12-03 会话管理修复未提交。2026-12-03 会话管理两轮改动文件为 [SessionActions.swift](app/src/SessionActions.swift)、[SessionManagerView.swift](app/src/SessionManagerView.swift)、[SessionDeletionPlan.swift](app/src/SessionDeletionPlan.swift)、[SessionManagerTests.swift](app/tests/SessionManagerTests.swift)、[AppDelegate.swift](app/src/AppDelegate.swift)、[WindowUI.swift](app/src/WindowUI.swift)、[test.sh](app/scripts/test.sh)、[scripts/session_manager/](scripts/session_manager/) 与三个 Python 测试文件；Round 2 另含 [agy_cleanup.py](scripts/session_manager/agy_cleanup.py)、[codex_cleanup.py](scripts/session_manager/codex_cleanup.py)、[SessionDeletionPlan.swift](app/src/SessionDeletionPlan.swift)、[SessionClient.swift](app/src/SessionClient.swift)、[SessionDetailController.swift](app/src/SessionDetailController.swift)；Round 3 另含 [test_session_manager_round3.py](app/tests/test_session_manager_round3.py)。此前未提交的改动，提交时只挑 [AntigravityProxy.swift](app/src/AntigravityProxy.swift)、[AntigravityLauncher.swift](app/src/AntigravityLauncher.swift)、[AntigravityCard.swift](app/src/AntigravityCard.swift)、[ShellProxyBlock.swift](app/src/ShellProxyBlock.swift)、[CodexCLIProxy.swift](app/src/CodexCLIProxy.swift)、[AppDelegate.swift](app/src/AppDelegate.swift)、[AppMenu.swift](app/src/AppMenu.swift)、[StatusBarController.swift](app/src/StatusBarController.swift)、[WindowUI.swift](app/src/WindowUI.swift)、[AntigravityTests.swift](app/tests/AntigravityTests.swift) 和 [test.sh](app/scripts/test.sh)。
6. **T3 Code 统一走 TUN**：Antigravity provider 的 environment 已为空，TUN 已开启；之前 400 的根因是生成/AICode 绕过 `HTTP_PROXY` 直连，TUN 可以覆盖。若仍报 400，再考虑节点 IP 信誉或账号地区。

## 关键决策和历史摘要

- **Antigravity 启动方式**：不使用 `open --env/--args`，改为 Swift `Process` 直接启动，原因是实测主进程收不到 `--args`；同时必须移除 `ELECTRON_RUN_AS_NODE`，否则 Electron 会按 Node 模式解析并报 `bad option`。`ALL_PROXY` 用 `socks5://`，因为部分 CLI 只按 SOCKS 解释它，而 Clash 的 mixed 端口同时支持 HTTP 和 SOCKS5。
- **代理范围**：只注入 Antigravity 桌面端进程；`agy` 函数已移除，桌面端之外统一交给 Clash TUN。`NO_PROXY` 必须保留 `localhost,127.0.0.1,::1`，否则 OAuth 回调和本地 Hub 会断。
- **CLI 配置**：只保留 codex 一个独立标记段，关闭时按字节还原；agy 段已移除。`ShellProxyBlock` 仍是通用实现。
- **远端缓存**：按 size 和 mtime 比较本地、远端与上次同步版本；会覆盖目标侧改动时返回 `conflicts`，用 `force` 显式覆盖。清理缓存与删除镜像只处理本地文件。
- **Skills 同步**：按含 `SKILL.md` 的直接子目录配对，版本号只用于展示，文件相对路径、内容和执行权限用于识别变化；单项更新由用户选中差异后发起，服务器端备份旧目录。
- **菜单与窗口**：保留原生操作项，状态和流量用普通视图保证对比度；累计量按观测增量计算，重连只重置速率基线；窗口不可见时用 accessory 模式隐藏 Dock 图标。早期记录在 [HANDOFF.html](HANDOFF.html)。
