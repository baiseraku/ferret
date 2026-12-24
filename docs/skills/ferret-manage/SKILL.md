---
name: ferret-manage
description: 通过本机 ferret-manage MCP 查询 Ferret 额度卡片和各 Codex 账号余量、切换已登记账号、列出服务器与镜像、创建远端目录的本地镜像、核对任务结果。也用于新电脑初始化、迁移或修复 Ferret 与 Herdr 启动配置。文件预览用 ferret-preview，镜像内远端读写用 ferret-remote。
---

# Ferret 管理

使用独立的 `ferret-manage` 工具。无需进入镜像根目录。工具缺失时检查 `codex mcp get ferret-manage` 或当前客户端的 MCP 配置。若返回 `start_or_update_ferret`，启动含管理接口的 Ferret.app。不要通过直接写 auth.json、账号库或应用配置来替代这些操作。

## 新电脑配置索引

用户要求初始化新 Mac、迁移或修复 Herdr 集成时，先读 `/Applications/Ferret.app/Contents/Resources/docs/NEW_MAC.md`，按文档核对依赖、安装技能、配置三种启动入口和 Codex 恢复 Hook，再逐项验收。无需预先启用 MCP。同目录的 `FERRET_GUIDE.md` 和 `AGENT_ADAPTERS.md` 分别说明日常操作和 Agent 适配。

## 额度与账号

- `ferret_quota` 默认返回菜单栏卡片。需要即时刷新时传 `force=true`。比较账号时传 `scope="codex"`，逐账号实时查询。分别报告各窗口的剩余百分比和重置时间，标注缓存、过期或失败，缺失值不能当作零。
- `ferret_accounts` 只查本机账号。按标签匹配唯一 ID，排除当前账号和未登记的 `__live__`。用户要求择优时结合所有有效窗口选择，说明依据。仅查额度时不切换。
- 明确要求切号才调用 `ferret_switch_account(accountId)`。这会走菜单栏切换流程，可能重启 Codex 桌面端、暂停和恢复受管终端。切换后用 `ferret_accounts` 复核 isActive，并转达恢复提示。

## 镜像

先用 `ferret_workspaces` 取得已保存的 host、镜像根和现有绑定。相同 host 与远端绝对路径已有镜像时直接返回 localPath。目标明确后调用 `ferret_create_workspace(host, remotePath, sandbox)`。只读用 read-only，默认 workspace-write。两者均禁止启动命令和终止任务，工作区写不限制读取范围。创建会在本机生成绑定、刷新规则并同步已启用的 Agent 配置。复查路径、实际 sandbox 和 docsWarning、agentWarning，不能据此断言远端文件已全部下载。

## 异步结果

记录写操作返回的 jobId。state 为 running 时每隔数秒调用 `ferret_job(jobId)`，直到 completed 或 failed。连接中断且丢失 ID 时不传参数查询最近任务，核对 operation 和实际账号或镜像。应用重启会清空记录。超过约 4 分钟仍无法确认时报告状态与 ID，避免重复提交。遇恢复阻塞或部分失败时检查 Ferret 对应面板。
