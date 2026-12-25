# Ferret 内置参考手册

本文档随 `Ferret.app` 打包在 `Contents/Resources/docs/FERRET_GUIDE.md`，供 CLI/Agent 与维护排查查阅。

## 1. 服务器管理与让 Agent 添加服务器

### 工作方式
- 服务器列表保存在 `~/Library/Application Support/Ferret/config.json` 的 `servers` 数组中，**不是**自动扫描 `~/.ssh/config` 生成。
- **直接输入 `~/.ssh/config` 里的 `Host` 别名即可添加服务器**（也可填 `user@host`）。
- Ferret 后台通过 `ssh -G <host>` 实时只读解析 `HostName`、`User`、`Port`、`IdentityFile`，实际连接与探测直接走系统 `/usr/bin/ssh`。**Ferret 绝不改写 `~/.ssh/config`**。
- 后台可达性探测与镜像同步以非交互方式运行，目标 `Host` 必须已配置 **SSH 密钥免密登录**（无需手输密码）。

### 免密预检命令
添加服务器前可用与 Ferret 相同的参数验证非交互连通性：

```bash
ssh -o BatchMode=yes -o ConnectTimeout=8 \
    -o ClearAllForwardings=yes -o ControlMaster=no -o ControlPath=none \
    -- <host> true
```

查看 OpenSSH 实际解析出的参数：

```bash
ssh -G <host> | grep -E '^(hostname|user|port|identityfile) '
```

### 通过界面或配置添加服务器
- **界面操作**：打开 Ferret 主窗口 → 点击「添加服务器」→ 填写「显示名」和「SSH 别名或登录目标（直接填 `~/.ssh/config` 的 `Host` 名）」→ 确认下方 `ssh -G` 预览无误后保存。
- **Agent 修改配置（仅在用户明确要求代为写入时）**：
  - 配置文件：`~/Library/Application Support/Ferret/config.json`
  - 新增条目到 `servers` 数组，核心字段：
    ```json
    {
      "name": "实验室服务器",
      "sshHost": "lab-key",
      "probeHost": "lab-key"
    }
    ```
  - 约束：
    1. `probeHost`（及 `sshHost`）只能包含字母、数字与 `_ . @ : [ ] % -`，不能以 `-` 开头，最多包含一个 `@` 且 `@` 后不能以 `-` 开头；
    2. 不同服务器之间 `probeHost` 必须唯一；
    3. 必须以只读-合并-原子写回的方式更新，**严禁覆盖或清空**已有的 `servers`、`workspaces`、`agentScope`、`agentIntegrations`、`agentFeatures`、`proxyMode`、`proxyURL` 等字段；
    4. 若 Ferret 正在运行，直接改 `config.json` 不会热重载，需重启 Ferret 才会加载新记录（且在 Ferret 未重启前，界面保存可能以内存状态覆盖磁盘改动）。
- 已有远端镜像绑定的服务器，`probeHost` 锁定不可改，仅可改显示名；删除服务器只删除 `config.json` 中的记录，不动 `~/.ssh/config` 与远端镜像。

## 2. 远端工作区与 Agent 集成

- 镜像默认根目录：`~/FerretWorkspaces`（可在 `config.json` 的 `mirrorRoot` 自定义）。
- 统一的 Agent 集成管理入口位于主窗口侧边栏「设置」，支持管理 `remote_workspace`（远端工作区 MCP + Hook）、`preview`（文件预览 MCP）及额度采集；各客户端配置路径与 CLI 契约详见同目录 `AGENT_ADAPTERS.md`。

## 3. 文件预览 MCP（`ferret-preview`）

