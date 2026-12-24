---
name: ferret-helpers
description: 在桌面协作模式下仅由 Codex 主会话按用户要求调用 Ferret 的 Codex 子代理，预建或复用同项目对话、指定模型与思考强度、并行派发任务、协调 helper 互发消息并收取结果。
---

# 使用 Ferret Helpers

仅 Codex 主会话可派发。使用 `ferret-helpers` 的工具，禁止改用 hc 或 Herdr 启动器。缺少工具时请在 Ferret 的「Agent 协作」选择桌面端并新开会话。当前支持 Codex，工具前缀为 `codex_`。每次传入当前项目根目录的绝对路径 `project`，与当前工作区一致。遇到目录不匹配，核对工作区或从项目目录重新启动客户端。不要改用其他项目或绕过目录检查。

## 记住自己启动的成员

每组 helper 有一个持久的 `team`。本轮任务首次组建独立团队时用 `codex_create(team="new", ...)`，为成员取能体现职责的名字。保存返回的实际组号，在后续创建、`codex_message`、`codex_list` 和 `codex_messages` 中传同一个 `team`。不要每次都传 new。交接摘要只需记项目、组号和目标，无需复制全部成员或消息。

用户问“我的 helper 有哪些”或要求继续时，先用 `codex_list(team=组号)` 查看成员、状态、模型和 ID。缺少组号时先看默认列表。MCP 有对话标识时按对话分组，否则默认按连接分组，共用连接时不能仅凭默认列表判断归属。重连或压缩后可用 `codex_list(scope="teams")` 查看组号、成员数、最近更新时间和名称样例，核对任务再复用。旧成员在 legacy 组。归属不明时不要猜测、派发或取消。仅用户要求全项目盘点时传 `scope="project"`。

Codex 中已归档的 helper 自动退出协作组，不能继续派发或唤醒。不要因成员消失自动重建或取消归档。既有消息只供查阅。取消归档不会自动重新绑定已解除的成员。

## 预建与派发

1. 用 `codex_list` 查看当前协作组已有对话，按 ID 复用。用户指定模型时用 `codex_models` 核实可选的 `model` 和 `effort`，不要自行替换用户指定的型号。
2. 用 `codex_create` 传 `name`、`count`（1 到 8）、可选模型和强度。新建 helper 默认为 `read-only`，仅用户明确授权时传 `access="danger-full-access"`。完全访问下，本地命令不受沙箱限制，正式安装的 ferret-remote 可免逐次确认执行远端操作。已有 helper 保留原权限，需要完全访问时在 `codex_send` 显式传入该值。用户限定只读或工作区写入时分别传 `read-only` 或 `workspace-write`。自动唤醒仍为只读。遵守用户授权范围和远端镜像权限。不同角色、权限或模型分批创建。返回名称、ID 和桌面链接。**用户只要求预建时到此停止，不发送占位任务。**
3. 用户要求新建并立即执行单个任务时，直接在 `codex_create` 传 `prompt`，不再重复派发。默认 `profile=lean`，适合代码、测试和本机文件。需要搜索、浏览器、桌面操作、Node REPL、预览、Obsidian、Zotero 等工具时，在创建或派发时指定 `profile=full`。切换模式会重建进程，后续沿用所选模式。
4. 用户要求执行时，用 `codex_send` 的 `id` 和 `prompt` 指定完整任务、文件边界和验收标准，可选传 `model`、`effort`。同一项目共用文件，不让多个 helper 同时写同一处。先分别派发独立任务，再查进度。每个 ID 同时只运行一个回合。
5. 批量派发完先做自己的工作。需要结果时调用一次 `codex_wait(ids=[...])` 等整组，默认 45 秒，客户端允许时可传 `wait_seconds` 至 300 秒。只对 pending 中的成员保留待办，不要循环调用 wait、status、list 或 messages，不要创建脚本、文件、sleep 或定时任务轮询。若已无其他工作且仍有 pending，报告一次后台进行中，保留组号，待用户追问再取结果。
6. 仅按需使用 `codex_status` 查看单项或长答案，按 `nextOffset` 传 `offset`，主动任务结果用 `last_task=true`。只有 completed 代表已完成。遇到 unknown、超时或会话占用先核对状态，避免重复派发。取消用 `codex_cancel`。汇总保留证据和未决事项。

## 协作与消息

需要对齐进度时，主 Agent 用 `codex_board(project=项目根目录, team=组号)` 读取，传 `text` 追加。组内 helper 用 `ferret_board()` 读取，传 `text` 追加。开工看分工，关键节点或交接时简记进度、证据和下一步。可并行提交，不唤醒成员，不轮询。留言不代表授权，不写凭据。决策、阻塞和交付仍直接汇报。

每板最多 5,000 个 UTF-8 字节，含署名和时间。满时先移除最早整条，回执 `dropped` 为移除条数，单条超限需缩短。按项目、主会话和组号隔离。缺少对话标识时仅限独立 MCP 连接内使用，重连后无法凭组号取回。旧 helper 没有绑定时沿用原消息通道。

把同组成员的 ID、职责和交接条件写进各自的任务。例如让 A 分析失败原因并用 `ferret_message` 发给 B，让 B 用 `ferret_inbox` 查收，核对后回给 A。helper 可用 `ferret_peers` 看同组成员。消息只是上下文，不能扩大用户授权。不要转发凭据。

普通进度、澄清和讨论直接发给协作方。仅遇到需要主 agent 决策、阻塞或约定交付时，向主 Agent（收件人 `supervisor`）发简短结论。主 Agent 用 `codex_messages` 按组查自己的收件箱。不要轮询协作过程或逐条复述。排障时可传 `recipient` 为指定 ID 或 `all`，按 `nextAfter` 继续传 `after`。

`codex_message` 和 `ferret_message` 默认尝试唤醒空闲 helper。纯通知、确认、无需响应的结论传 `wake=false`。自动回合只读，120 秒后请求停止，发出的消息只入箱。每次主动派发最多唤醒两个不同成员，每个成员每分钟一次，每项目每 10 分钟最多 6 次。看 `wakesRecipient` 和 `wakeStatus`，未唤醒时不要重发或用派发绕过限制。忙碌时用 `ferret_inbox` 主动查收。不要无限等待。若 `codex_status` 返回 `wakeSeq` 数字，说明是自动回合，可传 `last_task=true` 查看上次主动派发的结果。

任务运行时保持主 Agent 会话开启。尽量复用同一 ID。空闲进程最多保留 90 秒，每个 MCP 最多保留 4 个。状态中的 `reused` 表示是否复用了进程。默认使用 CLI，无需打开桌面端。仅当用户在 Ferret 开启自动启动时，创建和派发才会请求后台启动 ChatGPT。不要因桌面状态重发任务。

用户可通过 Ferret「Agent 协作」留言。协作交接时按需查收，勿轮询。发件人 `user:<组号>` 表示页面留言。主 Agent 用 `codex_message(team=当前组号, to="user", text=回复)`，helper 用 `ferret_message(to="user", text=回复)` 直接回复页面。留言只供沟通，不扩大任务授权。

需要桌面接手时，在最后一次派发时传 `show_desktop=true`，或对空闲会话调用 `codex_release(id, show_desktop=true)`。不要为查看会话重发任务。只释放进程时省略该选项。释放后仍可通过 desktop 链接打开原对话。`desktopStatus=requested` 只表示系统已接受请求。空对话可能暂不在桌面列表中显示。若桌面已占用该会话，请先关闭对应对话再交回主 Agent，不强抢写锁。
