# Ferret 交接记录

最后更新 **2026-12-07 14:58:00 +08:00**

## 当前状态

Ferret 已完成精简改造，保留四块能力：远端工作区、服务器管理、本机网络代理、状态栏额度面板。旧的 SSH 反向隧道、端口映射、ChatGPT/Antigravity 启动器、同步、会话管理、流量图表和“写 `~/.ssh/config`”路径已整体移除。

- 服务器只作为工作区的绑定键：`probeHost` 是 OpenSSH 别名或 `user@host`；HostName、端口、用户名、密钥、跳板全部交给 OpenSSH。
- 添加/编辑共用一个表单，后台用 `ssh -G` 预览有效主机；已有镜像绑定的服务器只允许改显示名。
- 删除服务器只改 Ferret 配置，不碰 `~/.ssh/config`、镜像、工作区或后台任务。
- 主窗口左侧是服务器列表 + 添加按钮 + 底部网络代理；右侧是服务器头、SSH 状态胶囊和直接挂载的 `WorkspaceSettingsView`。
- 代理状态支持 auto / tun / system / manual；主窗口可见且非休眠时每 30 秒刷新，隐藏、最小化或休眠时暂停。
- 菜单栏左键打开 350 pt `NSPopover` 额度面板，显示 DeepSeek、Codex、Antigravity 和 MiniMax；右键为刷新代理 / 打开主窗口 / 随窗口隐藏 Dock 图标（默认开启）/ 退出。关闭、最小化或隐藏主窗口时自动切换 `.accessory` 隐藏程序坞图标，打开主窗口恢复 `.regular`。打开时先显缓存再后台 `read --stream`，刷新按钮强制重查；面板可见时每分钟更新倒计时。


### 远端镜像 Hook 取消本地 Shell 拦截，仅保留写保护与启动提示（2026-12-07 14:58:00 +08:00）

- **移除 Shell 拦截与精简守卫**：[hook_guard.py](scripts/remote_plugin/hooks/hook_guard.py)（6,757 B）取消 `PreToolUse` 对本地 shell（`run_command` / `Bash` / `bash`）的拦截，彻底放行 `hc`、本机技能与各类本地命令行工具；保留 `SessionStart` / `UserPromptSubmit` 远端镜像上下文提示，以及 `PreToolUse` 对镜像根目录（`cache/` 外）的写入/编辑/补丁保护（`write_file`/`edit_file`/`Write`/`Edit`/`write`/`edit`/`apply_patch`）。
- **收窄各 Agent `PreToolUse` matcher**：更新 [hooks.json](scripts/remote_plugin/hooks/hooks.json)（`Write|Edit`）、[antigravity.py](scripts/remote_mcp/agents/antigravity.py)（`write_file|edit_file`，`_owns_named` 兼容旧版 `run_command|write_file|edit_file` 无冲突升级）、[codex.py](scripts/remote_mcp/agents/codex.py)（`apply_patch`）、[minimax.py](scripts/remote_mcp/agents/minimax.py)（`write|edit`）、[zcode.py](scripts/remote_mcp/agents/zcode.py)（`Write|Edit`），本地命令调用不再触发 hook 进程。
- **测试与装包**：同步更新 [test_antigravity_hooks.py](app/tests/test_antigravity_hooks.py)、[test_agent_hook_protocols.py](app/tests/test_agent_hook_protocols.py)、[test_agent_adapters.py](app/tests/test_agent_adapters.py) 与 [test_remote_mcp_integration.py](app/tests/test_remote_mcp_integration.py)；全量 Swift 1,014 项检查与 Python 252 项测试验证通过，已重编并原子安装 `/Applications/Ferret.app`。

### 预览标注导出工具、右侧临时标注边栏与静默内置文档（2026-12-07 00:17:00 +08:00）

