# Ferret Agent 适配器

Ferret 内置开发文档。App 页面不显示本文件。适配器按需挂载 MCP、Hooks 和额度组件。远程工作区集成默认范围为 `project`，文件预览有独立的全局开关。

## 本机能力矩阵

核对日期为 2026-12-05。版本来自本机 CLI 输出或安装包清单。路径和协议来自已安装加载器、白名单配置结构及厂商文档。合成 JSON 只测试了现有 Ferret Guard。Agent 会话内的加载、信任与触发待集成测试。

`P` 为镜像根目录。`C` 为 `CODEX_HOME`，默认 `~/.codex`。`D` 为 `DSH_HOME`，默认 `~/.dsh`。`M` 为 MiniMax 数据目录，默认 `~/.minimax`。MiniMax 接受 `MINIMAX_DATA_DIR` 或旧的 `MAVIS_DATA_DIR` 覆盖。

| Agent 和本机版本 | 项目级 MCP / Hook | 全局 MCP / Hook | 与 `P/.agents/hooks.json` 的分工 |
| --- | --- | --- | --- |
| `antigravity`，`agy` 1.5.25 / App 2.36.0 | **都有。** MCP 为 `P/.agents/mcp_config.json`，JSON `mcpServers`。Hook 为 `P/.agents/hooks.json`，顶层按 Hook 名分组。也支持项目插件，见下文。 | **都有。** `~/.gemini/config/mcp_config.json` 与 `~/.gemini/config/hooks.json`，格式同项目级。 | 由 Antigravity 适配器接管顶层 `ferret-remote-guard`。每个范围只注册一份。 |
| `codex`，CLI 0.171.0-alpha.13.2 | **都有。** 受信任的 `P/.codex/config.toml`，表为 `[mcp_servers.ferret-remote]`。Hook 用 `P/.codex/hooks.json`，结构为 `hooks.<Event>[]`。同层的 TOML `[hooks]` 也可声明 Hook。 | **都有。** `C/config.toml` 与 `C/hooks.json`。用户 Hook 也需按当前定义审核。 | 留在 Codex 自有路径。去重时也查 TOML 内联和已知旧 Ferret 插件。 |
| `dsh`，`dsh` 0.2.2-rc.5 / `dsh-tui` 0.20.2 原生后端 | **无自动项目级加载。** `--patch <path>` 是显式进程覆盖层。未找到原生外部命令 Hook 加载器。 | **仅 MCP。** YAML 补丁列表位于 `D/cordis.patch.yml` 或 `D/profiles/<profile>/cordis.patch.yml`。未找到原生 `hooks.json` 或 shell Hook 协议。 | 不读写 Antigravity Hook。未来的 Cordis 桥接须单独验证。 |
| `minimax`，`mcode` 0.8.2 | **都有。** MCP 用 `P/.mcp.json` 的 `mcpServers`。Hook 用 `P/.minimax/hooks.json` 的 `hooks.<Event>[]`，工作区和对应处理器须在 MiniMax 内启用。 | **都有。** `M/mcp.json` 的 `mcpServers` 和 `M/hooks.json` 的 `hooks.<Event>[]`。 | 留在 MiniMax 自有路径。插件 Hook 只作为旧配置来源检查。 |
| `zcode`，桌面 3.18.2 / 随附 CLI 0.17.1 | **都有。** `P/.zcode/config.json`，MCP 为 `mcp.servers`，Hook 为 `hooks.events.<Event>[]`。加载器也发现 `P/zcode.json`。MCP 和 Hook 有各自的工作区信任。 | **都有。** `~/.zcode/cli/config.json`，键同项目级。 | 留在 ZCode 自有路径。项目 MCP 兼容入口为 `P/.agents/mcp.json`，与 Antigravity 的两个 JSON 文件独立。 |

### Antigravity

本机全局 MCP 文件已有 `ferret-remote`。两个现有镜像都含 `.agents/hooks.json` 中的 `ferret-remote-guard`，均未安装镜像内的 Ferret 插件。现有 `SessionStart` 用平铺命令数组，`PreToolUse` 用 matcher 和处理器数组。

