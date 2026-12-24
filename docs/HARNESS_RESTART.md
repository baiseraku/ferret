# agy 和 mcode 重启评估

2026-12-25 起，Studio 通过 [dormancy.py](../scripts/codex_switch/dormancy.py) 请求本机受管主对话休眠和唤醒。Codex 沿用常驻启动器，切号恢复列表排除已休眠的对话。agy 和 mcode 需要通过新版 [agent_launcher.py](../scripts/codex_switch/agent_launcher.py) 启动。[agent_history.py](../scripts/codex_switch/agent_history.py) 核对 CLI 持有的 agy 锁文件或 mcode 历史、标题和会话 ID。仅停止当前客户端，不终止共享服务。

安装 Ferret 后，mcode 需要运行 `/usr/bin/python3 -I -B /Applications/Ferret.app/Contents/Resources/codex_switch/mcode_session.py --install` 登记用户级 SessionStart。验证可运行 `/usr/bin/python3 -B -m unittest app.tests.test_dormancy`。

## 早期评估

2026-12-20 在本机检查 agy 1.6.1、mcode 0.8.9。当时两个入口只登记进程。

| 项目 | agy | mcode |
| --- | --- | --- |
| 按 ID 恢复 | `agy --conversation <id>` | `mcode --session <id>` |
| 会话登记 | 新对话首次交互回报 conversationId，含实例和终端标识。恢复旧对话时未见重复回报 | 用户级 SessionStart 在首次交互回报 session_id。未继承实例和终端标识，实测可按父进程匹配 |
| 保留的上下文 | 工作目录、项目、服务模式、模型、effort | 工作目录、Runtime 数据目录、profile、含思考强度的完整模型 ID |
| 特殊情况 | 只重启终端客户端，不能停止其他终端共用的服务 | 不传 ID 会进入会话选择界面，不能以此认定恢复成功 |

## 2026-12-20 交互验证

通过已安装的 Ferret 启动器在同一临时目录启动真实 CLI，使用伪终端和测试用 HC_TERMINAL_ID。只对新建的探针进程执行退出。未在真实 Herdr 父子终端中进行原地热重启，也未修改产品代码。事件摘要见本机 `.cache/restart-check/events` 和 `.cache/restart-check/chain`。

- agy 默认模式与显式 --server 模式的两条新对话都有各自的 conversationId、FERRET_AGENT_INSTANCE_ID、HC_TERMINAL_ID。按 ID 分别恢复后，界面分别显示原标记 A7391、A8422。第一条恢复后继续发送一轮也未触发 SessionStart，第二条执行 /new 并发送首条消息才回报新 ID。应保留启动时指定的 ID，不能据此声称已核验恢复成功。
- mcode 在项目级 Hook 单独存在时未收到事件，原因尚未确定。改用临时 MINIMAX_DATA_DIR 内的用户级 Hook 和本机模拟模型，两个同目录交互终端分别得到不同 ID。较早的 ProbeM2 退出后按 ID 重新打开，显示正确标题，下一轮回报相同 ID 和 resume。另一终端 /new 后首轮回报新 ID 和 clear。
- mcode 的 startup、clear、resume 各取一个样本，Hook 父进程分别匹配登记的 CLI 子进程，且上一级为对应的 Ferret 启动器。额外 shell 包装、共享服务或版本变化可能改变进程树。应复核存活状态、进程代次和唯一性，验证失败时禁止猜测。
- 两者均需覆盖首次交互前的空白窗口及 /new 后尚未发送消息时旧 ID 失效的问题。未验证超时、异常退出、切换其他已有对话及丢失 Hook 时的兜底。

## 需要补齐

1. 将 `scripts/codex_switch/agent_launcher.py` 的 `supervise` 从等待子进程退出改成常驻管理。复用 launcher.py 的控制通道、用户身份核验与超时处理。暂停时保留终端、父子关系和实例 ID。重新启动只传允许的参数，避免重放原任务。
2. 在远端镜像 Hook 之外增加独立的本机登记路径。参考 `scripts/codex_switch/session_hook.py`，按实例、代次、会话 ID 和目录登记。验证新建或切换会话后旧事件无法覆盖新记录。只保存恢复所需字段。
3. 以 Herdr 地址、前台 PID、登记的子进程和空闲状态复核目标。缺少确切 ID 时禁用恢复，不能按目录推断最近一次对话。禁止用 `--continue` 猜测。原进程退出后再按 ID 启动，核对新进程登记和回报的会话 ID。失败时保留重试入口。
4. 分别暴露查询与重启操作，独立于 Codex 切号。面板显示可恢复、忙碌、未受管、缺少会话标识等状态。旧版常驻启动器需要用户下次重新打开终端后才具备控制能力。

验收应包括同目录双会话、同一父终端下的多个 Helper、运行中拒绝停止、切换会话、退出超时、恢复失败重试。优先补测 agy 恢复后的独立确认方式与 mcode 在不同启动方式下的进程归属。