- **顶部标注模式切换与 6 工具**：由 `gpt-6.2-sol high` 主实现、主代理独立审核并补齐两处体验优化（后台 `.accessory` 模式下点「标注」自动激活聚焦；单文件回看标注卡片时再次点击同卡返回原件）。新增 [PreviewAnnotationModels.swift](app/src/PreviewAnnotationModels.swift)、[PreviewAnnotationDrawing.swift](app/src/PreviewAnnotationDrawing.swift)、[PreviewAnnotationOverlay.swift](app/src/PreviewAnnotationOverlay.swift)、[PreviewAnnotationToolbar.swift](app/src/PreviewAnnotationToolbar.swift) 与 [PreviewPanelAnnotations.swift](app/src/PreviewPanelAnnotations.swift)，支持 `⌘E` 切入标注模式、椭圆/矩形/箭头/画笔/文字与**跨页连续递增编号圆点（①②③…，支持拖移位置与手柄缩放半径）**、4 色点、`⌘Z`/`⇧⌘Z` 撤回重做、`Esc` 取消、`⌘↩` 完成；进入时锁定窗口背景拖拽并禁用文件切换。
- **分类型导出与 PNG 压缩**：[PreviewAnnotationExporter.swift](app/src/PreviewAnnotationExporter.swift) 支持图片原图合成、PDF 跨页标注并**仅导出有标注的页**（兼容旋转/裁切页）、无 JS 沙箱 WebView 冻结视口合成、Quick Look 通过 `QLThumbnailGenerator` 取静态底图（绝不触发屏幕录制权限弹窗）；输出统一压缩至长边 `≤ 1600 px`、`≤ 1.5 MB`（`1,572,864 B`）的合法 `.png`（不透明图自动去 Alpha）。
- **右侧临时标注边栏与 1A 清理**：[PreviewAnnotationSidebar.swift](app/src/PreviewAnnotationSidebar.swift) 与 [PreviewAnnotationStore.swift](app/src/PreviewAnnotationStore.swift) 实现无标注时自动隐藏的 192 pt Liquid Glass 边栏，支持缩略图回看、向外拖出真实 `.png` 文件 URL、右键「复制图片（`.png` + `.fileURL`）/ 复制文件路径（`.string`）/ 在 Finder 显示 / 删除」与 `⌘C` 复制；临时文件存于 `0700` `~/Library/Caches/Ferret/annotations/<run-id>/`（带 `flock` + `O_NOFOLLOW` 启动残留清扫）；遵循 1A 语义：`Esc` 仅隐藏保留，点红叉关闭、清空全部、`preview_close(clear: true)` 或退出应用时清除临时 PNG。
- **静默内置必要文档**：新增 [docs/FERRET_GUIDE.md](docs/FERRET_GUIDE.md)（含服务器直填 `~/.ssh/config` Host 名、免密预检、Agent 修改 `config.json` 规范、预览 MCP 与标注清理规则）及仓库副本 [docs/skills/ferret-preview/SKILL.md](docs/skills/ferret-preview/SKILL.md)，同步更新 [README.md](README.md) 与 [DESIGN.md](DESIGN.md)；[build.sh](app/scripts/build.sh) 静默打包上述文档及 `AGENT_ADAPTERS.md` 至 `Ferret.app/Contents/Resources/`（不在界面展示给用户）并强制校验。
- **全量验收与实装**：`app/scripts/test.sh` 通过 **1,014 项 Swift 检查**（含 69 项标注检查、60 项预览检查、83 项图标检查）与 **256 项 Python 测试**；浅深色 2× 离屏预览（[preview-annotate-light.png](.cache/ui-liquid-glass/offscreen/preview-annotate-light.png) / [dark](.cache/ui-liquid-glass/offscreen/preview-annotate-dark.png)，1720×1240）与 680 pt 工具栏均通过目检；全部 `.swift`/`.py` 严格 UTF-8 且 ≤ 20,000 B，`git diff --check` 通过。已安装 `/Applications/Ferret.app`（严格验签通过，运行 PID `65367`，旧包备份 [Ferret.app-20261207-001552](app/.cache/backup/Ferret.app-20261207-001552)），实机 `ferret-preview` MCP 推图验证通过。

### 动态控制栏图标、按对话分组隔离与文件预览 MCP（2026-12-06 22:00 – 23:12 +08:00）

