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
- 统一的 Agent 集成管理入口位于主窗口「Agent 集成管理」，支持管理 `remote_workspace`（远端工作区 MCP + Hook）、`preview`（文件预览 MCP）及额度采集；各客户端配置路径与 CLI 契约详见同目录 `AGENT_ADAPTERS.md`。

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