`P/.agents/plugins/ferret-remote/` 是受支持的项目插件布局。根级 `plugin.json` 声明插件，`mcp_config.json` 和 `hooks.json` 是可选组件。启用插件后，插件 Hook 与工作区 Hook 都是加载来源。将同一个 Guard 写入两处会产生重复注册风险，Ferret 不依赖 Agent 的内部合并行为。工作区发现和启用规则以安装版本为准。 [插件发现](https://antigravity.google/docs/customization-discovery?tab=cli) · [插件结构](https://antigravity.google/docs/build-plugins/) · [MCP](https://antigravity.google/docs/mcp/) · [Hooks](https://antigravity.google/docs/hooks/)

Ferret 固定用表中的独立配置文件。项目模式由 `P/.agents/hooks.json` 注册 Guard，全局模式由 `~/.gemini/config/hooks.json` 注册。范围切换会检查项目、全局和已知 Ferret 插件路径。插件包含其他组件时，仅摘除能确认归属的重复项。适配器负责写入。镜像文档刷新不注册 Hook。

### Codex

本机 TOML 与独立 JSON 均存在，TOML 已含 `mcp_servers.ferret-remote`。本机也同时存在内联 Hook 表和 JSON Hook 文件。适配器仅向 `hooks.json` 添加 Ferret 命令组，保留用户内联项。项目配置须先获得信任。Hook 新增或命令变更后，按 Codex 的 `/hooks` 审核。配置存在时仍可能待信任。 [项目配置](https://developers.openai.com/plugins/build/plugins) · [Hook 路径、审核及协议](https://learn.chatgpt.com/docs/hooks)

### DSH

`dsh-tui` 的原生后端启动 `dsh --profile dsh-tui`。安装包的 `src/profile-boot.ts` 显示加载顺序为 bundle、profile 用户补丁、home 用户补丁、显式 `--patch`。用户补丁适用于所有启动目录。替代后端使用各自的 Agent 配置。安装包的 `@deepseek-ai/dsh-mcp-client/README.zh.md` 和 `src/index.ts` 定义每个服务器一条 Cordis 配置。Ferret 全局模式选定 home 补丁，覆盖本机原生 profile。旧 profile 内已有相同 ID 时先检查归属。

```yaml
- insert:
    - id: ferret-remote
      name: '@deepseek-ai/dsh-mcp-client'
      config:
        serverName: ferret-remote
        transport: stdio
        command: /usr/bin/python3
        args: ['-u', '/Applications/Ferret.app/Contents/Resources/remote_mcp/server.py']
```

首版返回 `supportedScopes: ["global"]` 和 `hookScope: null`。Cordis 的进程内扩展可作为未来 Hook 桥接点。桥接通过拦截测试后，适配器才注册 `ferret-remote-guard`。桥接需传递调用的工作目录，由 Guard 验证 `.ferret/binding.json`。全局 MCP 入口仍可出现在其他目录，镜像限制由 Ferret 的绑定解析承担。

### MiniMax Code

本机存在 `M/config.yaml`，加载器从独立 JSON 读取 MCP 和 Hook。`@minimax-ai/code/chunks/chunk-NKM4MNXZ.js` 中的项目 MCP 加载器读取会话主工作目录下的 `.mcp.json`。用户 MCP 持久化用 `M/mcp.json`。可用 `mcode mcp login --help` 查看另一个项目 MCP 路径入口的 `--project` 参数。 [MiniMax Code 发布记录](https://github.com/MiniMax-AI/minimax-code/blob/main/packages/tui/CHANGELOG.md)

本机运行时分别读取 `M/hooks.json` 与 `P/.minimax/hooks.json`。用户 Hook 需设置顶层 `enabled: true`。适配器只在新增或空 Hook 配置中补写该开关。用户已有停用的 Hook 时返回 `HOOK_DISABLED`。项目 Hook 生效取决于 MiniMax 的工作区和处理器启用记录。Ferret 写声明，由 MiniMax 管理启用记录。

### ZCode

本机 shell 中没有 `zcode`，适配器可检测 `/Applications/ZCode.app/Contents/Resources/glm/zcode.cjs`。随附 CLI 的帮助和版本可直接由 Node 读取。运行时同时加载 `zcode.json` 与 `.zcode/config.json` 候选项。工作目录所属 Git 仓库内也会检查上级目录。根级 `.mcp.json` 在该版本用于插件材料加载，`.claude-plugin/` 是插件兼容入口。项目适配器不向根级 `.mcp.json` 或 `.claude/` 写配置。

本机 `~/.zcode/cli/config.json` 已含 `mcp.servers.ferret-remote`，Hook 为 `hooks.enabled` 与 `hooks.events`。Ferret 用 `type: "process"`、`command`、`args` 写同步 Hook 处理器。项目 `.agents/mcp.json` 是回退来源，添加原生 MCP 可能遮蔽现有服务器。若会遮蔽非 Ferret 服务器，沿用当前有效的兼容来源；无法保留时报告冲突。 [MCP 路径及优先级](https://zcode.z.ai/cn/docs/mcp-services) · [Hooks 与信任](https://zcode.z.ai/cn/docs/hooks)

## Hook 协议

命令 Hook 从 stdin 读取一个 JSON 对象。按明确的 `--client <id>` 解码，统一成事件、会话目录、执行目录、工具和参数。Guard 规则基于统一输入判定，再按 Agent 编码响应。外部命令 Hook 缺失的 Agent 不注册客户端协议。

| 客户端 | 实测或核实的输入 | Ferret 输出契约 |
| --- | --- | --- |
| Antigravity | `hookEventName`、`cwd` 或 `workspacePaths`、`toolCall.{name,args}`。捕获 `run_command`、`write_file`、`edit_file`，检查 `CommandLine` / `Cwd` 和文件路径。 | `SessionStart` 用 `injectSteps[].systemMessage.systemMessage` 注入上下文。`PreToolUse` 用 `{"decision":"deny","reason":"…"}`，无命中返回 `{"decision":"allow"}`。 |
| Codex | `hook_event_name`、`cwd`、`tool_name`、`tool_input`。Shell 匹配 `Bash`；`apply_patch` 的 matcher 可用 `apply_patch`、`Edit` 或 `Write`，payload 仍为 `apply_patch`。两者使用 `tool_input.command`。 | 拒绝用 `hookSpecificOutput` 内的 `hookEventName`、`permissionDecision: "deny"` 和 `permissionDecisionReason`。启动上下文用同一外壳的 `additionalContext`。无命中退出 0。 |
| DSH | 本机原生 profile 没有可配置的命令 Hook。Cordis 事件和插件接口在进程内运行。 | 首版无 Hook stdout 契约。后续桥接须能在调用前阻止工具执行。 |
| MiniMax Code | `hook_event_name`、`cwd`、`tool_name`、`tool_input` 和 `tool_use_id`。原生工具名为小写 `bash`、`write`、`edit`。Shell 用 `command`，文件工具按运行模式使用 `path` 或 `file_path`。 | Native Hook 接受 `hookSpecificOutput` 的事件名和 `permissionDecision: "deny"` 与原因。启动上下文用 `additionalContext`。 |
| ZCode | `LPn` 同时发送 `hookEventName` / `hook_event_name`、`toolName` / `tool_name`、`toolInput` / `tool_input`，含 `cwd`。工具名为 `Bash`、`Write`、`Edit`。 | 同步返回 `hookSpecificOutput` 的事件名与拒绝字段。启动上下文用 `additionalContext`。 |

[Guard](../scripts/remote_plugin/hooks/hook_guard.py) 从统一注册表获取 Hook 组件及其协议，再分发显式客户端。 [协议分发](../scripts/remote_plugin/hooks/hook_protocols.py)测试覆盖 Antigravity 目录外放行、镜像内拒绝及启动注入，也覆盖 Codex `apply_patch`、MiniMax 小写工具名和 ZCode 双字段。旧插件的无参数入口兼容 Claude 格式，也接受明确的 Antigravity 负载。

Guard 从会话目录向上查找镜像绑定，遇到无效 `.ferret` 标记会继续查到文件系统根。命令按本地缓存和远端工具规则判定，命令注释不能授权执行。

[镜像绑定](../scripts/remote_mcp/binding.py) 保存版本 1 及镜像身份。新镜像同时写入 `binding.json` 与兼容的 `meta.json`。启用项目集成时为旧镜像原子补写缺失的 `binding.json`。两份身份冲突时暂停。Guard 从事件中的工作目录或工作区根向上查找，直到命中有效绑定或到达文件系统根。仅在有效镜像及其子目录内注入或拒绝。全局命令进程的默认目录不承担工作区定位。

[镜像文档刷新](../scripts/remote_mcp/mirror_docs.py) 负责刷新 `AGENTS.md` 和 `CLAUDE.md`。受管文档块保持现有职责。镜像初始化与刷新共用适配器的同步入口。

## 模块与职责

```mermaid
flowchart LR
    UI["Swift · 动态 Agent 列表"] --> CLI["workspace_cli.py"]
    MIRROR["创建 / 刷新 / 删除镜像"] --> MANAGER["agents/manager.py"]
    CLI --> MANAGER
    MANAGER --> REGISTRY["agents/registry.py"]
    REGISTRY --> ADAPTER["AgentAdapter × N"]
    QUOTA["quota/cli.py"] --> REGISTRY
    ADAPTER --> NATIVE["MCP / Hook 组件"]
    ADAPTER --> COLLECT["Quota 组件"]
    NATIVE --> CONFIG["Agent 原生配置"]
    COLLECT --> SNAPSHOT["v2 快照"]
    SNAPSHOT --> CARD["Swift · 通用额度卡片"]
    MANAGER --> LEGACY["旧 Magpie 解绑"]
    LEGACY --> CONFIG
    CONFIG --> MCP["remote_mcp/server.py"]
    CONFIG --> HOOK["hook_guard.py --client ID"]
    MCP --> BINDING["镜像绑定"]
    HOOK --> BINDING
```

| 文件 | 职责 |
| --- | --- |
| `agents/base.py` | Agent 元信息、安装检测、组件挂载与兼容的生命周期门面。 |
| `agents/native_components.py`、`agents/hook_protocol.py` | MCP 与 Hook 文件操作、范围、归属和 Hook 编解码协议。 |
| `agents/quota_component.py`、`quota/` | 额度采集和缓存策略接口、统一快照校验、调度与原子缓存。 |
| `agents/registry.py` | 从唯一注册表实例化适配器。额度组件按配置顺序输出。 |
| `agents/manager.py` / `agents/cli.py` | 管理范围、镜像生命周期、状态汇总及 JSON 参数。 `workspace_cli.py` 只挂接命令。 |
| `agents/antigravity.py`、`codex.py`、`dsh.py`、`minimax.py`、`zcode.py` | 发现安装、定位原生配置、生成并移除已归属的条目。 |
| `agents/config_io.py`、`agents/formats/` | 文件检查、锁、原子替换和保留原格式的 JSON、TOML、YAML 编辑。 |
| `agents/legacy_magpie.py`、`agents/legacy_projections.py` | 核对旧库记录和原生配置，按归属解绑。 |
| `remote_plugin/hooks/hook_guard.py`、`hook_protocols.py` | 稳定入口、公共判定及客户端协议。 |

每个新增或修改的 Python、Swift 及测试文件上限为 20,000 字节 UTF-8。超限时按职责拆分，更新导入和资源打包。App 安装包内 MCP 和 Hook 命令使用绝对路径。开发模式使用仓库脚本。直接注册的 Python 命令带 `-u`，用来区分旧部署的命令。

## 范围与状态

首次启用 Agent 的默认范围为 `project`。镜像只同步已启用的项目级集成。`agent-sync-mirror` 对不支持项目范围、停用或设为全局的 Agent 不生成 `results` 项。`agent-apply` 请求不支持的范围时返回 `UNSUPPORTED_SCOPE`。项目操作不能回退到全局。

Ferret 的 `config.json` 保存 `agentScope` 和按 ID 索引的 `agentIntegrations`。每条集成记录包含 `enabled` 和 `scope`。缺少 `agentScope` 时，读取合法的旧 `magpieScope` 作为迁移偏好。下次成功保存写入 `agentScope` 并移除旧键。CLI 省略 `--scope` 时使用该 Agent 已保存的范围。首次启用且没有单 Agent 记录时，CLI 使用 `project`，全局登记须显式传入 `--scope global`。面板的全局范围也需单独选择。

同一 Agent 同时只保留一个 Ferret 范围。切换前读取新旧目标。归属、路径和格式通过检查后，移除旧范围并写入新范围。失败时恢复已修改的 Ferret 条目。恢复失败则返回受影响的目标和可重试状态。切换范围时覆盖该 Agent 管理的所有登记镜像。

## workspace_cli.py JSON 协议

Swift 根据 `agent-status` 返回的 `agents` 渲染行、名称、范围选项和状态提示。Swift 按 `id` 回传选择，不维护 Agent 名单、路径表或每个 Agent 的分支。新增 ID 和额外字段可直接解码。范围仅使用 `project` 与 `global`，UI 可用统一的本地化文案。

| 子命令 | 参数和行为 |
| --- | --- |
| `agent-status` | `[--agent ID]… [--mirrors PATH …]`。只读，缺省返回注册表所有 Agent，包括未安装的 Agent。 |
| `agent-apply` | `(--enable \| --disable) [--scope project\|global] [--agent ID]… [--mirrors PATH …]`。省略 `--agent` 时选中已安装的 Agent。省略 `--scope` 时使用单 Agent 记录，缺失则使用 `project`。关闭会清除该 Agent 各范围内可识别的直接注册。 |
| `agent-sync-mirror` | `--mirror PATH`。创建提交绑定后和刷新时执行。只同步已启用的项目级适配器。与远端文档读取分别返回结果，可独立重试。 |
| `agent-detach-mirror` | `--mirror PATH`。删除镜像前调用，清除所有适配器在该镜像内可确认归属的注册，包括已关闭或未安装 Agent 的残留。冲突时保留镜像供下次重试。 |
| `legacy-magpie-cleanup` | `[--dry-run] [--mirrors PATH …]`。独立扫描旧库与已知投影。重复执行时报告 `unchanged`。无 `--dry-run` 时只执行已通过归属核对的解绑。 |

`--config PATH` 可指定 Ferret 配置文件。新建、刷新和删除镜像分别返回 `agentSync` 或 `agentDetach`。发现冲突时，删除保留镜像及其注册。

`--mirrors` 接受绝对路径列表。省略时使用 Ferret 登记且绑定有效的镜像。显式空列表表示 0 个镜像。路径按登记身份和本地绑定校验、去重。应用和旧解绑的显式列表须覆盖所有登记且绑定有效的镜像。未安装 Agent 的遗留配置可用显式 ID 清除。

登记记录失效时，`agent-status` 继续返回其他镜像的状态，并在 `mirrorIssues` 中报告原因。`check-busy --config PATH` 对指定镜像返回 `bindingIssue`。用户确认后可仅移除 Ferret 的记录，本机目录与文件保留。

每个命令向 stdout 写 1 个 UTF-8 JSON 对象。成功退出 0，参数错误或操作失败退出非 0。批量操作按 Agent 返回独立结果。任一 Agent 失败时，保留已成功的变更并返回 `ok: false`。诊断只输出安全字段。

```json
{
  "schemaVersion": 1,
  "ok": true,
  "defaultScope": "project",
  "legacyMagpieDetected": false,
  "agents": [
    {
      "id": "codex",
      "name": "Codex",
      "installed": true,
      "supportedScopes": ["project", "global"],
      "defaultScope": "project",
      "mcpScope": "project",
      "hookScope": "project",
      "enabled": true,
      "syncedMirrors": 1,
      "totalMirrors": 1,
      "detail": {
        "code": "TRUST_REQUIRED",
        "message": "项目配置已同步。请在 Codex 内审核项目和 Hook。",
        "runtimeState": "pendingTrust"
      },
      "legacyMagpieDetected": false
    }
  ],
  "results": [],
  "mirrorIssues": []
}
```

- `installed` 表示已找到可用入口。能力随受支持版本更新。`supportedScopes` 是范围列表，Agent 的 `defaultScope` 在默认范围可用时为 `project`，否则为 `null`。
- `enabled` 记录所保存的启用意图。`mcpScope`、`hookScope` 表示已核实的配置范围，缺失或冲突时为 `null`。挂载与连接状态用 `detail.runtimeState` 表示，取 `unknown`、`pendingTrust` 或 `active`。`active` 要有 Agent 提供的运行证据。
- `syncedMirrors` 只统计已写齐所支持组件且内容匹配的镜像。`totalMirrors` 统计本次检查中绑定有效的镜像。`mirrorIssues` 沿用结果项格式，报告被跳过的登记记录。全局模式的 `syncedMirrors` 为 0。空镜像列表也可保存项目启用意图，供后续创建时同步。
- `legacyMagpieDetected` 汇总已识别的旧条目和投影。能归属到 Agent 时也标记该行。扫描无法判定时用 `detail.code` 或命令级结果报告。
- 变更命令返回刷新后的 `agents` 与 `results`。每条结果包含 `agentId`、`mirrorPath`（无则 `null`）、`outcome` 和 `detail`。`outcome` 取 `applied`、`unchanged`、`skipped` 或 `failed`。范围批量操作跳过不支持的 Agent，显式单选不支持的范围则返回失败。
- 命令行参数解析错误返回 `{"error": "说明"}`。命令级集成错误返回 `{"ok": false, "error": {"code": "…", "message": "…"}}`。

## 文件预览 MCP

五个内置适配器都通过 `attach("preview", PreviewComponent(...))` 注册 `ferret-preview`。它与 `ferret-remote` 共用 `MCPComponent`、原生配置读写、条目归属检查及同一事务锁。全局服务器名和入口分别为 `ferret-preview` 和 `preview_mcp/server.py`。

- 管理面板中按 Agent 打开“文件预览 MCP”。CLI 使用 `agent-apply --feature preview --agent codex --enable`，停用时使用 `--disable`。省略 `--agent` 时处理已检测到的 Agent。省略 `--feature` 时沿用原远程集成及原有参数契约。
- `agent-status` 每行的 `features` 以能力 ID 为键，返回 `name`、`title`、`enabled`、`mcpScope`、`supportedScopes`、`defaultScope` 和 `detail`。顶层 Agent 行仍保留远程集成字段，并提供 `supportsPreview`、`previewEnabled`。原生预览登记状态决定开关状态（未安装且未启用的 Agent 隐藏该开关），操作偏好存于 `agentFeatures.<feature>.<agent>`。
- `preview_show` 接受 1–24 个文件。每项可带 `source`、`workspace`、`title`、`caption`、PDF 页码 `page` 和 `refresh`。默认追加并切换到最后一个提交的文件，同一规范化本机路径原位更新。`mode: "replace"` 会替换列表，`focus: true` 才聚焦。
- `preview_list` 返回当前列表和选中索引，`preview_close` 隐藏窗口，可通过 `clear: true` 一并清空。选中索引从 0 开始，PDF 页码从 1 开始。
- 普通项目可使用本机路径。镜像通过显式 `workspace`、MCP 根目录或当前目录识别，远程文件经现有缓存接口拉取。`preview-refresh --mirror PATH --remote-path REL` 用于面板重拉单个普通文件。图片、Web 和文本文件限 25 MiB，PDF 和通用预览限 100 MiB。敏感路径在解析后校验。
- MCP 通过 `~/Library/Application Support/Ferret/run/preview.sock` 传递一行 JSON 请求并等待确认。本机监听校验对端 UID，socket 权限为 `0600`。测试可用 `FERRET_PREVIEW_SOCKET` 覆盖路径，并用 `FERRET_PREVIEW_AUTO_LAUNCH=0` 关闭自动拉起。拉起超时或 IPC 失败时，已解析或拉取的文件路径仍由 `localPaths` 返回。

## 组件与扩展入口

每个 Agent 在一个模块里声明元信息和原生配置入口，并在 `AgentAdapter.mount_components()` 中用 `attach(kind, component)` 挂载所需组件。`component(kind)` 查询具体组件，`capabilities()` 返回已挂载能力。没有额度组件的 Agent（例如 ZCode）不会生成额度卡片。

- `MCPComponent` 与 `HookComponent` 分别持有配置目标、支持范围和归属判定。`status`、`enable`、`disable` 与 `sync_mirror` 复用这些对象，并通过同一事务写入或回滚。`sync_mirror(..., False)` 清理指定镜像的受管条目。
- `HookComponent` 默认使用标准的 `hook_event_name` / `tool_input` 协议。原生协议不同时，在同一个适配器模块内实现 `decode(payload, client)` 与 `encode(request, *, reason=None, context=None)`，通过 `protocol=` 注入。`trust_scopes` 标记需要在 Agent 内审批的范围。
- `QuotaComponent` 持有 `collect_quota(home, env, now=None)` 和独立缓存策略。`quota_id`、`quota_title` 默认沿用 Agent ID 和显示名。`quota_order` 默认 100，`quota_timeout` 默认 15 秒，`quota_cache_ttl` 默认 300 秒。旧卡片顺序为 DeepSeek 10、Codex 20、Antigravity 30、MiniMax 40。
- `credential_changed` 判断是否需立刻刷新。`profile_state` 返回当前身份的非敏感指纹字典。`cache_profile_valid` 检查对应条目的指纹及 `snapshotDigest`。`require_live_verification` 控制磁盘缓存是否须等 CLI 核验才可显示。`error_message` 提供该适配器的短句，`empty_message` 提供卡片空态。
- 新能力可定义自己的组件协议与消费者，再用独立的 `kind` 挂载。Swift 卡片由 `QuotaCardComponents.standard` 组装余额、订阅、提示和周期窗口。新增区块时实现 `QuotaCardComponent`，在组件组中加入实现。卡片骨架继续处理标题、状态、时间和空态。

## 额度快照 v2

`quota/cli.py read [--force] [--stream] [--cache-path PATH]` 输出 UTF-8 JSON。开启 `--stream` 时，每行是完整快照，未完成的来源用缓存或占位状态。`schemaVersion` 固定为 2，`generatedAt` 使用 UTC 时间。Python 与 Swift 均可读取旧版 v1，按旧来源规则转换，然后使用同一 v2 模型。

| 字段 | 约定 |
| --- | --- |
| 卡片 | `id` 是稳定额度 ID，`agentId` 对应管理界面，`title` 是卡片标题。`status` 为 `fresh`、`stale`、`error` 或 `unavailable`。`source`、`credentialSource` 使用短标识符。`plan` 是可选套餐名。 |
| 状态与时间 | `sampledAt` 表示数据采样时间，`checkedAt` 表示最近检查时间。`fromCache` 仅标记流式输出的缓存来源。`errorCode`、`errorMessage`、`emptyMessage` 可选。 |
| `payload.balances` | 每项含三字母 `currency`、十进制字符串 `total` 和可选 `details`。明细项含 `label`、十进制字符串 `value`。`accountAvailable` 可独立描述账户状态。 |
| `payload.subscription` / `notices` | 订阅含可选 `expiresAt`、`renewsAt`（UTC 秒）与 `fromToken`。提示项含 `text`、`tone`，色调取 `normal`、`muted` 或 `warning`。 |
| `payload.windowGroups` | 每组含 `id`、可选 `label` 和 `windows`。`layout` 为 `stack` 或 `columns`，仅两个窗口时并排。 |
| `windows[]` | 每项含 `id`、`kind`，周期为 `5h`、`daily`、`weekly`、`monthly` 或 `custom`。可提供 `label`、`durationSeconds`、`remainingPercent`（0 至 100）、`resetsAt`、`limitState`。 |
| 窗口补充字段 | `remainingCount` 与 `totalCount` 成对提供，可附 `countUnit`。`statusText` 可覆盖默认百分比状态。`notes` 是补充文案数组。`showDuration: false` 可在标题已说明周期时隐藏重复时长。 |

月按 30 天格式化，可用显式 `durationSeconds` 表示实际窗口长度。有限额窗口同时提供重置时间和周期长度时，卡片绘制匀速参考。余额、订阅、提示和限额均按字段显示。现有 MiniMax 组件继续只投影周窗口，其他组件可同时提供多种周期。可显示订阅或提示后再呈现余额、窗口缺失的空态。缓存投影只接受已知结构、安全短文案、有限数值和受检日期。凭据、请求头和任意上游响应原文留在采集器内。

## 注册一个完整 Agent

将下例放进 `scripts/remote_mcp/agents/example.py`，导入 `ExampleAdapter` 并加到 `registry.py` 的 `REGISTRY` 元组。`detect()` 会定位 `example-agent`。配置目标函数根据原生产品的字段和路径调整，实际额度函数返回相同的负载结构。下例只用合成数据。

```python
from .base import AgentAdapter, MCP
from .formats.json_config import JsonEntry, JsonHookGroups
from .native_components import HookComponent, MCPComponent
from .quota_component import QuotaComponent


class ExampleQuota(QuotaComponent):
    def collect_quota(self, home, env, now=None):
        from quota.cache import Outcome, rfc3339, utcnow
        from datetime import timedelta

        now = now or utcnow()
        windows = [
            {"id": kind, "kind": kind, "durationSeconds": seconds,
             "remainingPercent": 70, "resetsAt": rfc3339(now + timedelta(seconds=seconds // 2))}
            for kind, seconds in (("5h", 18_000), ("weekly", 604_800), ("monthly", 2_592_000))
        ]
        return Outcome("fresh", source="exampleUsage", plan="studio", payload={
            "balances": [{"currency": "USD", "total": "5.00"}],
            "windowGroups": [{"id": "primary", "windows": windows}],
        })


class ExampleAdapter(AgentAdapter):
    id = "example"
    display_name = "Example"
    executables = ("example-agent",)

    def mount_components(self):
        self.attach("mcp", MCPComponent(self, self._mcp))
        self.attach("hooks", HookComponent(self, self._hooks))
        self.attach("quota", ExampleQuota(self))

    def _folder(self, scope, root):
        return (self.context.home if scope == "global" else root) / ".example"

    def _mcp(self, scope, root, transaction):
        component = self.mcp_component
        return JsonEntry(self._folder(scope, root) / "mcp.json", ("mcpServers",), MCP,
                         component.value(), component.owns)

    def _hooks(self, scope, root, transaction):
        component = self.hook_component
        return JsonHookGroups(self._folder(scope, root) / "hooks.json", ("hooks",),
                              component.groups("Bash"), component.owns)
```

注册后，`agent-status`、`agent-apply`、Hook 分发与 `quota read` 都通过同一条记录发现新 Agent。用隔离的 HOME 验证项目、全局、信任、冲突和重试，再用 v2 固件验证 Swift 卡片与滚动裁切。 [端到端测试](../app/tests/test_unified_agent.py)

构建脚本将 `codex_mcp/`、`remote_mcp/`、`preview_mcp/`、`quota/` 和 `remote_plugin/` 作为同级目录打包到 `Ferret.app/Contents/Resources/`，并把本页复制到 `Resources/docs/`。脚本通过相邻资源目录导入，支持直接运行和包内模块导入。

## 文件写入与旧 Magpie 解绑

- 允许修改的身份为 `ferret-helpers`（仅 Codex 全局）、`ferret-remote`、`ferret-preview`、`ferret-remote-guard` 及可证实归属的展开条目。用 ID、登记的命令及参数、受管来源或已知旧记录核对归属。同名异内容返回 `CONFLICT`。数组只删匹配成员。分组含用户成员时保留分组。
- 集成管理只打开白名单配置和 Ferret 绑定。凭据仅供各自的额度采集器读取。迁移、备份和日志使用非敏感数据。路径与错误输出不得带配置原文、认证头或环境值。
- 路径从受信根逐段检查，拒绝任一符号链接、非普通目标文件和越界路径。用目录描述符及 `O_NOFOLLOW` 读取与复核。新建目录同样受检。最终写入以已验证的父目录描述符定位。
- 锁内重新读取文件。校验归属和原始版本，再生成最小改动。TOML 和 YAML 要保留注释、键和值，YAML 标签按原文保留且不求值。JSON 保留全部非 Ferret 节点。格式无法安全编辑时返回错误。
- 在目标同目录创建临时文件。继承原权限，新建文件默认 `0600`。验证内容、`fsync` 并再次比对目标版本，再用 `os.replace` 替换。替换成功后同步父目录。多文件变更逐个提交，失败按已写入的版本回滚。并发变更导致版本不符时停止覆盖，重读后可重试。

本机 Magpie 0.1.5606 的 `~/.config/magpie/library.json` 含 `mcp[]` 中的 `ferret-remote`、`plugins[]` 中的 `ferret-remote-guard`，以及 3 条同 bundle 的 Hook。库内 `applied` 按 Agent 记录已应用内容，`projects[]` 记录项目及其投影归属。Ferret 按条目解绑，保留项目注册和其他配置。 [Magpie 0.1.5606 项目结构](https://github.com/yetone/magpie/blob/v0.1.5606/internal/library/projects.go)

1. 读取已知旧库结构、部署记录和白名单配置。按旧记录的命令、参数、bundle 和部署路径确认归属。记录项目绑定中的精确引用。未知结构报告冲突。
2. 移除已确认归属的旧服务器、插件与 Hook 引用。旧插件材料留在库目录，失去引用后不再应用。保留其他服务器、Hook、Skills、项目与设置。
3. 对照原生配置，清理已确认的全局及项目投影。Codex 内联 TOML 可移除已确认归属的旧 Guard，用户 Hook 和注释保留。未登记、已删除或绑定失效的项目仅清理库引用，返回 `LEGACY_LIBRARY_ONLY`，不访问该项目的配置路径。未知归属的投影报告冲突。启用集成时只拦截关联到该 Agent 的旧注册。
4. 重新扫描旧注册。通过 CLI 显式触发清理，或在 Agent 管理面板确认后执行。完成后日常管理使用原生适配器。

桌面子代理仅由「Agent 协作」切换，MCP 和技能仅安装到 Codex 配置目录。切换时清理已确认归属的旧 Antigravity 子代理登记。
