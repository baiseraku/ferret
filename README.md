# Ferret

Ferret 是一个 macOS 小工具，专注于三件事：

1. 管理远端工作区镜像（把远端目录同步到本机，供 Codex、Claude 等 Agent 使用）；
2. 添加、编辑、删除 SSH 服务器记录；
3. 展示本机网络代理是否通畅；
4. 在菜单栏面板查看 DeepSeek、Codex 和 Antigravity 的额度状态。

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
- 保留 Magpie 全局/项目范围与 MCP、Hook 注册操作。
- 服务器列表为空时默认展示全部镜像，并禁用「新建远端镜像」。

### 本机网络代理

- 侧栏底部显示状态点、摘要、模式和「刷新 / 设置」。
- 自动模式按 TUN、系统代理、手动代理的顺序识别来源；手动模式支持 `http`、`https`、`socks5h`。
- 结果包含模式、地址或接口、延迟、失败原因和检查时间；完整明细在提示中。
- 主窗口可见且非休眠时每 30 秒检查一次；隐藏、最小化或休眠时暂停。
- 菜单栏保留单色图标、SSH 状态、代理状态、刷新代理、打开 Ferret 和退出。

### 状态栏额度面板

- 左键菜单栏 Ferret 图标打开 336 pt 原生 `NSPopover`；右键弹出「刷新代理 / 打开主窗口 / 退出」。
- 面板顶部是刷新、打开主窗口、退出；下方两行显示当前服务器 SSH 和本机代理状态。
- 三张固定小卡片：DeepSeek 官方余额（多币种）、Codex 额度窗口（会话快照单独标注）、Antigravity 模型组额度。
- 打开时先显示内存或磁盘缓存，再后台执行 `python3 -B quota/cli.py read --stream`；刷新按钮强制重查。
- 状态、进度、重置倒计时和错误短句都在卡片内显示；面板可见时每分钟更新倒计时，关闭即停。

## 组件

| 组件 | 说明 |
| --- | --- |
| `app/` | Swift + AppKit 图形界面（`Ferret.app`） |
| `scripts/remote_mcp/` | 工作区 CLI、远端 MCP 服务、绑定与缓存实现 |
| `scripts/quota/` | 三路额度采集、缓存与 NDJSON 流式输出；随应用打包到 `Contents/Resources/quota/` |
| `scripts/remote_plugin/` | Magpie 插件与工作区 hook |

## 构建、测试与安装

```bash
cd app
./scripts/build.sh      # 生成干净暂存包 build/Ferret.app
./scripts/test.sh       # Swift 配置/SSH/代理测试 + Python 远端工作区测试
./scripts/install.sh    # 备份旧包后全包替换到 /Applications
```

构建与测试共同链接 `Cocoa` 和 `Network`。应用包包含图标、`remote_mcp/`、`remote_plugin/` 和 `quota/`。

## 配置

配置文件位于 `~/Library/Application Support/Ferret/config.json`。

- 兼容旧的 `servers`、`selected`、`workspaces`、`mirrorRoot`、`magpieScope`、端口和开关字段；代理设置是新增的 `proxyMode` / `proxyURL`。
- 空的 `servers: []` 是合法状态；旧版单服务器配置只在缺少 `servers` 时尝试迁移。
- 首次成功修改前会保留一次 `config.json.bak`。
- 配置文件损坏时应用会明确报错并暂停保存，不会覆盖原文件。
- 应用打开时不会回写配置。

Ferret 从不写 `~/.ssh/config`。旧版本可能安装过 `local.ferret.tunnel-*` LaunchAgent 或 `ferret-resident`；升级不会自动停止它们，需要时请按任务标签单独核对和下线。

## 服务器端前置条件

- 本机 OpenSSH 能免密登录，`~/.ssh/config` 里有对应别名或可直接使用 `user@host`；
- 远端工作区目录可读写；
- 需要 Magpie 集成时，服务器上已安装对应 CLI。

## 许可

自用脚本，按需修改。开发进度见 [HANDOFF.md](HANDOFF.md)。
