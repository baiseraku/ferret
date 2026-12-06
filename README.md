# Ferret

Ferret 是一个 macOS 工具，支持以下操作。

1. 管理远端工作区镜像（把远端目录同步到本机，供 Codex、Claude 等 Agent 使用）；
2. 添加、编辑、删除 SSH 服务器记录（直接填 `~/.ssh/config` 里的 `Host` 名即可）；
3. 展示本机网络代理是否通畅；
4. 在菜单栏面板查看 DeepSeek、Codex、Antigravity 和 MiniMax 的额度状态；
5. 提供悬浮文件预览 MCP（`ferret-preview`）、多对话分组隔离与一键标注导出 PNG 边栏。

界面瘦身之后，主窗口直接打开远端工作区；服务器只是工作区的绑定键，SSH 的 HostName、端口、用户名、密钥和跳板全部交给 OpenSSH 配置。

## 功能

### 服务器

- 添加或编辑时填写显示名和「SSH 别名或登录目标」（`probeHost`），校验规则与远端 CLI 的 `validate_host` 一致。
- 后台运行 `ssh -G <目标>` 预览 HostName、User、Port 和 IdentityFile；提供「打开 SSH 配置」与「刷新预览」。
- 已有镜像绑定某个登录目标时，编辑只允许改显示名，登录键锁定。
- 删除服务器只删除 Ferret 配置里的记录，不会修改 `~/.ssh/config`，不会动镜像、工作区或后台任务。
- SSH 检查使用后台参数化调用，外层 12 秒超时；切换服务器或编辑目标后，旧结果会被丢弃。

### 远端工作区

- 保留镜像根目录、按服务器筛选、新建远端镜像、打开目录、远端终端、刷新规则、清缓存和彻底删除。
- “Agent 集成管理”直接管理本机 Agent 的 Ferret MCP 与 Hook。默认仅对镜像项目生效，也可按 Agent 明确选择全局。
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
- 悬浮预览面板支持图片、PDF、安全无 JS 沙箱 HTML/Markdown/文本与 Quick Look，多对话自动分组隔离，并内置标注模式（`⌘E`，椭圆/矩形/箭头/画笔/可拖移缩放自动编号/文字），完成后自动导出压缩 PNG（长边 `≤ 1600 px`、`≤ 1.5 MB`）至右侧临时边栏供拖拽或右键复制给 Agent。

## 组件

| 组件 | 说明 |
| --- | --- |
| `app/` | Swift + AppKit 图形界面（`Ferret.app`） |
| `scripts/remote_mcp/` | 工作区 CLI、Agent 适配器、远端 MCP 服务、镜像绑定与缓存 |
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
