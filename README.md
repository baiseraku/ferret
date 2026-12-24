# Ferret

Ferret 是一个 macOS 工具，支持以下操作。

1. 管理远端工作区镜像（把远端目录同步到本机，供 Codex、Claude 等 Agent 使用）；
2. 添加、编辑、删除 SSH 服务器记录（直接填 `~/.ssh/config` 里的 `Host` 名即可）；
3. 展示本机网络代理是否通畅；
4. 在菜单栏面板查看 DeepSeek、Codex、Antigravity 和 MiniMax 的额度状态；
5. 在「Agent 协作」切换原生、桌面端、Herdr 或 T3Code（共享 Codex 登录），使用 Codex 主会话预建 Codex 对话、派发任务和让同项目 helper 互发消息。Herdr 和桌面端均支持主 Agent 与直属 helpers 共用 5 KB 进度留言板，可在「时间线」旁切换到「共享信息板」查看，见[使用说明](docs/FERRET_GUIDE.md#6-agent-协作)。
6. 提供悬浮文件预览 MCP（`ferret-preview`）、多对话分组隔离与一键标注导出 PNG 边栏。

界面瘦身之后，主窗口直接打开远端工作区；服务器只是工作区的绑定键，SSH 的 HostName、端口、用户名、密钥和跳板全部交给 OpenSSH 配置。

## 新电脑上的 Agent 设置

1. 打开「设置 → 技能库」，点「安装缺失项」。批量安装只补齐本机管理。文件预览由「设置 → Agent 集成 → 文件预览」总开关管理。打开时为已安装的 Agent 注册预览 MCP 并安装共享的 `ferret-preview` 技能，关闭时一起移除，重开 Agent 会话生效。发现同名技能有本地修改时保留原配置。协作技能和 MCP 随「Agent 协作」顶部模式切换，桌面子代理技能只安装到 Codex 配置目录，通用技能目录为 `~/.agents/skills`。远程工作区技能仅在镜像内生效。新建镜像时自动安装到镜像的 `.agents/skills/ferret-remote/SKILL.md`，已有镜像可通过「刷新规则」同步。已有全局副本可在技能库中单独移除。Herdr 另需 hc 和可用模板，技能库不会改写外部模板。
2. 在「Agent 集成」给可信客户端单独打开「本机管理」。它是全局 stdio 服务 `ferret-manage`，与远程工作区、预览和子代理分别注册。重开 Agent 会话。未读取通用目录的客户端需按其技能发现规则导入。
3. 其他支持 stdio 的客户端可使用 `/usr/bin/python3 -u /Applications/Ferret.app/Contents/Resources/manage_mcp/server.py`。账号和额度查询可独立运行。列出服务器、创建镜像与切号需要启动 Ferret。
4. 更新或移除单项技能前，应用会将原目录移到 `~/Library/Application Support/Ferret/SkillBackups/`。内容不同可能来自本地修改。批量安装只补缺，路径冲突时跳过。

工具参数见[管理技能](docs/skills/ferret-manage/SKILL.md)。切换账号可能重启 Codex 和受管终端。切号和创建镜像会返回任务 ID，用 `ferret_job` 查询完成情况，最近 32 个任务只保存在当前应用进程内。管理接口仅允许已保存服务器和 read-only、workspace-write 两种模式。两者均禁止启动远端命令和终止后台任务。workspace-write 限制文件写入路径，不限制读取范围。仅在图形界面明确选择 full-access 后才能按远端账号权限运行命令。

## 功能

### 服务器

- 添加或编辑时填写显示名和「SSH 别名或登录目标」（`probeHost`），校验规则与远端 CLI 的 `validate_host` 一致。
- 后台运行 `ssh -G <目标>` 预览 HostName、User、Port 和 IdentityFile；提供「打开 SSH 配置」与「刷新预览」。
- 已有镜像绑定某个登录目标时，编辑只允许改显示名，登录键锁定。
- 删除服务器只删除 Ferret 配置里的记录，不会修改 `~/.ssh/config`，不会动镜像、工作区或后台任务。
- SSH 检查使用后台参数化调用，外层 12 秒超时；切换服务器或编辑目标后，旧结果会被丢弃。

### 远端工作区

- 保留镜像根目录、按服务器筛选、新建远端镜像、打开目录、远端终端、刷新规则、清缓存和彻底删除。
- 侧边栏「设置」统一管理本机 Agent 的 Ferret MCP 与 Hook。默认仅对镜像项目生效，也可按 Agent 明确选择全局。
- Antigravity、Codex、MiniMax Code 和 ZCode 支持项目级配置。DSH 原生后端仅支持全局 MCP。界面按实际能力显示可选范围。
- “同步镜像”重试项目配置。发现旧集成时，可从同一面板解绑旧 Magpie 注册。
- 服务器列表为空时默认展示全部镜像，并禁用「新建远端镜像」。

### 本机网络代理

- 侧栏底部显示状态点、摘要、模式和「刷新 / 设置」。
- 自动模式按 TUN、系统代理、手动代理的顺序识别来源；手动模式支持 `http`、`https`、`socks5h`。
- 结果包含模式、地址或接口、延迟、失败原因和检查时间；完整明细在提示中。
- 主窗口可见且非休眠时每 30 秒检查一次；隐藏、最小化或休眠时暂停。
- 菜单栏保留单色图标、SSH 状态、代理状态、刷新代理、打开 Ferret 和退出。

### 状态栏额度面板与文件预览

- 左键菜单栏 Ferret 图标打开 350 pt 原生 `NSPopover`；右键弹出「打开文件预览 / 刷新代理 / 打开主窗口 / 随窗口隐藏 Dock 图标 / 退出」。
- 存在预览文件时菜单栏雪貂切换为 8 帧轻量动态图标（遵循系统减弱动态效果与休眠暂停）；点击图标时播放一次完整动画。
- 面板顶部是刷新、打开主窗口、退出；下方两行显示当前服务器 SSH 和本机代理状态。
- 四张额度卡显示 DeepSeek 官方余额、Codex 额度窗口、Antigravity 模型组额度和 MiniMax 周额度，带当前周期时间进度参考线。
- Codex 任一额度窗口低于 10% 时，菜单栏会提示切号。桌面端和受管 CLI 共用切换按钮，桌面任务由 Codex 自行管理，详见[切换说明](docs/FERRET_GUIDE.md#菜单栏切换账号)。
- 滚动到底部可查看本地 Qwen4 服务、权重加载状态、显存和上次生成速度。面板打开时每 15 秒查询一次，顶部刷新也会查询。待命表示服务仍在运行，可直接接收请求。停止会中断生成并释放模型显存。
- 控制配置位于 `~/Library/Application Support/Ferret/qwen-control.json`（权限 600）。JSON 字段 `url` 填控制接口根地址，`token` 填控制令牌。当前 HTTP 转发会明文传输令牌，支持改为 HTTPS 地址。
- 悬浮预览面板支持图片、PDF、安全无 JS 沙箱 HTML/Markdown/文本与 Quick Look，多对话自动分组隔离，并内置标注模式（`⌘E`，椭圆/矩形/箭头/画笔/可拖移缩放自动编号/文字），完成后自动导出压缩 PNG（长边 `≤ 1600 px`、`≤ 1.5 MB`）至右侧临时边栏供拖拽或右键复制给 Agent。

### 本机只读额度 API

Ferret 启动时立即采集一次额度，之后每 60 秒自动采集，关闭主窗口后继续运行。系统休眠时暂停，唤醒、手动刷新或切号后立即采集并重新计时。各卡的有效期为 60 秒。

所有协作模式都提供 HTTP over Unix socket。只允许能访问该套接字的当前 macOS 用户进程读取，目录权限为 0700，套接字权限为 0600。无需 MCP 或服务商密钥，不监听 TCP 端口。

```sh
socket="$HOME/Library/Application Support/Ferret/quota/read.sock"
curl --unix-socket "$socket" http://localhost/v1/quotas
curl --unix-socket "$socket" http://localhost/v1/quotas/codex
```

支持 `deepseek`、`codex`、`agy`、`minimax`。仅支持 GET。未知路径返回 404，缓存缺失或整体格式错误返回 503。Ferret 退出后也可用命令行读取同一份快照，去掉 `--provider codex` 即返回全部。

```sh
/usr/bin/python3 -I -B /Applications/Ferret.app/Contents/Resources/quota/reader.py --provider codex
```

- 两种接口均返回 JSON，顶层包含 `version`（当前为 1）、`generatedAt` 和 `cards` 数组。单项查询也保留数组。命令行失败时输出错误 JSON 并以非零状态退出。
- 每张卡包含 `id`、`title`、`plan`、`status`、`errorCode`、`sampledAt`、`checkedAt`、`expired`、`balances`、`windows`。所有时间均为 UTC。仅当 `status` 为 `fresh` 且 `expired` 为 false 才在缓存有效期内。其他状态包括 `stale`、`error` 和 `unavailable`。
- 余额用 `currency` 和十进制字符串 `total` 表示。额度窗口用 `groupId` 和 `id` 联合区分。百分比 `remainingPercent`、`usedPercent` 范围为 0 到 100。可用时还会返回 `resetsAt`、`remainingCount`、`totalCount`。null 表示未知。
- 读取接口本身只返回最近保存的菜单栏数据，不额外联网，也不枚举账号库。切号后请等待新一轮采集完成。需要每个 Codex 账号的实时查询时使用管理 MCP。

## 组件

| 组件 | 说明 |
| --- | --- |
| `app/` | Swift + AppKit 图形界面（`Ferret.app`） |
| `scripts/remote_mcp/` | 工作区 CLI、Agent 适配器、远端 MCP 服务、镜像绑定与缓存 |
| `scripts/codex_mcp/` | 独立的桌面协作 MCP、会话记录与项目消息 |
| `scripts/preview_mcp/` | 文件预览 MCP 服务（`preview_show` / `preview_list` / `preview_close`） |
| `scripts/quota/` | 额度采集、缓存与 NDJSON 流式输出 |
| `scripts/remote_plugin/` | 工作区 Hook 入口及客户端协议 |
| [Ferret 内置参考手册](docs/FERRET_GUIDE.md) | 服务器配置与免密约定、预览 MCP、标注工具与清理规则 |
| [Agent 适配器开发文档](docs/AGENT_ADAPTERS.md) | 原生配置路径、CLI 契约、迁移规则及接入方法 |

## 构建、测试与安装

```bash
cd app
./scripts/build.sh      # 生成干净暂存包 build/Ferret.app
./scripts/test.sh       # Swift 配置/SSH/代理测试 + Python 远端工作区测试
./scripts/install.sh    # 备份旧包后全包替换到 /Applications
```

构建与测试使用 macOS 13.0 部署目标和 `-warnings-as-errors`。应用包包含 Agent 适配器、Hook、额度采集和开发文档。测试用临时 HOME。浅深色离屏预览可通过 `/bin/bash app/tests/capture-liquid-glass.sh --offscreen` 生成。

## 配置

配置文件位于 `~/Library/Application Support/Ferret/config.json`。

- `agentScope` 默认是 `project`。`agentIntegrations` 按 Agent ID 保存开关和范围。合法的旧 `magpieScope` 作为偏好读入，下次保存迁移。
- 保留已有工作区、服务器、端口和代理配置的兼容读取。
- 空的 `servers: []` 是合法状态；旧版单服务器配置只在缺少 `servers` 时尝试迁移。
- 首次成功修改前会保留一次 `config.json.bak`。
- 配置文件损坏时应用会明确报错并暂停保存，不会覆盖原文件。
- 应用打开时不会回写配置。

Ferret 从不写 `~/.ssh/config`。旧版本可能安装过 `local.ferret.tunnel-*` LaunchAgent 或 `ferret-resident`；升级不会自动停止它们，需要时请按任务标签单独核对和下线。

## 服务器端前置条件

- 本机 OpenSSH 能免密登录，`~/.ssh/config` 里有对应别名或可直接使用 `user@host`；
- 远端工作区目录可读写；
- 需要 Agent 集成时，在打开镜像的本机安装对应 Agent，按 Agent 的要求审核项目和 Hook。

## 许可

自用脚本，按需修改。开发进度见 [HANDOFF.md](HANDOFF.md)。
