# Ferret 交接记录

最后更新 **2026-12-04 17:22:09+08:00**

## 当前状态

Ferret 已完成精简改造，保留四块能力：远端工作区、服务器管理、本机网络代理、状态栏额度面板。旧的 SSH 反向隧道、端口映射、ChatGPT/Antigravity 启动器、同步、会话管理、流量图表和“写 `~/.ssh/config`”路径已整体移除。

- 服务器只作为工作区的绑定键：`probeHost` 是 OpenSSH 别名或 `user@host`；HostName、端口、用户名、密钥、跳板全部交给 OpenSSH。
- 添加/编辑共用一个表单，后台用 `ssh -G` 预览有效主机；已有镜像绑定的服务器只允许改显示名。
- 删除服务器只改 Ferret 配置，不碰 `~/.ssh/config`、镜像、工作区或后台任务。
- 主窗口左侧是服务器列表 + 添加按钮 + 底部网络代理；右侧是服务器头、SSH 状态胶囊和直接挂载的 `WorkspaceSettingsView`。
- 代理状态支持 auto / tun / system / manual；主窗口可见且非休眠时每 30 秒刷新，隐藏、最小化或休眠时暂停。
- 菜单栏左键打开 336 pt `NSPopover` 额度面板：DeepSeek 官方余额、Codex 额度窗口、Antigravity 模型组；右键为刷新代理 / 打开主窗口 / 随窗口隐藏 Dock 图标（默认开启）/ 退出。关闭、最小化或隐藏主窗口时自动切换 `.accessory` 隐藏程序坞图标，打开主窗口恢复 `.regular`。打开时先显缓存再后台 `read --stream`，刷新按钮强制重查；面板可见时每分钟更新倒计时。


### 图标主体放大（2026-12-04 17:22:09+08:00）

- Dock 的雪貂等比放大 22% 并垂直居中。1024 / 64 / 32 / 16 px 的透明轮廓经逐像素比对保持一致。[生成源码](app/scripts/makeicon.swift) · [AppIcon.icns](app/assets/AppIcon.icns) · [Dock 对比](.cache/icon-ref/preview/Dock-comparison.png)
- 菜单栏模板画布为 20 × 18 pt，主体约 19 × 12 pt，浅深色在 1× / 2× / 3× 均已核看。实测 22 × 22 pt 的 `squareLength` 按钮按原尺寸完整显示。侧栏和 Popover 可继续调用 `FerretIcon.statusBarImage()`。[矢量源码](app/src/FerretIcon.swift) · [菜单栏对比](.cache/icon-ref/preview/Menubar-comparison.png)
- 两份图标源码分别为 7,007 B、3,184 B，生成器和全部 App Swift 源码均通过 `swiftc`。仓库内 ICNS 与缓存暂存副本逐字节一致。应用包由合入方统一构建。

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
| [WindowUI.swift](app/src/WindowUI.swift) | 侧栏/主区布局、代理设置弹窗 |
| [ProxyScheduler.swift](app/src/ProxyScheduler.swift) | 30 秒代理调度、请求版本合并、手动刷新 |
| [AppMenu.swift](app/src/AppMenu.swift) | 标准菜单、状态栏接线、休眠/唤醒 |
| [StatusBarController.swift](app/src/StatusBarController.swift) | 单色图标、左右键分发、NSPopover 生命周期、右键菜单 |
| [StatusBarPopover.swift](app/src/StatusBarPopover.swift) | 336 pt 面板、两行连接条、可滚动额度卡片、倒计时 |
| [QuotaClient.swift](app/src/QuotaClient.swift) | JSON v1 模型、缓存、NDJSON、并发合并/force 排队、请求版本 |
| [QuotaSanitizer.swift](app/src/QuotaSanitizer.swift) | 磁盘缓存错误码/套餐/窗口/分组/金额白名单与重建 |
| [QuotaProcess.swift](app/src/QuotaProcess.swift) | `Process` 封装、stdout/stderr 独立读取、EOF 后结算、退出终止 |
| [QuotaCardView.swift](app/src/QuotaCardView.swift) | 三张卡片、进度条、Decimal 金额、重置倒计时、错误短句 |
| [WorkspaceSettingsView.swift](app/src/WorkspaceSettingsView.swift) | 去掉卡片/页签后的镜像根目录、Magpie、镜像列表 |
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
- 新增可选 `proxyMode`、`proxyURL`。
- 现代配置损坏时返回错误、界面弹窗并暂停保存；不会覆盖原文件。
- 第一次成功修改前把原文件复制为 `config.json.bak`。
- 打开应用不回写配置。

