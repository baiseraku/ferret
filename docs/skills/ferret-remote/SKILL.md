---
name: ferret-remote
description: 在已绑定的 Ferret 镜像内使用 ferret-remote MCP 查看或修改远端文件、运行远端任务、拉取与推送缓存。新建镜像、切换账号和查询额度用 ferret-manage。
---

# 在 Ferret 镜像中工作

先读镜像项目规则并用 `remote_info` 确认远端根目录和 sandbox。多个镜像时显式指定 `workspace` 为本机镜像根。遵守镜像权限，工具不可用时检查 Ferret 设置中的远程工作区开关和项目授权。

- 相对路径从远端根目录算起。用 `remote_list_dir`、`remote_stat`、`remote_search` 定位，用 `remote_read` 分段读文本，offset 从 0 起。
- 用 `remote_edit` 精确替换已核对的文本，`remote_write` 会写入整个文件。写后从远端复读验证。
- 仅 full-access 镜像允许执行命令或终止任务。workspace-write 限制文件写入路径，不隔离读取。禁止自行提权或改用 SSH。
- 在授权范围内用 `remote_exec` 运行命令，子目录用 subdir。预计超过 30 秒时传 background=true，再用 `remote_job(action="status", job_id=...)` 查看进度和退出状态。
- 普通回复直接写远端相对路径，提及文件无需下载。仅在用户要求下载或任务需要本地副本时用 `remote_cache_pull(paths=[...])`。缓存编辑不会自动上传。明确需要上传时才用 `remote_cache_push`，遇冲突先核对双方版本。预览按已启用的 ferret-preview 技能操作。