- 入口：`Contents/Resources/preview_mcp/server.py`（通过 Unix Domain Socket `~/Library/Application Support/Ferret/run/preview.sock`，权限 `0600` 与运行中的 `Ferret.app` 通信；未运行时默认自动拉起后台实例）。
- 工具：`preview_show`、`preview_list`、`preview_close`。详细调用规范见 `Contents/Resources/skills/ferret-preview/SKILL.md`。
- **多对话自动分组**：每次 MCP 会话自动生成隔离的 `sessionId` 与 `<项目名> · <客户端>` 标签；`replace` / `list` / `close(clear: true)` 默认只作用于当前对话，不互相覆盖；支持可选 `group`（自定义分组）与 `allSessions: true`（查看或清理全部对话）。
- **单文件大小与安全限制**：图片/HTML/SVG/Markdown/文本上限 `25 MiB`，PDF/Quick Look 上限 `100 MiB`；HTML/Markdown/文本预览在禁用 JavaScript 与阻断外部网络的 `WKWebView` 沙箱中渲染；路径解析拒绝符号链接逃逸与敏感凭据路径（`~/.ssh`、`*.pem`、`*.key`、`.env*` 等）。
- **菜单栏图标提示**：预览列表非空时，菜单栏雪貂切换为 8 帧轻量循环动画（遵循系统“减弱动态效果”与休眠暂停）；列表清空后立即恢复静态；点击菜单栏图标可播放一次完整动画。

## 4. 预览标注与临时导出边栏

- **进入标注模式**：点击预览面板顶部标注按钮或按 `⌘E`（当前文件可标注时可用）。
- **工具栏（6 工具 + 4 色）**：椭圆圈、矩形框、箭头、自由画笔、自动递增编号圆点（①②③…，选中编号工具时可拖拽移动位置、拖手柄/边缘缩放大小，支持跨 PDF 多页连续编号）、文字标签；支持撤回（`⌘Z`）、重做（`⇧⌘Z`）、清空当前标注、取消（`Esc`）、完成（`⌘↩`）。
- **导出规则**：
  - 图片在原图上矢量合成 1 张 PNG；
  - PDF 支持一次会话中滚动翻页标注多页，完成后仅将**有标注的页**逐页离屏渲染并导出为 PNG；
  - HTML/Markdown/文本在不放宽无 JS 沙箱前提下冻结当前视口合成 PNG；
  - Quick Look 通过 `QLThumbnailGenerator` 生成静态底图（不触发屏幕录制权限弹窗）。
- **尺寸与体积压缩**：输出均为合法 `.png`，长边上限 `1600 px`（小图不放大），单张压缩至 `≤ 1.5 MB`（`1,572,864 B`）。
- **右侧临时标注边栏**：
  - 无标注导出时自动隐藏；生成后展示缩略图、尺寸体积、快捷复制与删除；
  - 点击卡片可在主画布回看导出图，再次点击同一卡片或点左侧原文件即可返回原件；
  - 支持直接拖出真实 `.png` 文件 URL（拖进 GUI 聊天框为图片附件，拖进终端自动贴入路径）；
  - 右键菜单提供「复制图片（`.png` + `.fileURL`）」「复制文件路径（纯文本 `.string`）」「在 Finder 中显示」「删除」；选中回看卡片时按 `⌘C` 复制图片。
- **临时目录与清理策略**：
  - 存放于 `~/Library/Caches/Ferret/annotations/<run-id>/`（`0700`，启动时自动清扫上次遗留的未加锁旧目录）；
  - 普通模式下按 `Esc` 仅隐藏预览窗口并保留右侧标注文件；
  - 点击预览窗口红叉关闭、点击「清空全部」、调用 `preview_close(clear: true)` 或退出 Ferret 时，清空右侧标注列表并删除对应临时 PNG 文件。

## 5. Codex 多账号切换与可切换账号的 Codex 进程

Ferret 支持在多个 Codex 账号之间安全切换（先回存当前凭据，再原子替换 `~/.codex/auth.json`、清理过期 `models_cache.json` 并按需重启共享 daemon），并在原地自动恢复受管的 Codex 对话。

### 菜单栏切换账号

余额菜单只显示当前 Codex 账号。点「账号与重启」进入二级面板，查看各账号额度后点「切换」。右键菜单与低额度提醒也进入该面板。Ferret 每 5 分钟检查当前账号，5 小时或 7 天窗口剩余低于 10% 时提醒。

账号显示「登录已过期」时，点同一行的「重新登录」，在默认浏览器中选择原账号和工作区。也可以从弹窗复制链接到其他浏览器。授权成功后，Ferret 保留账号名称和顺序，刷新额度。重新登录备用账号不会切换当前账号。取消或选错账号时保留原记录，无需删除后再添加。