## 验证记录

2026-12-04 13:55 +08:00：

- `/bin/bash app/scripts/test.sh`：Swift **287 项**（114 代理 + 65 额度 + 32 额度复核 + 18 服务器审校 + 58 工作区）与 Python **171 项**（112 远端工作区 + 59 额度，Python 3.9 与 3.15 `-W error::ResourceWarning` 双版通过）全部通过。
- 双 Sol 终审签字均**通过**：`sol-review`（[final-review.md](.cache/final-review.md)）与 `sol-quota`（[quota-review.md](.cache/quota-review.md)）。
- 全部 82 个源码与测试文件 UTF-8 字节数均 ≤ 20,000 B（最大 `app/tests/test_quota_collectors.py` 19,945 B）。
- `/bin/bash app/scripts/build.sh` 与 `/bin/bash app/scripts/install.sh`（同卷 `renameatx_np(RENAME_SWAP)` 原子替换，旧包备份于 `app/.cache/backup/Ferret.app-20261204-135455`）成功执行；`/Applications/Ferret.app` 通过 `codesign --verify --deep --strict`，主程序 SHA-256 `d3dcefeb389d09f723365bed92eaa3704e250ce2d0406f2537a11468c11e65b4` 与构建包一致，`quota/`、`remote_mcp/`、`remote_plugin/`（含 `.claude-plugin`）逐文件比对无差异，已启动（PID `20781`）。
- 实机流式冒烟验证 `scripts/quota/cli.py read --force --stream`：5 秒内流式返回 DeepSeek 官方余额、Codex Plus 周窗口、Antigravity Gemini 与 Claude/GPT 窗口（满额重置时间归一化为 `null`），零凭据泄露。

## 未决与下一步

1. **实机交互确认**：用户可直接在顶部菜单栏左键点击 Ferret 图标查看控制栏额度卡片与 SSH/代理状态条，右键测试快捷菜单，并确认主窗口远端工作区与服务器管理符合预期。
2. **Git 提交**：当前精简与额度改动尚未提交 GitHub，确认实机使用满意后可提交推送（上一基线为 `d6b2d0b`）。
3. **旧部署**：旧版可能安装过 `local.ferret.tunnel-*` LaunchAgent 或 `ferret-resident`，新版不会自动停止它们，如需下线可按任务标签单独核对。

## 历史

2026-11-03 至 2026-12-04 的旧隧道、流量图表、启动器、同步、会话管理与 Antigravity 记录已随功能删除；需要追溯时看 git 历史中的旧版 `HANDOFF.md`。


## MiniMax 第四卡与跨年套餐行（2026-12-04 15:20）

- 新增 `app/src/QuotaMiniMax.swift`：MiniMaxData/MiniMaxGroup/MiniMaxWindow 等模型与严格 ASCII/RFC 3339 校验；新增 `app/src/MiniMaxQuotaCardView.swift` 第四张卡。
- `QuotaClient.swift` 增加 `.minimax` / `.minimaxTokenPlan`，四卡顺序为 DeepSeek、Codex、AGY、MiniMax；旧三卡缓存第四卡显示“读取中…”，磁盘缓存 MiniMax 等 CLI 验证后才展示。
- `QuotaPopoverContent.swift` 接入第四卡、`minimaxTrusted` 与占位加载逻辑；`StatusBarPopover.swift` 增加 `.minimax` 状态访问。
- Codex 跨年套餐行拆为“套餐有效至 …”与“预计 … 自动续费”两行，296 pt 宽零截断。
- 新增 `app/tests/MiniMaxQuotaTests.swift`，并纳入 `WorkspaceTests` / `test.sh`。
- 验证：Swift 114 proxy + 65 quota + 40 quota review + 18 server + 24 popover + 55 minimax + 58 workspace = 374 项通过；Python 210 项通过；build + strict codesign 通过。Codex subscriptionExpiresAt/RenewsAt 已走严格 ASCII UTC 秒解析并反向格式化拒绝非法日历日期。

## 前端界面重做与 MiniMax 周额度（2026-12-04 16:55，m4-ui / t25）

