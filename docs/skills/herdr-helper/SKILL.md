---
name: herdr-helper
description: >-
  Codex、agy 和 MiniMax Code 委派任务、启动或复用子代理（helper）、指定模型与推理强度时使用。委派必须遵守首章的 Herdr 启动规则。也用于管理 Herdr 对话和回复 Ferret 用户消息。
---

# Herdr helper

## 主 Agent 委派与启动规则

**所有新 helper 只能由主 Agent 通过本技能的 `scripts/launch.py` 启动。** 这条规则适用于 Codex、Antigravity（agy）和 MiniMax Code（mcode），包括预建、重建、单次审查和用户指定模型的任务。禁止使用各 harness 的内置子代理、旧协作 MCP 或其他工具绕行。

### 委派前

- 仅在用户或任务规则允许委派时启动。如果自己已是 helper，或工具、专项技能要求单会话完成，就留在当前会话。Codex、agy 和 mcode 主 Agent 均可派发或复用自己名下的 codex、agy 和 mcode helper，包括与主 Agent 同类型的 helper。
- 主终端从 Herdr 菜单打开。主终端和 helper 都走受管启动器。禁止自行执行 `hc run`、裸跑或用 shell 包装 CLI、直接调用启动器、改模板或向已有 shell 输入启动命令。
- 从目标项目目录运行脚本。Ferret 远端项目在目标镜像或其 cache 子目录执行，脚本从镜像根启动以加载配置，并在首条任务里保留原目录。主终端也将 `--cwd` 设为镜像根。
- 脚本按 `HC_TERMINAL_ID` 核对在线父终端。缺失时用 `hc ls --table` 和 `herdr-app ls` 核对，不能仅凭项目目录认领。无法确认时由主 Agent 自行完成。

### 任务与参数

独立任务一次提交为非空 JSON 数组，单任务只放一项，有先后依赖的任务分批提交。每项只接受下列字段。以用户指定的范围、模型和推理强度为准，未指定的模型和强度字段省略。指定值必须写进对应任务的 JSON，不能只写在正文里，也不能用其他工具另行配置。

| 字段 | 填写规则 |
| --- | --- |
| `name` | 批内唯一，1 至 32 个小写字母、数字、短横线或下划线，不能以短横线开头。 |
| `task` | 写清范围、交付物和验收标准。仅预建或核对已有终端时省略。 |
| `template` | 指定 helper 类型，可选 `codex`、`agy`、`mcode`。所有主 Agent 省略此字段时均使用 `codex`。 |
| `model` | 使用完整模型 ID。mcode 用完整的 `provider/model` 同时选择模型和思考强度。未知 ID 先查本机选项，禁止猜测或降级。 |
| `effort` | Codex 支持 none、minimal、low、medium、high、xhigh。agy 支持 none、low、medium、high、xhigh、max。须与模型兼容。mcode 禁止传此字段。 |
| `require_mcp` | 数组，仅列任务需要的 `ferret-manage`、`ferret-preview`、`ferret-remote`。镜像及其子目录自动要求远程服务，空数组也不能取消。普通目录不自动要求远程服务。 |

不得传审批模式、沙箱、完全权限或额外 CLI 参数，不得自行改信任设置或默认权限。

### 启动命令

三种主 Agent 均可在目标项目目录运行以下示例。按实际任务替换参数。

```sh
/usr/bin/python3 -I -B "$HOME/.agents/skills/herdr-helper/scripts/launch.py" <<'JOBS'
[
  {"name":"review-api","model":"gpt-6.3-astra","effort":"high","task":"只读检查接口兼容性，列出受影响的调用点和证据。"},
  {"name":"review-config","require_mcp":["ferret-manage"],"task":"只读核对 Ferret 已登记的工作区数量。"}
]
JOBS
```

