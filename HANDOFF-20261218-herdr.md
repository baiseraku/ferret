# 2026-12-18 Herdr 记录

- **2026-12-18 13:11:06 +08:00** docs/skills/herdr-helper 已同步 ~/.agents/skills/herdr-helper 与 ~/.config/herdr-core/templates/{codex,mcode}.md，旧版备份 .cache/helper-mcp。启动脚本按注册路径和绑定 ID 定位镜像根，首条任务保留子目录，提示直接使用项目 MCP、分工同步。hc templates 识别两模板，17 项 Herdr 测试通过。PS-NPs/cache 模拟派发通过，安装版 MCP 四镜像 remote_info 成功，PS-NPs remote_exec 找到 Rscript 和 pandoc。未启动模型或实写远端。261116-1 根目录 codex mcp get 未发现 ferret-remote，未修改项目信任。

- **2026-12-18 11:48:57 +08:00** 已签名安装，备份 app/.cache/backup/Ferret.app-20261218-114845。app/src/MessageCards.swift:1 最近 60 条卡片点击展开，保留阅读位置。TimelineScroll.swift:1 最多 30 分钟，横滑、Shift 滚轮和拖动回看，支持回到现在。scripts/codex_mcp/herdr.py 的 history 补充更早的消息箭头与摘要。Swift 回归及 13 项 Python 测试通过。截图 .cache/trim/after/history-*。安装后 Core 在线，2 组，默认组 11 条。

- **2026-12-18 11:37:29 +08:00** 已去掉 `~/.config/herdr-core/templates/codex.md` 固定模型，`hc templates --json` 确认。新 helper 沿用用户手动设置的 Codex 模型及思考强度。

- **2026-12-18 11:34:33 +08:00** docs/skills/herdr-helper/scripts/launch.py 随技能安装在 ~/.agents/skills/herdr-helper，agy 共用。hc run 直接附带任务，最多并发 4 个，已查重，超时不重试。模拟三终端两轮，串行 3.275/3.376 秒，并行 1.130/1.174 秒，未实发模型。13 项测试通过。Codex 8 项、agy 6 项 MCP 无旧协作注册。按要求移除 task-orchestration 和技能引用。

- **2026-12-18 10:47:44 +08:00** HerdrTimeline.swift:1 按终端创建时间分行连线。~/.local/bin/hc 经 scripts/codex_mcp/hc_delivery.py 记录成功同组消息。原链接 hc.ferret-original。已装验签，9 项模拟与 Swift 通过，未实发。

- **2026-12-18 10:39:13 +08:00** 已启动 Herdr，关闭 agy 的 ferret-helpers MCP 与 skill，其他 6 项未变。~/.agents/skills/herdr-helper 已恢复，agy 同源链接。协作页 scripts/codex_mcp/herdr.py:1 只连在线 Core，按父子关系显示，限空闲发送，reply 显式回复。每 30 秒自动给活跃 Agent 开 keep，丢失后恢复对话依赖 OSC 7577。安装验签通过，备份 app/.cache/backup/Ferret.app-20261218-103856。实测 online、autoKeep 为真，14 个在线终端无活跃 Agent。5 项模拟、9 项 helper、Swift 回归通过。未实测真实续聊或发送。

- **2026-12-18 10:28:16 +08:00** 已签名安装并同步 agy Skill。HelperDashboard.swift 与 dashboard.py 展示最近 60 条留言，支持 to=user。desktop.py 禁自动启动，maintenance.py 定期清理残留。Swift 和 9 项 Python 测试见 log/trim-tests.log、.cache/trim/after/helpers-*。旧 MCP 停用。

- **2026-12-18 10:06:19 +08:00** 旧协作 MCP 的 client.py 按线程设置 approve，pool.py 默认 danger-full-access，wait.py 批量等待。ssh_gate.py 每主机 4 槽、冷启动单连接、断连冷却 8 秒。冷热并发各 8/8 通过，dispatch、SSH 与并发共 31 项通过。未用真实模型调用 remote_exec。
