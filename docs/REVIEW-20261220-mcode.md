# Ferret 全项目静态审查 · 2026-12-20

Herdr 受管 mcode 会话 t4hvr，状态栏确认 DeepSeek-Flash-1214、Effort max，耗时 14 分 7 秒。独立审查按当前工作树开展，包含未提交改动。以下按主 Agent 复核后的优先级整理。行号对应审查时的源码。

## 建议先处理

| 项目 | 触发条件和后果 | 依据和建议 |
|---|---|---|
| Qwen 控制令牌的传输 | 配置允许 HTTP，控制请求带 X-Auth-Token。若在不可信网络上通过明文 HTTP 直接访问，令牌可能泄露。未读取实际令牌、发请求或验证 ATS 放行行为。 | app/src/QwenControl.swift:68–92、app/scripts/build.sh:113–121。构建中例外针对单个地址。默认要求 HTTPS，迁移中继后移除例外，测试拒绝非本机明文地址。 |
| 镜像“工作区写”的实际范围 | 此模式限制文件写入类工具的路径，但允许执行远端命令，命令的实际权限取决于远端账户。不能依靠该选项隔离其他目录。 | scripts/remote_mcp/binding.py:220、remote_ops.py:164、app/src/RemoteDirPickerController.swift:3。在选择模式时明确命令权限。需要强隔离时由远端实施，或单独控制命令执行。 |
| Codex 切号中认证文件变化 | 守护进程重启期间目标账号凭据刷新，首次切换报 live_changed，后续常规恢复可能报 recovery_conflict。界面没有在该分支设置 pendingRecovery，用户可能看不到重试入口。 | scripts/codex_switch/vault.py:300–322、344–374、398–415，app/src/CodexSwitchCoordinator.swift:224–231，app/tests/test_codex_switch.py:219。保留冲突保护，同账号且来源快照匹配时引导已有 retry_pending，异账号必须停止。 |

## 旧版 agy 协作服务

- scripts/codex_mcp/pool.py:106、client.py:147–156、server.py:36–37 与 docs/skills/ferret-helpers/SKILL.md:21 一致，旧版新建 Codex 子代理默认完全访问并关闭审批。建议降低默认权限并要求显式选择。该默认值不适用于这次使用的 Herdr 统一启动器。本机 agy 全局、Ferret 项目及四个镜像的标准配置中均未发现 ferret-helpers 或 ferret-codex 注册。
- scripts/codex_mcp/server.py:200–204 取出 team 后，给非用户收件人的消息没有传递 team；mail.py 的 agy 发送分支允许跨组。需明确 agy 是否应跨组管理，若按组隔离，在投递前核对归属。未实测跨组投递。

## 可靠性和性能

- scripts/codex_switch/sessions.py:279–282、297–312、376–379 将暂停记录与活动记录分开。已确认启动器消失的暂停记录会跳过本次发现，也不会进入活动记录清理。建议只在明确进程已退出且登记未变化时清理，保留无权探测的记录。
- scripts/codex_switch/login_flow.py:198–205 调用 vault.py:448–459，在已有未完成事务时可能将恢复错误统一显示为 enroll_failed。保留可操作的错误类别。
- app/src/CodexParentNotifier.swift:47–72 清理过期发送记录时未同步清理界面摘要。换号或切换开关会重置，但同一账号跨周期可能仍显示旧收件人。
- scripts/codex_mcp/dashboard.py:82–86 未统一处理入口异常，异常时可能缺少供 Swift 解析的 JSON。建议返回脱敏错误码。
- scripts/remote_mcp/mirror_docs.py:121–154 在目录锁内逐文件请求远程元数据和正文。高延迟下会拉长锁等待。建议批量读取并在写回前重新验证本地内容，测量锁等待和并发编辑冲突。
- app/src/HelperDashboard.swift:4–10、163–174、230 在可见时每 5 秒触发刷新，走独立 Python 进程。建议测量空闲 CPU 和唤醒次数，再考虑空闲退避或事件通知。本轮没有测出节省幅度。
- scripts/remote_mcp/remote_ops.py:82、134 与 remote_helper.py:80 对读取量、搜索量和时间等缺少统一上限。建议增加边界和分页测试。

## 待实测或低优先级

- app/src/WorkspaceClient.swift:264–279 已有独立进程组时会终止整组，否则只终止直接子进程。需实测超时后 SSH 子进程是否残留。
- 脚本参数中的前导短横线账号标签、镜像说明标记异常时缓存推送的错误提示、SSH 冷却错误分类、提醒账本已有目录权限、预览批注隐藏状态跨项保留均需定向测试。
- app/scripts/install.sh 有验签和完整资源目录比对，但显式必需文件清单覆盖有限。可增加关键启动入口和 Skill 的缺失测试。

## 复核后不计为已确认缺陷

- 缺少 ferret.scope 时，helper_checks.verify_runtime 会先比较范围并抛出 ValueError，未到 helper_options.py:36 的直接取值。没有证据支持未捕获 KeyError。
- CodexQuota 在 scripts/remote_mcp/agents/codex.py:54 覆盖了通用的 15 秒，实际为 18 秒。慢网超时需要实测。
- 项目位于普通本地目录，本次没有要求 ferret-remote。未调用 remote_info 符合现行规则。

## 覆盖边界

审查涉及 Swift 界面、设置与技能、额度、账号、恢复、本地模型、预览、镜像、各 MCP、Herdr、三种 Harness、构建安装脚本和测试。部分 Swift 文件和文档按差异或重点抽查，包括 AppDelegate、QuotaLegacy、ProxyHealth、PreviewPanelController 和部分指南。工作区类型实际位于 Configuration.swift:73、WorkspaceAgentModels.swift 等文件。未逐行审完所有文件，未构建、跑测试、连接远端或做真实切号。以上为静态复核，未修改产品代码。