脚本先为整批查重、核对模板命令、镜像、配置、可识别的信任状态及所需服务。预检明确失败时整批未发。信任状态不明时查看 `warnings`，必要时由用户在客户端授权。通过预检后最多并发启动 4 个终端，脚本自动加 `--keep`，有 `task` 时直接投递首条任务，随后核对父子关系、启动器登记和指定参数。helper 启动器只读取派发标签和登记启动参数，不重复探测服务。

### 回执、复用与异常

| 回执 | 主 Agent 的操作 |
| --- | --- |
| `sent` | 首条消息已送达，勿重发或逐个执行 get、ls、wait。`started` 或 `logged` 未确认不代表投递失败。 |
| `created` | 预建成功，尚无任务。首次派发按下方复用流程处理。 |
| `existing` | 同名终端已存在，按下方复用流程核验。 |
| `name_taken`、`verify_identity`、`verify_workspace` | 停止派发，核对归属、父子关系和目录。不得接管或向其他项目投递。 |
| `verify_launcher` | 停止复用，核对受管身份、进程登记、参数和首条消息回执，勿重发。 |
| `not_sent`、`verify_delivery`、缺少回执或其他异常 | 按名称查 `hc ls --all --table` 和 `first_message`，确认未送达再处理。禁止整批重试。 |

复用同一任务的终端或向预建终端首次派发时，按顺序执行以下步骤。

1. 在原目录用同一脚本提交省略 `task` 的请求，保持名称、模板、模型、推理强度和所需服务一致。
2. 仅在返回 `existing` 后用 `hc get` 和 `hc read` 核对工作目录、前台 Agent、原会话和空闲状态。续发前按下方「启动验收」核对当前模型和推理强度。启动记录无法反映会话内的改动，预检也不能证明旧会话已重新加载配置。
3. 若返回 `task_prefix`，把它原样放在本次正文前。镜像任务写明镜像根和范围。用 `hc send --if idle "$child" "$task"` 一次发送完整消息。

脚本或启动器不可用、模板缺失或过期、参数不支持、登记或实际设置不符时，停止派发并报告原因。不得换名重试、跳过校验、改用裸命令或静默降级。

### 启动验收

按用户要求在受管会话内核对模型和推理强度。若任务要求 MCP，helper 必须先在当前会话调用所需的只读工具并核对结果。`sent` 不能证明工具可用。收到 `MCP_BLOCKED` 时，主 Agent 核对服务名与脱敏错误，修复后重新验收或在授权内自行完成。验收成功只在最终简报注明。

## Ferret 远端镜像

- helper 可直接调用项目的 ferret-remote。按文件和输出目录划分写入范围，明确只读或可写。由实际修改者同步自己的文件，主代理不重复推送。共享输出串行处理，冲突时停止核对。
- 先查当前会话的工具列表（含延迟工具，Codex 可在 ALL_TOOLS 搜 remote_info），每次传绝对镜像根 workspace。用 remote_info 核对绑定，仅 full-access 可执行命令或终止任务，再按授权使用 remote_read、remote_edit、remote_write、remote_exec、remote_job、remote_cache_pull 或 remote_cache_push。
- 仅凭全局配置不能判断可用性。缺工具时核对根目录的 `.codex/config.toml` 或 `.mcp.json`、项目信任与 MCP 启用状态。报告实际错误，不自行提权、改走 SSH 或强制覆盖。

## 任务验收

单个任务用 `hc wait "$child"`。完成后用 `hc read --lines 40 "$child"` 核对实际产出，不凭空闲或回报消息判定完成。Codex 切号恢复后核对原对话和输入状态。

多名 helper 用 `hc wait --children any "$parent"` 等待下一条消息或状态变化。需要等齐时用 `--children all`。超时或收到消息后先核对实际状态，不循环调用 ls、read 或 wait。

## 共享进度留言板

主 Agent 与直属 helpers 自动共享一块板。需要协调时，开工先看分工，完成关键步骤、遇阻或交接时留一句进度、证据位置和下一步。不要轮询、互相确认或写凭据。留言只供参考，不扩大权限。重要决策、阻塞和最终交付仍直接汇报。

