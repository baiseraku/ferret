# Ferret 交接记录

最后更新 **2026-12-06 20:43:20 +08:00**

## 当前状态

Ferret 已完成精简改造，保留四块能力：远端工作区、服务器管理、本机网络代理、状态栏额度面板。旧的 SSH 反向隧道、端口映射、ChatGPT/Antigravity 启动器、同步、会话管理、流量图表和“写 `~/.ssh/config`”路径已整体移除。

- 服务器只作为工作区的绑定键：`probeHost` 是 OpenSSH 别名或 `user@host`；HostName、端口、用户名、密钥、跳板全部交给 OpenSSH。
- 添加/编辑共用一个表单，后台用 `ssh -G` 预览有效主机；已有镜像绑定的服务器只允许改显示名。
- 删除服务器只改 Ferret 配置，不碰 `~/.ssh/config`、镜像、工作区或后台任务。
- 主窗口左侧是服务器列表 + 添加按钮 + 底部网络代理；右侧是服务器头、SSH 状态胶囊和直接挂载的 `WorkspaceSettingsView`。
- 代理状态支持 auto / tun / system / manual；主窗口可见且非休眠时每 30 秒刷新，隐藏、最小化或休眠时暂停。
- 菜单栏左键打开 350 pt `NSPopover` 额度面板，显示 DeepSeek、Codex、Antigravity 和 MiniMax；右键为刷新代理 / 打开主窗口 / 随窗口隐藏 Dock 图标（默认开启）/ 退出。关闭、最小化或隐藏主窗口时自动切换 `.accessory` 隐藏程序坞图标，打开主窗口恢复 `.regular`。打开时先显缓存再后台 `read --stream`，刷新按钮强制重查；面板可见时每分钟更新倒计时。


### 统一可组合 Agent 适配器接口（2026-12-06 20:43:20 +08:00）

- **Python 单一注册与能力组件化**：将原先割裂的 Agent 集成与额度系统统一收编到 [registry.py](scripts/remote_mcp/agents/registry.py) 与 [base.py](scripts/remote_mcp/agents/base.py)。`AgentAdapter` 改为按需挂载独立能力组件（[native_components.py](scripts/remote_mcp/agents/native_components.py) 的 `mcp`/`hooks`、[hook_protocol.py](scripts/remote_mcp/agents/hook_protocol.py) 与 [quota_component.py](scripts/remote_mcp/agents/quota_component.py) 的 `quota`，以及通用 `component(kind)`/`capabilities()` 槽位），支持未来无痛扩展 `skills`/`plugins` 等新能力；[cli.py](scripts/quota/cli.py) 与 [cache.py](scripts/quota/cache.py) 改为完全由注册表驱动（线程池上限 8），输出通用 `schemaVersion: 2` 并兼容读取旧 `v1` 缓存。
- **Swift 全动态组件化额度渲染**：删除硬编码的 `MiniMaxQuotaCardView.swift` 与按 Agent 写死的解码分支，新增 [QuotaPayload.swift](app/src/QuotaPayload.swift)、[QuotaSnapshot.swift](app/src/QuotaSnapshot.swift)、[QuotaLegacy.swift](app/src/QuotaLegacy.swift)、[QuotaCardComponents.swift](app/src/QuotaCardComponents.swift) 与 [QuotaWindowGroupsView.swift](app/src/QuotaWindowGroupsView.swift)。任意 Agent 卡片统一按需渲染余额、订阅日历条、提示/告警与 5h/日/周/月/自定义周期限额（复用 3.5×10 pt 条内液态玻璃参考竖条与 14 pt 同心圆角滚动裁切）；磁盘缓存限制最多 32 张卡且对 MiniMax 强制保底 `requireLiveVerification = true`。
- **单适配器扩展验证与文档**：新增 [test_unified_agent.py](app/tests/test_unified_agent.py) 与 [UnifiedQuotaTests.swift](app/tests/UnifiedQuotaTests.swift)（含余额 + 5h/周/月全能力合成 Agent 端到端验证）；同步更新内置开发文档 [docs/AGENT_ADAPTERS.md](docs/AGENT_ADAPTERS.md) 并已验证与包内 `Resources/docs/AGENT_ADAPTERS.md` 逐字节一致。
- **独立复审与全量验收**：由 `gpt-6.2-sol xhigh` 实现、`deepseek-flash` 只读独立复审签字通过（`P0 = 0`，`P1 = 0`，见 [复审报告](.cache/unified-agent-review.md)）并收口 6 项 P2。`app/scripts/test.sh` 全量通过 **800 项 Swift 检查**与 **246 项 Python 测试**；14 张 2× 离屏预览与改动前基线逐字节一致；`build.sh`（arm64 macOS 13.0、`-warnings-as-errors`、暂存包全量导入烟测含 `hook_guard` 与 `quota.cli`）、严格签名、`git diff --check` 全过，全部 `.py`/`.swift` 文件 UTF-8 且 ≤ 20,000 B。
- **安装与运行**：已安装至 `/Applications/Ferret.app`（严格验签通过，运行 PID `33108`，旧包备份 [Ferret.app-20261206-204243](app/.cache/backup/Ferret.app-20261206-204243)）。

### 控制栏匀速参考竖条与同心圆角滚动裁切（2026-12-06 13:45:00 +08:00）