- **8 帧动态菜单栏雪貂**：[FerretIcon.swift](app/src/FerretIcon.swift) 与 [StatusBarController.swift](app/src/StatusBarController.swift) 提供 `20 × 18 pt` 模板动效（静态图 `1×/2×/3×` 与 `HEAD` 一致），有预览文件时 `0.16 s` 循环，空闲点击单次播完 1 轮，休眠/Reduce Motion 降级为 `2.5 pt` 圆点提醒图；对照图 [menubar-animated-frames.png](.cache/icon-ref/preview/menubar-animated-frames.png)。
- **文件预览 MCP 与多对话隔离**：新增纯标准库 [scripts/preview_mcp/](scripts/preview_mcp/)（`preview_show` / `preview_list` / `preview_close`，25/100 MiB 上限与 `realpath` 敏感路径防逃逸），通过 [preview_component.py](scripts/remote_mcp/agents/preview_component.py) 与 [features.py](scripts/remote_mcp/agents/features.py) 纳入统一 Agent 管理；[PreviewIPCServer.swift](app/src/PreviewIPCServer.swift)（`0600` `preview.sock` + `getpeereid`）与 [PreviewSessionStore.swift](app/src/PreviewSessionStore.swift) / [PreviewSidebarViews.swift](app/src/PreviewSidebarViews.swift) 实现 `.popover` 同款悬浮窗、自动按 `<项目> · <客户端>` 会话隔离（`32 pt` 液态玻璃会话条、`group` 与 `allSessions`）及右键菜单「打开文件预览」；全局技能位于 `~/.agents/skills/ferret-preview/SKILL.md`。[独立复审](.cache/preview-mcp-review.md) 全清。

### 统一可组合 Agent 适配器与控制栏视觉收口（2026-12-06 13:45 – 20:43 +08:00，已推送 `a400301`）

- 将 Agent 集成与额度采集统一收编到 [registry.py](scripts/remote_mcp/agents/registry.py) / [base.py](scripts/remote_mcp/agents/base.py)（按需挂载 `mcp`/`hooks`/`quota`/`preview` 组件，额度 `schemaVersion: 2`）；Swift 侧全动态组件化渲染（[QuotaPayload.swift](app/src/QuotaPayload.swift)、[QuotaCardComponents.swift](app/src/QuotaCardComponents.swift)）、6 pt 进度条叠加 `3.5 × 10 pt` 液态玻璃匀速参考竖条（[QuotaPace.swift](app/src/QuotaPace.swift) / [QuotaProgressBar.swift](app/src/QuotaProgressBar.swift)）、14 pt 同心圆角滚动遮罩（[QuotaScrollView.swift](app/src/QuotaScrollView.swift)）；彻底移除静态 `Remote tree preview` 及 `.ferret/remote-tree.txt`。独立复审签字通过（[复审报告](.cache/unified-agent-review.md)），已推送 `main` @ `a400301`。

### 2026-12-05 阶段摘要：原生 Liquid Glass 与 Agent 直连集成（2026-12-05 15:22 – 17:51 +08:00）

- **原生 Liquid Glass**：浮动侧栏、Hero 徽章、状态栏顶栏与主按钮采用 macOS 26/27 `NSGlassEffectView` / `NSGlassEffectContainerView`（macOS 13–25 回退 `NSVisualEffectView`），透明标题栏与统一工具栏定位交通灯，独立复审 6 项全清。[设计约定](DESIGN.md) · [复审记录](.cache/liquid-glass-review.md)
- **Agent 直连集成**：移除旧 Magpie 集成依赖，改为 Python 动态注册表直接管理 Antigravity、Codex、DSH、MiniMax Code、ZCode（默认 `project` 范围，DSH 须显式选 `global`），旧 Magpie 确认解绑且兼容清理本机 12 处旧条目；独立复审 12 项全清。[适配器契约](docs/AGENT_ADAPTERS.md) · [复审报告](.cache/agent-manager-review.md)
- **图标放大（2026-12-04 17:22 +08:00）**：Dock 雪貂等比放大 22% 并居中，菜单栏 20 × 18 pt 模板同步校验。[矢量源码](app/src/FerretIcon.swift) · [图标](app/assets/AppIcon.icns)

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

## 未决与下一步

1. **启用 `ferret-preview` MCP**：打开 Ferret 主窗口 → **Agent 集成管理**，为需要的 Agent（Antigravity / Codex / DSH / MiniMax / ZCode）打开右侧「文件预览 MCP」开关即可在所有本机与远端 CLI/TUI 对话中使用；也可右键顶部状态栏图标随时点击「打开文件预览」。
2. **Git 提交与推送**：上一已推送基线为 `eb2967e`；本轮「取消远端镜像 Hook 的本地 Shell 拦截、收窄各 Agent matcher」改动及对应单测尚未提交到 GitHub，实机体验满意后可按 `git-commit` 提交推送。

## 历史

2026-11-03 至 2026-12-04 历史记录已归档（见 git 历史）。备注：`~/Documents` 受 TCC 保护，子进程访问遇 `EPERM` 时改用 `hc` 或授权命令。