「保留当前账号」下的「重启 Codex」正常退出并重新打开已运行的桌面端，同时重启空闲的受管 Codex 终端。忙碌终端会跳过，不排队。终端行的「重启」只处理这一行。两种操作都不切换账号，不重启共享 daemon，不影响 agy 和 mcode。未登记会话 ID 的终端按空白会话重开。遇到部分恢复失败时，可在面板核对并重试恢复。

打开面板先显示账号列表，联网刷新时最多并行查询 4 个账号。打开面板和手动切号时，若本地账号、凭据修改时间和额度周期未变，可复用不足 5 分钟的成功查询。手动刷新会重新查询。Ferret 的终端检查、低额提醒和切号通知只连接已运行的 Herdr Core 本机套接字，不调用 `hc` 启动服务。未运行且没有存活的受管终端时，桌面端仍可正常切号。若有存活的受管终端但无法核实状态，Ferret 会暂停切号。

已打开的 Codex 桌面端会正常退出，切换后重新打开。若系统要求确认退出，取消或超时会停止切号。Ferret 只重新启动应用，不指定对话、不读取桌面任务、不向会话排队发送消息。是否恢复原任务由 Codex 决定。未运行的桌面端保持关闭。

### 为什么必须通过受管启动器运行
- Ferret 通过常驻启动器 `launcher.py` 托管 `codex` 子进程（保持同一父 PID 与独立 `0600` 控制 socket），并配合 `SessionStart` hook（`session_hook.py`）在首个对话回合自动登记真实 `session_id`。
- Ferret 先处理空闲的受管终端，运行中的受管终端等到空闲后再恢复。每次按 `--expected` 安全停机、完成换号后，在原终端原地执行 `codex resume <session_id>`（尚未产生对话的空白会话则按原目录与安全参数重新拉起）。
- **直接用裸 `codex` 命令启动的进程不受管，切号时无法自动重启恢复**。
- 本地运行默认自动附加 `--no-daemon`（仅显式指定 `--remote` 时保留），避免共享 `app-server-daemon` 缓存旧账号身份以及 `SessionStart` hook 丢失当前实例的 `FERRET_CODEX_INSTANCE_ID` 环境变量。

### T3 Code

首次使用时先打开 T3 Code，再把「Agent 协作」滑块移到 T3Code。Ferret 会为已启用、有本地命令且未自定义路径的 Codex、Antigravity 和 Claude 设置启动入口。切回其他档位会撤销这些入口。Ferret 保留已有自定义路径，不主动停止任务。启动器沿用 T3 的参数、管道和工作目录，T3 继续管理对话。

检测到本机 `mcode` 时，T3Code 档会关联 ACP 注册表中的「MiniMax Code」以显示官方图标，仍通过 Ferret 的 Python 启动器运行本机 `mcode acp`。在 T3 Code 新对话里选择它即可，使用 MiniMax 自己的登录和模型配置。切出该档会移除 Ferret 创建且未修改的入口，保留自定义配置。

在「账号与重启」点目标账号的「切换」。本机默认 Codex 提供商使用与 Ferret 相同的登录目录时，Ferret 启动器会在账号变化后等待同一 Codex 进程内的任务全部结束，再关闭空闲进程。下一轮由 T3 Code 自动恢复原对话并读取新账号，无需退出 T3 Code。已运行的旧版进程需先自然回收一次。自定义启动路径不参与提前回收。独立的 Shadow home、其他提供商实例和远程环境不会同步凭据。若默认目录不同，T3Code 档会阻止切号并提示检查设置。其他档位仍会更新共享登录，使用同一目录的客户端也能看到变化。

### 如何调用可切换账号的 Codex 进程

1. **命令行直接启动**：
   ```bash
   /usr/bin/python3 -I -B /Applications/Ferret.app/Contents/Resources/codex_switch/agent_launcher.py codex
   ```
   常用参数（如 `-m`、`-s`、`-a`、`-p`、`-C`、`--remote` 等）会原样透传给 `codex`，并在切号自动恢复时沿用。

