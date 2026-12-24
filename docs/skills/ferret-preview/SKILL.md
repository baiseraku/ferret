---
name: ferret-preview
description: 在 CLI/TUI 对话中生成、分析或提及图片、PDF、HTML/SVG 报告、可视化图表或需图形审阅的文件时，按需自动调用 ferret-preview MCP（preview_show / preview_list / preview_close）在桌面弹出 Ferret 悬浮预览面板。支持本机文件、Ferret 镜像缓存文件与远端文件；普通代码修改或简短文本问答无需调用。
---

# Ferret 文件预览（`ferret-preview` MCP）

当运行在无法直接显示图片或 PDF 的 CLI/TUI 环境中，且当前会话已提供 `ferret-preview` MCP 工具（`preview_show`、`preview_list`、`preview_close`）时，按需自动把关键可视化产出推送到 Ferret 悬浮预览面板，让用户在终端内继续对话的同时直观查看文件。

## 远端文件的本地缓存

仅在启用文件预览且确实需要展示或交付文件时拉取。普通回复、代码修改说明和文件清单直接写远端相对路径。

- 打开预览面板时，直接向 `preview_show` 传远端相对路径，由它拉取到镜像的 `cache/`，不要再调用一次 `remote_cache_pull`。
- 回复中需要可点击的文档、PDF、代码、表格链接或内嵌图片时，先复用本次 `preview_show` 返回的 `localPaths` 或 `remote_write`、`remote_edit` 返回的最新 `localPath`。没有有效副本时，用 `remote_cache_pull(workspace=镜像绝对路径, paths=[远端相对路径])` 仅拉取要展示的文件。
- 使用返回的 `localPaths` 映射中的本机绝对路径生成链接 `[名称](<localPath>)` 或图片 `![说明](<localPath>)`。发生冲突或未返回路径时，说明原因并保留本地修改，不强制覆盖，不把远端路径做成链接。

## 何时调用

**应该主动调用 `preview_show`：**
- 刚生成或更新了需要用户检视的图表、截图、图片或矢量图（`.png`、`.jpg`、`.webp`、`.gif`、`.svg`）。
- 刚生成、渲染或定位到需要用户阅读的 PDF、HTML 报告、实验图表或结构化文档（长 `.md`、`.csv` 等）。
- 在 Ferret 远端镜像中产出了图片、PDF 或 HTML，且用户需要查看结果（直接传远端相对路径即可自动拉取并展示）。
- 用户明确要求“看看图/PDF/报告”“对比前后效果”“打开预览”或追问某一页内容。

**不要调用（避免打扰）：**
- 普通源码编辑、配置调整、命令日志排查或简短文字问答。
- 未产生需要目视核对的产出时不要主动弹窗。
- 严禁尝试预览凭据、私钥或环境密钥文件（如 `~/.ssh/*`、`auth.json`、`.credentials.yaml`、`.env*`、`*.pem`、`*.key`）。
- 单次不要把几十个中间文件一股脑推过去；只挑最关键的 1–6 个结果文件（硬上限 24 个）。

## 调用约定

先确认当前工具列表中存在 `preview_show`。若未启用该 MCP，正常给出本机可点击路径即可，不要报错阻断任务（必要时可提示用户在 Ferret 主窗口 → **Agent 集成管理** 开启对应 Agent 的「文件预览 MCP」）。

### 1. 构造 `preview_show` 参数

```json
{
  "items": [
    {
      "path": "figures/latency.png",
      "source": "auto",
      "title": "延迟分布图",
      "caption": "优化后 P95 从 180 ms 降至 112 ms"
    },
    {
      "path": "report/summary.pdf",
      "source": "auto",
      "title": "实验报告",
      "caption": "关键消融对比见第 3 页",
      "page": 3
    }
  ],
  "mode": "append",
  "focus": false
}
```

- **`path` 与 `source`**：
  - 本机文件：传绝对路径或相对当前工作区路径，`source` 用默认 `"auto"`（或 `"local"`）。
  - 镜像缓存文件：传镜像 `cache/` 下的绝对路径，`"auto"` 会自动识别并保留远端刷新能力。
  - 远端文件：当前目录位于 Ferret 镜像内时直接传远端相对路径（`"auto"` 自动走缓存拉取）；若当前目录不在镜像内，显式传 `workspace`（镜像绝对路径或 workspace ID）并设 `source: "remote"`。
  - **远端文件被重新生成或覆盖时**：务必传 `"refresh": true`，强制拉取最新副本而不是复用旧缓存。
- **`title` 与 `caption`（图注）**：
  - 给每个文件写清晰、信息密度高的 `caption`（图注），解释图表含义、关键数据结论或本轮改动重点。预览窗会在页面底部以可随时隐藏的液态玻璃悬浮图注展示（`⌘I` 切换显隐，长图注自动可滚动）。
- **`page`（仅 PDF）**：
  - 讨论 PDF 指定页时务必传 1-based `page`（如 `3`），预览窗会自动跳到该页。
- **`mode`**：
  - 同任务的连续多轮对比或迭代出图：用默认 `"append"`（同一路径重复推送会自动原地热更新，不会产生重复条目）。
  - 切换到完全无关的新主题，或用户要求“只看这几个”：传 `"replace"`（仅替换当前对话分组，不会覆盖其他并行对话的预览）。
- **`group`（可选）**：
  - 默认按当前对话自动隔离分组（自动携带项目名与客户端名），通常无需手传。仅当需要在同一对话内拆分专题分组或显式指定标签时传 `"group": "实验A"`。
- **`focus`**：
  - 默认保持 `false`（静默浮置到前台但不抢终端键盘焦点，用户可继续打字）。
  - 仅在用户明确说“切过去看/聚焦预览窗”时传 `true`。

### 2. 查询与关闭

- 需要确认当前对话的预览文件或顺序时，调用只读 `preview_list`（传 `{"allSessions": true}` 可查看所有对话汇总）。
- 用户要求收起或清空当前对话预览时，调用 `preview_close`（清空当前对话传 `{"clear": true}`，不误删其他对话；清空所有对话传 `{"clear": true, "allSessions": true}`；仅隐藏传 `{"clear": false}`）。

## 失败与降级

- 体积上限：图片、HTML、SVG、Markdown 与文本单文件上限 25 MiB；PDF 与通用预览上限 100 MiB。超限时不要反复重试，直接向用户说明体积超限并给出路径。
- 若 `preview_show` 返回 `ok: false`（例如 Ferret 未运行且自动拉起超时），直接复用响应中的 `localPaths` 向用户提供本机路径并简短告知状态，不循环重试。
- 回复用户时用一句话说明已在 Ferret 预览面板中展示哪些文件（及 PDF 页码），不必重复粘贴长路径列表。