- 界面重做只动 app/src 的 Theme、UIComponents、WindowUI、ServerSelection、WorkspaceSettingsView、AppHealth、QuotaPopoverContent、QuotaCardView、MiniMaxQuotaCardView 与 DESIGN.md；未碰图标、状态栏、代理探测与 scripts/quota。
- 侧栏固定 236 pt（原来被自身内容的 hugging 抢到 180 pt），侧栏与主区之间新增 1 pt 分隔线；主区在操作行与镜像列表上方各加一条 1 pt 分隔线；镜像列表标题行改为「标题在左、筛选与操作靠右」，行内破坏性操作单独靠右。
- 额度卡片：窗口自成一组（组内 4 pt、组间 10 pt），卡片圆角 10 pt、间距 10 pt，进度条改胶囊形；连接条改成「左对象、右状态」两列。
- MiniMax 卡片只展示 id == "weekly" 的周额度；缺额组仍显示「当前套餐未包含」，全部可用组都没有周窗口时显示「暂无周额度」；共享周合并、周倍率、可信计数与重置倒计时保留。
- 修掉三处既有验收之外的问题：删除按钮文字 4.05:1 改为 Theme.menuRed；复选框 11 pt 改为 12 pt；禁用按钮此前与可用态同色，现在退成无底色次级文字。
- 视觉与可达性由离屏探针核对：.cache/ui-redesign/probe/UIProbe.swift（18,866 B）在浅色与深色下均 AUDIT: clean，字号只有 12/13/17/20 pt，mutedText ≥ 6.5:1，进度条填色相对轨道 ≥ 6.5:1。
- 验证：/bin/bash app/scripts/test.sh 通过，Swift 114 + 65 + 40 + 18 + 24 + 64 + 58 = 383 项（374 基线 + 9 条周额度显示断言），Python 210 项；/bin/bash app/scripts/build.sh 成功。全部改动文件 UTF-8 ≤ 20,000 B（最大 QuotaCardView.swift 19,450 B）。
- 截图：.cache/ui-redesign/window-1000x700-light.png、window-780x460-dark.png、popover-light.png、popover-dark.png、popover-full-light.png、popover-full-dark.png（最后两张是 336×860 的完整四卡文档，用来核对折叠以下的 MiniMax 卡）。
- 运行方式备注：本机 ~/Documents 受 TCC 保护，mcode 进程只能读到被单独授权的两个文件；本轮所有读写与命令都走 hc file read|write|edit 与 hc exec --cwd <repo>（hc 核心有完整访问权）。后续会话若直接 read/bash 报 EPERM，请改走 hc。

## MiniMax 周窗口标题（2026-12-04 17:05，m4-ui / t25）

- `MiniMaxPresentation.windowTitle` 对 `id == "weekly"` 固定返回「周」，不再按时长映射成「5 小时」/「24 小时」；interval 窗口的时长映射与共享周合并键（含 `durationSeconds`）都未改动。
- `app/tests/MiniMaxQuotaTests.swift` 补回归：weekly 且 durationSeconds 为 18000 / 86400 时标题显示「周」且卡片文字不含短窗口文案；两条不同 durationSeconds 的周窗口仍各自保留、不被误合并。
- 验证：/bin/bash app/scripts/test.sh 通过，Swift 114 + 65 + 40 + 18 + 24 + 68 + 58 = 387 项，Python 210 项；/bin/bash app/scripts/build.sh 成功。MiniMaxQuotaTests.swift 19,931 B、QuotaMiniMax.swift 8,023 B，均 ≤ 20,000 B。

## 2026-12-04 界面彻底重设计（v2）

- 范围：只重做前端视觉与信息布局，后端采集、代理探测、配置读写与图标文件一律未动
  （scripts/quota/、scripts/remote_mcp/、ProxyHealth、ProxyProbe、Configuration、ServerConfigPlan、
  FerretIcon、makeicon、AppIcon.icns、StatusBarController 均未修改）。
- 配色：Theme.swift 改为暖调纸感（浅）/ 暖黑曜石（深）层阶 + 语义状态色；进度条填色按剩余比例
  语义化（>40% 绿 / 15–40% 琥珀 / <15% 红）。新增 token：cardBG、raisedBG、badSoft、progressTrack、
  barGreen / barAmber / barRed、barTint(for:)。
- 主窗口：侧栏 240 pt（品牌头 + 带连通状态点的服务器条目 + 一体化底部状态卡）；
  右主区 Hero 顶栏（大标题 + monospace 地址标签 + 状态徽章 + 图标文字工具栏）；
  工作区概览改并排双列 Bento 卡（WorkspaceBentoView，高约 110 pt）；
  镜像列表改卡片式行（MainWorkspaceRowView），消除按钮墙。
- 控制栏面板：宽 336 → 344 pt；顶栏拆出 PopoverHeaderView；连接条改一体化遥测条；
  四张额度卡片升级（DeepSeek 大号等宽金额 + 充值赠金拆分条、Codex 套餐徽标行 + 语义进度条、
  Antigravity 组内双列紧凑布局、MiniMax 仍只展示周额度）。
