# Ferret

一个 macOS 小工具（名字取自雪貂：天生在隧道里穿行）：用 **launchd 常驻 SSH 反向隧道**，把远程服务器的模型网关（magpie `3425`）和出网代理（`58922`）转发回本机；并提供一个图形界面管理多台服务器、查看连接历史、监测远端代理分流。

## 菜单栏

点击 macOS 菜单栏中的双向箭头，可查看当前所选服务器的连接状态和最近一分钟的 SSH 流量。橙色为上传，蓝色为下载，每秒更新；曲线平滑连接实际采样点，断线或采样失败时留空。

菜单下方提供「启动 ChatGPT」「打开 Ferret」「随窗口隐藏 Dock 图标」和退出。「启动 ChatGPT」与主窗口按钮使用相同的代理启动方式。Dock 开关默认开启：关闭、最小化或隐藏主窗口后隐藏 Dock 图标，从菜单打开窗口时恢复。退出 Ferret 后，launchd 常驻隧道仍继续运行。

流量按本机视角统计，为模型与代理共用 SSH 连接的合计，排除本机回环连接；「本次监控累计」只累计应用实际观测到的增量，SSH 重连时保留。通过代理命令转接、无法采集外部连接字节数时，流量显示为不可用。

也可在应用菜单中选择「连接状态与流量」（⇧⌘T）展开菜单，「窗口」菜单支持最小化（⌘M）和关闭窗口（⌘W）。

## 组件

| 组件 | 说明 |
| --- | --- |
| `app/` | Swift + AppKit 图形界面（`Ferret.app`） |
| `scripts/resident.sh` | 管理每台服务器一个的 launchd 常驻隧道（`local.remotetunnel.tunnel-<host>`） |
| `scripts/tunnel-resident.sh` | 常驻 ssh 进程本体（断线重连） |
| `scripts/routing-report.sh` | 在远端生成"代理分流报告"（OpenAI 走隧道 / 其余直连） |

## 工作原理

```
[本机]                                  [远程服务器]
magpie 3425  ◀── RemoteForward 3425 ── 127.0.0.1:3425（模型网关 / MCP）
Clash 7897   ◀── RemoteForward 58922 ─ 127.0.0.1:58922（mihomo 的上游代理）
                              mihomo 7890（服务器本地规则代理）
                                ├ OpenAI/chatgpt 域名 → 58922 → 本机 Clash
                                └ 其余 → 服务器直连
```

常驻 ssh 由 launchd 的 `KeepAlive` 守护；服务器 sshd 建议开启
`ClientAliveInterval 15` / `ClientAliveCountMax 3`，这样断网后的旧会话会在约 45 秒内被回收、释放转发端口。

## 使用

### 1. 构建与安装

```bash
cd app
./scripts/build.sh      # 生成 build/Ferret.app
./scripts/install.sh    # 安装到 /Applications
```

### 2. 在界面里添加服务器

填：显示名、隧道 Host（本机 `~/.ssh/config` 里新建的别名）、探测 Host（登录服务器用的别名）、
以及 SSH 主机名 / 端口 / 用户名 / 私钥、两个远端端口和本机 magpie、Clash 端口。

「保存并重启」会：

1. 在 `~/.ssh/config` 写入带标记的 Host 段（`RemoteForward` 两条）；
2. 为目标 Host 创建/重启 launchd 常驻隧道。

### 3. 命令行管理（可选）

```bash
./scripts/resident.sh install my-tunnel   # 安装并启动
./scripts/resident.sh status  my-tunnel
./scripts/resident.sh stop    my-tunnel
./scripts/routing-report.sh   my-server   # 远端分流报告
```

### 4. 新服务器初始化（内置说明 + 依赖检查）

「服务器初始化说明」标签页内置一段可复制的任务说明（目标、步骤、验收、约束、回滚，STC 风格），
会自动带上当前服务器的探测 Host 与远端端口；点「复制给 agent」后可整段粘贴给任意 agent 去配置服务器。
「检查服务器依赖」会 ssh 到该服务器检查 codex / mihomo / network.env / 模型接口 / OpenAI / GitHub / base_url / sshd keepalive。

### 5. 日志与连接历史

界面上的启动/停止/切换/检测等操作会写入 `log/history.log`；界面可「查看历史」「清空历史」。

### 6. 对比和更新 Skills

在「同步」页核对本机和服务器的 Skills 路径，点击「对比 Skills…」。列表显示两端总数、各端独有项和内容不同的同名项。选中一项可看版本和增删改的文件，再从下拉菜单查看文字差异。没有写版本号的技能也会按文件内容比较。

选中本机独有或有差异的技能，可以安装或更新到当前服务器。更新前会核对对比结果，目标端旧版本会备份到 Skills 目录下的 `.cache/ferret-skill-updates/`。单项操作只处理选中的技能。对比使用两端的 Python 3 和现有 SSH 连接配置。

### 7. 同步模型

在「同步」页核对清单来源和目标路径，点击「同步模型」。Ferret 会刷新模型清单，保留同名模型在服务器上配置的自动审批路由，并补回本机清单缺少的审批模型条目。同步使用两端的 Python 3。

## 服务器端前置条件

- 能免密 SSH 登录，且 `~/.ssh/config` 有对应别名；
- 远程 `127.0.0.1:3425` 提供 magpie 网关（模型 `/v1`、MCP `/mcp`）；
- 远程 `127.0.0.1:58922` 是 mihomo 的上游，mihomo 监听 `127.0.0.1:7890` 并按域名分流；
- 建议 sshd 开启 `ClientAliveInterval`，避免旧会话占着转发端口。

## 许可

自用脚本，按需修改。

开发进度和验证记录见 [Ferret 交接记录](HANDOFF.md)。

仓库：https://github.com/baiseraku/ferret