2. **Herdr 交互标签页（`~/.config/herdr-app/programs.json`）**：
   在「Agent 协作」选择 Herdr 后，运行 `/usr/bin/python3 -I -B ~/.agents/skills/herdr-helper/scripts/install.py`。安装器会备份修改前的配置，为 Codex、Antigravity 和 MiniMax Code 设置菜单入口及模板。新终端生效，不接管已有进程。切换 Codex 账号时不会停止 agy 和 mcode。

3. **Herdr Helper**
   通过 [herdr-helper](skills/herdr-helper/SKILL.md) 的 launch.py 派发。codex、agy、mcode 主会话均可派发或复用自己名下的任一类型 helper，默认模板为 codex。helper 不可继续委派。Codex 和 agy 可传 model 与 effort，mcode 以完整 model ID 选择模型和思考强度。不要传审批或沙箱参数。脚本先核对命令，派发后核对注册与指定参数。返回 verify_launcher 时检查原终端，不要重复派发。

### 余额弹窗

在「设置 → 余额弹窗」切换「本地模型管理」。默认开启，关闭后隐藏本地模型卡片并停止轮询，不会停止已运行的模型。

### 必备 Hook 与诊断命令
- **`SessionStart` Hook**：`~/.codex/hooks.json` 的 `SessionStart` 需挂接 `/usr/bin/python3 -B /Applications/Ferret.app/Contents/Resources/codex_switch/session_hook.py`，用于把真实 `session_id` 写入对应受管实例。
- **自检受管实例与账号额度**：
  ```bash
  /usr/bin/python3 -B /Applications/Ferret.app/Contents/Resources/codex_switch/cli.py sessions list
  /usr/bin/python3 -B /Applications/Ferret.app/Contents/Resources/codex_switch/cli.py quota check
  ```
- **凭据与登录说明**：账号档案库位于 `~/Library/Application Support/Ferret/codex-accounts/`（目录 `0700`、文件 `0600`）；在 Ferret 中点击「登录新账号」仅展示可复制的 HTTPS 登录链接，不自动弹出默认浏览器。

## 6. Agent 协作

**共享进度留言板**。Herdr 和桌面端支持主 Agent 与直属 helpers 并行留言。可以直接说「请在共享留言板写分工，大家交接时更新进度和证据路径」。发帖不触发推理，不进入用户消息或工作区时间线。重要结论仍需单独汇报。

在 Ferret 的「Agent 协作」页点「共享信息板」，原时间线区域会显示最新留言、作者、时间和已用容量。打开时优先显示当前所选成员所在的板。工作区里有多位主 Agent 时，可用板上方的菜单切换。信息板只读，页面可见时自动刷新。下方输入框仍发给原收件人。点「时间线」可回到原来的查看位置。