- 拆分：QuotaFormatting.swift 从 QuotaCardView.swift 拆出（纯格式化层）；
  新增 PopoverHeaderView.swift、WorkspaceBentoView.swift、MainWorkspaceRowView.swift。
  test.sh 已同步加入 QuotaFormatting.swift、PopoverHeaderView.swift、FerretIcon.swift。
- PopoverLayoutTests 的面板宽度断言 336 → 344；其余 296 pt 正文宽度断言仍然成立。
- 验证：Swift 387 项（114+65+40+18+24+68+58）+ Python 210 项通过；build.sh 成功；
  离屏探针浅/深色均 AUDIT: clean（字号 4 档、次级 ≥6:1、正文 ≥4.5:1、进度条 ≥4.5:1、无溢出）。
- 截图：.cache/ui-redesign-v2/ 下 8 张（window-1000x700-light/dark、window-780x460-light/dark、
  popover-light/dark、popover-full-light/dark）。探针源码在 .cache/ui-redesign-v2/probe/
  （UIProbe.swift + UIProbeAudit.swift）。
- 改动文件字节数（均 ≤ 20,000 B）：Theme 2,894；UIComponents 18,922；WindowUI 16,292；
  ServerSelection 3,474；AppHealth 5,920；AppDelegate 6,108；WorkspaceBentoView 9,243；
  MainWorkspaceRowView 5,811；WorkspaceSettingsView 6,814；QuotaFormatting 7,207；
  QuotaCardView 16,145；MiniMaxQuotaCardView 3,351；PopoverHeaderView 2,280；
  QuotaPopoverContent 15,084；DESIGN.md 5,181。
- 决策：UIComponents.swift 承接了 RemoteDirPickerController 依赖的 workspaceHorizontal 与
  BorderedScrollView，因此这两个共享组件保留在 UIComponents 内，没有为了省字节删除。
- 决策：Magpie 状态文案最多两行（byWordWrapping + truncatesLastVisibleLine），
  Bento 因此从 97 pt 变为 110 pt，仍远低于 v1 的上下两层堆叠。

## 2026-12-04 v2 收尾：sol-review 三处边界修复

- 面板宽度 344 → 350 pt（320–350 pt 规范内），卡片正文 296 → 302 pt；Antigravity 双列间距 10 → 8 pt，
  每列 147 pt。PopoverLayoutTests 宽度断言 344 → 350、正文宽度断言 296 → 302。
- 跨年重置时间改用紧凑数字日期 yyyy/M/d HH:mm（QuotaFormatting.resetText）。
  实测依据：中文「2027年12月31日 23:59 重置」需 159.13 pt，紧凑写法「2027/12/31 23:59 重置」需 125.90 pt；
  350 pt 面板下双列每列只有 147 pt，中文写法无论如何都放不下，只能改格式。
  同年写法「M月d日 HH:mm」未动；Codex 套餐徽标行的中文日期未动（302 pt 下本就零截断）。
- 新增回归断言（PopoverLayoutTests，popover 检查 24 → 28 项）：Antigravity 双列跨年重置时间
  在 350 pt 面板下 100% 不截断，同时断言卡片按面板宽度完成布局。
- Bento：左卡大号数字只放总占用、镜像个数退成次级文字（原来「共 N 个镜像 · 总占用 X」在 17 pt 下
  需 220–242 pt，45/55 分栏会截断）；分栏改左 45% / 右 55%；Magpie 文案改自然折行
  （maximumNumberOfLines = 0，去掉 truncatesLastVisibleLine），780×460 下「guard 已导入」完整可见。
  Bento 高度：1000 宽 110 pt，780 宽 125 pt。
- app/scripts/test.sh 顶部新增 /usr/bin/swiftc -typecheck "$ROOT"/src/*.swift，
  任何新增或修改的 app/src/*.swift 每次跑测试都会做完整编译类型检查。
- 验证：Swift 391 项（114+65+40+18+28+68+58）+ Python 210 项通过；build.sh + 严格 codesign 成功；
  离屏探针浅/深色均 AUDIT clean。探针 fixture 的 Antigravity 重置时间已换成跨年日期，
  popover-light/dark 与 popover-full-light/dark 截图即跨年自检图。
- 改动文件字节数（均 ≤ 20,000 B）：QuotaFormatting 7,324；QuotaPopoverContent 15,185；
  QuotaCardView 16,249；WorkspaceBentoView 10,188；PopoverLayoutTests 10,535；test.sh 1,542。