- **条内液态玻璃匀速参考竖条**：新增 [QuotaPace.swift](app/src/QuotaPace.swift) 与 [QuotaProgressBar.swift](app/src/QuotaProgressBar.swift)，覆盖 Codex 全部窗口、Antigravity 单/双列（147 pt 宽，混排双列共用 10 pt 高度使主轨与重置文案双双齐平）与 MiniMax 非不限额周额度（仅 `id == "weekly"` 缺时长时回退 604,800 秒，耗尽仍显示参考）；DeepSeek 维持余额布局。6 pt 主轨居中于 10 pt 区域，匀速参考以 `3.5 × 10 pt` 液态玻璃竖向胶囊直接叠加在同一 `0%–100%` 剩余比例刻度上（上下各探出 2 pt，两端钳位不裁切；Core Graphics 绘制微投影、三段透色玻璃渐变、浅暗深亮折射描边与 0.55 pt 内高光，避免在卡片内套用多层 `NSGlassEffectView`）。按 `距重置秒数 ÷ 周期秒数` 计算（超周期 ≤ 60 秒钳位 100%，过期或明显超周期隐藏），悬停与 VoiceOver 读出富余/偏快差值，并随 60 秒倒计时更新。
- **底部滚动截断与静止双层视口遮罩**：[QuotaScrollView.swift](app/src/QuotaScrollView.swift) 引入静止双层容器 `QuotaScrollViewport`（外层负责 22 pt 柔和渐隐、内层以独立 `.continuous` 圆角层恒定保持底端 14 pt 连续圆角，右侧留 12 pt 通道不裁切 Overlay 滚动条），彻底移除对 `NSClipView.layer.mask` 与 `maskedCorners` 的依赖，根治真机 `displayIfNeeded()` 翻转 `NSClipView.layer.isGeometryFlipped` 导致滚动后上下渐隐与圆角颠倒、底部出现直角裁断的问题；滚动区底边距与卡片左右统一为 12 pt，滚到底时保留最后一张卡的完整 1 pt 描边，对任意现有及后续新增卡片均适用。同步更新 [DESIGN.md](DESIGN.md)。
- **此前实机收尾小修（2026-12-06 02:42:47 +08:00）**：`legacy_projections.py` 兼容 DSH `- insert: # magpie` 行内注释与 `~/.dsh/magpie-hooks.json`，本机 12 处旧 Magpie `ferret-remote`/`ferret-remote-guard` 已清理完成；`StatusBarController.swift` 改为原生 `item.menu` 锚定修复右键菜单错位；`AgentManagementView.swift` 移除静态“待信任”标签与 `TRUST_REQUIRED` 提示。
- **复审与全量验收**：主功能与滚动裁切经 `deepseek-flash` 只读独立复审签字通过（P0=0, P1=0）并收口 4 项 P2；条内液态玻璃竖条与静止双层视口遮罩均经全量测试（含 `displayIfNeeded` 真实窗口 `CA-render` 像素回归与追加直角卡片测试）及离屏审看核验。`CLANG_MODULE_CACHE_PATH="$PWD/.cache/swift-module-cache" /bin/bash app/scripts/test.sh` 全量通过 **769 项 Swift 检查**（含 79 项匀速与位图检查、46 项滚动裁切、240 项 Liquid Glass）与 **242 项 Python 测试**；全部 `.swift`/`.py` 文件 UTF-8 且 ≤ 20,000 B；`git diff --check`、arm64 macOS 13.0 `-warnings-as-errors` 构建、严格签名与 14 张 2× 离屏预览（[预览目录](.cache/ui-liquid-glass/offscreen/)）均已核对通过。
- **移除镜像静态 `Remote tree preview`（2026-12-06 19:52:45 +08:00）**：[mirror_docs.py](scripts/remote_mcp/mirror_docs.py)、[workspace_cli.py](scripts/remote_mcp/workspace_cli.py)、[remote_ops.py](scripts/remote_mcp/remote_ops.py)、[remote_helper.py](scripts/remote_mcp/remote_helper.py) 全面移除 `Remote tree preview` 区块、`shallow_tree` 拉取与 `.ferret/remote-tree.txt` 写入；已有旧镜像在“刷新文档”时会自动清理残留 `.ferret/remote-tree.txt`。[test_remote_mcp.py](app/tests/test_remote_mcp.py) 24 项远程 MCP 单测全过，`build.sh` 与安装通过。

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
| [app/scripts/build.sh](app/scripts/build.sh) | 干净暂存包、Cocoa + Network、打包图标/remote_mcp/remote_plugin/quota；暂存签名后替换 |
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

1. **实机交互确认**：点击顶部菜单栏 Ferret 图标核验控制栏额度卡片（条内液态玻璃匀速参考竖条、静止双层圆角滚动裁切）与主窗口 Agent 集成管理。
2. **Git 提交与推送**：本轮全部改动尚未提交到 GitHub（上一提交基线 `4b9ec58`），实机确认后可按 `git-commit` 审核暂存并推送。

## 历史

2026-11-03 至 2026-12-04 的旧隧道、流量图表、启动器、同步、会话管理、早期初版验证与 v2 重设计过程记录已归档压缩（详见 git 历史中的旧版 `HANDOFF.md`）；保留核心备注：`~/Documents` 受 macOS TCC 保护，子进程直接访问受保护路径可能遇 `EPERM`，可通过 `hc` 或单独授权命令执行。