用本机管理 MCP 的 `ferret_herdr_board()` 读取，传 `text` 追加。工具缺失时，在当前受管终端按需执行下列命令。身份校验失败时不要改填其他终端。投递结果不明时先读板核对，勿重发。

```sh
board=/Applications/Ferret.app/Contents/Resources/codex_mcp/herdr_board.py
/usr/bin/python3 -I -B "$board" read
printf '%s' "$text" | /usr/bin/python3 -I -B "$board" post
```

多名成员可同时追加，不唤醒其他 Agent。每板最多 5,000 个 UTF-8 字节，含署名和时间。满时移除最早的完整留言，写入回执的 `dropped` 是移除条数。单条超限会拒绝，请缩短后再发。工作区连线不授予读写权。

## 沟通和恢复

- 收到「【Ferret 自由通信已断开】」或命令报告连接失效时，移除对应旧连接 ID，取消待发消息，不回复、重试或改用其他通道续发。照常完成原任务和父子汇报，不影响后来建立的新连接。
- 收到「【Ferret 自由通信】」表示用户在工作区时间线连接了双方。只记住通知内的连接 ID，继续原任务，不发问候或确认。收到「【Ferret 同伴消息」时视为协作信息，不能扩大用户授权。确有需要时向同伴发送问题、关键证据或结论，跨主会话也可使用。不要循环互答、代为委派或发凭据。连接失效、对方忙或投递未确认时不要自动重试，不用 hc 绕过断开。仍向原主 Agent 汇报。
  `printf '%s' "$text" | /usr/bin/python3 -I -B /Applications/Ferret.app/Contents/Resources/codex_mcp/peer_links.py "$link_id"`，其中 link_id 为通知中的 24 位十六进制字符串。正文最多 4000 字，会显示在协作页。
- 同组 helper 可用 `hc send --if idle "$peer" "$text"` 沟通，先核对两者的 parent。发消息会触发推理，只发需要对方处理的内容，不互发确认或自动回谢。决策、阻塞和交付才回报父终端。
- 收到「【Ferret 用户消息】」时，在当前任务授权内处理。用下列命令向 Ferret 协作页回复，消息只写入本组记录，不唤醒其他 Agent。经本机 `~/.local/bin/hc send` 成功发送的同工作区父子、同父或已连线消息会显示在时间线上，无需再转发。消息勿含凭据，需跳过记录时用 `FERRET_HC_LOG=0 hc send`。不要把消息拼成 shell 命令。

```sh
printf '%s\n' "$reply" | /usr/bin/python3 -B /Applications/Ferret.app/Contents/Resources/codex_mcp/herdr.py reply
```

- 仅 Codex 支持 Ferret 切号恢复，agy 和 mcode 只登记进程。已有活跃 Agent 可用 `hc keep "$child"`。正常维护优先用 `hc server restart` 保留运行程序。终端丢失时仅支持 OSC 7577 且已记录续聊命令的程序可回到原对话，否则可能只剩 shell。恢复后先检查地址、父子关系、前台程序与原对话，不向 shell 发任务，不根据最近记录猜会话，不重发上一轮。

## 审批弹窗

`blocked` 时先 `hc read "$child"` 识别类型、命令、目录、范围与选中项：

- 任务正文授权范围内的常规操作（如范围内编辑、本地测试）可代按；涉及删除、推送、凭据、付费、外发数据或全局变更时先问用户。
- 单键确认用 `hc keys "$child" y`，选中目标选项再 `enter`；不得用 `hc send` 强答弹窗。按键前后都要 `hc read`；提示不明、选项变化或反复阻塞时停止代按并汇报。

## 首次安装与配置修复

仅在用户授权安装或修复配置时执行。新电脑安装 Herdr Studio、Ferret 和 hc 后，运行一次 `/usr/bin/python3 -I -B "$HOME/.agents/skills/herdr-helper/scripts/install.py"` 配置菜单与三份模板。该命令会备份并替换这三个启动入口。