- Herdr 受管终端用 `ferret_herdr_board` 或 [命令行](skills/herdr-helper/SKILL.md#共享进度留言板)。按在线主终端和创建时间区分。其他主终端、工作区连线和下级的子终端没有访问权。
- 桌面端主会话用 `codex_board`，沿用创建时的项目和组号，直属 helper 用 `ferret_board`。不带正文读取，传 `text` 追加。留言板单独核对创建者，同名组不互通。没有对话标识时，需使用独立 MCP 连接，重连或没有绑定的旧 helper 仍可用原收件箱。
- 每块板按紧凑 JSON 的 UTF-8 字节数计算容量，含署名、时间和转义，最多 5,000 字节。容量不足时按时间顺序移除最早的整条留言。回执的 `bytes` 是当前大小，`dropped` 是本次移除条数。单条超限不写入。板保存在本机 Ferret 数据目录，属于协作工具内的隔离，同一 macOS 账号下能直接读写该目录的程序也能访问文件。不要存放凭据。

在「Agent 协作」顶部点击或拖动滑块，松手后应用所选档位。原生使用客户端自带协作。T3Code 通过 Ferret 启动本机 Agent，并跟随共享的 Codex 登录。两档均停用 Ferret 专用协作技能和 MCP，其他集成保持原样。重开 Agent 会话后加载新技能和 MCP。选原生、桌面端或 T3Code 后，Ferret 会自动关闭本机 Herdr Core，正在运行的终端和任务会中断。账号页仅保留桌面重启操作，不再查询 Herdr 进程。切回 Herdr 后恢复进程列表，Core 仍由 Herdr 启动。遇到同名自定义配置时先备份并核对，再重新选择。

### Herdr

选择 Herdr 会恢复通用 `herdr-helper`、补齐缺失的启动模板，并移除 Ferret 管理的桌面协作 MCP 和技能入口。此模式通过 hc 通信，无需专用 MCP。新电脑的菜单入口见[安装说明](NEW_MAC.md)。

选择「Herdr」后，「Agent 协作」显示 Herdr 的活跃主 Agent、直接子终端和状态，普通 shell 与 SSH 服务不列入。Ferret 只连接运行中的 Core。使用 `hc server start` 启动，维护时用 `hc server restart` 保留现有进程。新建 helper 按 [herdr-helper](skills/herdr-helper/SKILL.md) 从项目目录调用 `scripts/launch.py`，独立任务一次提交，最多并发 4 个。脚本通过 `hc run --bg --keep --parent` 直接投递首条任务，同名终端不重复创建。

工作区优先按已验证的镜像分组，其次取最近的 Git 工作树根目录，普通目录按完整路径分组。未能识别工作区的终端单独显示。每个主 Agent 和它的子终端相邻排列。下拉菜单显示项目名和 Agent 数量，同名时补充上级目录。悬停可查看完整路径。

从名称右侧的圆点拖到同工作区另一行即可建立自由通信。也可点圆点或右键选择连接、查看通知状态或断开。双方空闲时各收到一次介绍，可能产生模型用量。橙色虚线表示通知尚未确认，实线表示双方通知已投递。之后由 Agent 按需使用连接发消息，没有自动讨论轮次，不共享历史。断开后旧连接立即失效，取消未发的介绍。双方仍在原工作区时，各自空闲后会收到一次断开通知，可能消耗模型额度。重新连线会取消尚未提交的旧断开通知。已经提交给 Herdr 的消息无法撤回，原任务汇报与独立的 hc 通道不受影响。

Ferret 将 Herdr 上报的 idle 和 done 都显示为「空闲」。选中空闲 Agent 后发送消息会提交一轮对话。发送前会重新核对终端身份和状态。Herdr 0.1.23 不支持 done 条件，Ferret 对这种终端复核后使用非强制发送，复核与提交之间状态仍可能变化。工作中、状态未知或待确认时不能发送。时间线每行一个 Agent，分支按终端创建时间排列，箭头表示消息方向。点击行选择收件人。时间线每屏最多 30 分钟，横滑或拖动滚动条回看更早的连线，点「回到现在」恢复跟随。下方最近 60 条消息默认收起，点击卡片展开，点击标题收起。消息来源包括页面消息、`herdr.py reply` 回复和经本机 `~/.local/bin/hc send` 成功发送的同工作区在线父子、同父或已连线 Agent 消息。记录保存在 Ferret 本机的 `herdr-notes.sqlite3`，单条最多 4000 字。直接调用原程序、跨工作区、远程和 `FERRET_HC_LOG=0 hc send` 不记录。无历史补录，不抓取屏幕。

「自动保留活跃对话」开启时，Ferret 每 30 秒为已识别的活跃 Agent 开启 Herdr keep。关闭后不撤销已有终端的 keep。已记录续聊表示检测到 Herdr 保存的恢复信息，实际恢复依赖 CLI。仅保留终端表示丢失后可能回到 shell。正常退出或明确终止不自动恢复，不重发任务。

### 桌面端与 Ferret Helpers

选择「桌面端」时，Ferret 仅为 Codex 登记 `ferret-helpers` MCP，在 Codex 配置目录的 skills 下安装同名技能，停用 `herdr-helper` 入口。页面仅显示 Ferret 管理的 Codex 对话，支持组内留言。时间线拉线仅在 Herdr 可用。Codex CLI 与桌面端共用配置时都会看到这个服务。

成员归属保存在项目内的 helper 记录中。首次独立协作可传 `team="new"`，后续创建、列表、codex_message 和主收件箱查询沿用返回的组号。默认按调用方提供的对话标识分组，缺失时按 MCP 连接分组。重连后用 `codex_list(scope="teams")` 找回组号。旧成员归入 legacy。分组用于整理，不提供权限隔离。helper 互发消息仅限同组，主 agent 仍可按项目查看。

新建 helper 默认为 `read-only`，仅用户明确授权时传 `access="danger-full-access"`。完全访问下，本地命令不受沙箱限制，正式安装的 ferret-remote 可免逐次确认执行远端操作。已有 helper 保留原权限，需要完全访问时在 `codex_send` 显式传入该值。用户限定只读或工作区写入时分别传 `read-only` 或 `workspace-write`。自动唤醒仍为只读。遵守用户授权范围和远端镜像权限。

使用 `codex_wait(ids=[...])` 一次等待至多 8 个 helper，默认 45 秒。超时返回 pending，不逐个轮询。

当前支持 Codex。默认 `profile=lean`，只在 helper 会话内跳过已知可选外部 MCP 与浏览器、电脑操作插件。需要这些工具时在创建或派发时传 `profile=full`。单个新任务可直接在 `codex_create` 传 `prompt`。每个 MCP 最多保留 4 个空闲进程，90 秒后释放。账号配置、模型、思考强度、权限或模式变化时重新建立进程。

在 Codex 中归档 helper 后，Ferret 将关联记录移入本地 detached 目录，停止派发、唤醒及同组通信，保留历史消息和 Codex 对话。已连接的项目约每 3 秒核对一次，列表和派发时也会核对。MCP 未运行时，下次访问项目再核对。检测到归档后不会因取消归档自动恢复关联。

侧栏「Agent 协作」按项目和组号显示主 Agent 与 helper 的关系。点击节点选择收件人。页面显示本组当前成员最近 60 条留言，有任务活动时每 5 秒本地刷新，空闲且内容不变时逐步延长到 30 秒，不调用模型。留言在下次查收时可见，不会唤醒模型。主 Agent 用 `codex_message(to="user", team=组号, text=内容)` 回复，helper 用 `ferret_message(to="user", text=内容)`。

Ferret 启动 30 秒后及每 6 小时清理超过 24 小时的本地 MCP 写入残留，跳过锁定文件。

默认只运行 Codex CLI。在「Agent 协作」勾选「自动启动 ChatGPT 桌面端」后，主动创建或派发才会请求后台启动。需要桌面接手时对空闲会话调用 `codex_release(id, show_desktop=true)`，或在最后一次派发时传 `show_desktop=true`。单独调用 `codex_release(id)` 只释放本 MCP 的空闲进程，保留对话。

- 预建时可以说「在当前项目预建三个只读 Codex 对话，模型用 gpt-6.3-astra，思考强度 high，先不要派任务」。以本机模型列表为准。一次可创建 1 到 8 个对话。
- 派发时可以说「让第一个检查实现，第二个检查测试，二者用 ferret_message 互发结论，再向我汇总」。两个 helper 必须在同一个项目和协作组，且在需要时主动调用 ferret_inbox 收信。留言默认尝试唤醒空闲对话，纯通知传 `wake=false`。自动回合只读，120 秒后请求停止，回复只入箱。每次主动派发最多唤醒两个不同成员，每位成员每分钟一次，每项目 10 分钟最多 6 次。agy 默认只收发给自己的消息，排障时可指定收件人或 `all`。
- 多个对话共享项目文件，避免并行修改同一处。执行时保持 Codex 主会话运行，退出 MCP 会请求取消活动回合。单个回合上限 1 小时。确认状态后再重试中断的任务。
- Codex 使用本机登录与额度。空对话可先在主 Agent 中列出。完成首次任务后可从 Codex 历史查找或通过返回的桌面链接打开。请避免两端同时操作同一个会话。Ferret 不启动 Herdr Core。
- 会话保存在 Codex 本机历史。Ferret 在 `~/Library/Application Support/Ferret/codex-agy/` 按项目和 CODEX_HOME 保存会话索引、最近一次回答和消息。停用 MCP 保留历史。
