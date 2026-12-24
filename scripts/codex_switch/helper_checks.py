"""Read-only preflight shared by the dispatcher and the actual Herdr process."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

from remote_mcp.agents.config_io import Transaction, json_object
from remote_mcp.agents.formats import toml_config as toml
from remote_mcp.agents.formats.json_config import object_at
from remote_mcp.agents.manager import Manager

AGENTS = {"codex": "codex", "agy": "antigravity", "mcode": "minimax"}
SERVICES = {
    "ferret-remote": ("mcp", "remote_info"),
    "ferret-manage": ("manage", "ferret_workspaces"),
    "ferret-preview": ("preview", "preview_list"),
}


def requirements(value, mirror):
    if not isinstance(value, list) or any(not isinstance(x, str) or x not in SERVICES for x in value):
        raise ValueError("require_mcp 须为数组，仅支持 " + "、".join(SERVICES))
    if not mirror and "ferret-remote" in value:
        raise ValueError("ferret-remote 需要从已登记的镜像或其子目录启动")
    return list(dict.fromkeys((["ferret-remote"] if mirror else []) + value))


def workspace(cwd, config=None):
    manager = Manager(config)
    records = json_object(Transaction().read(manager.config_path)).get("workspaces", [])
    if not isinstance(records, list):
        raise ValueError("Ferret 工作区配置无效")
    by_path = {}
    for record in records:
        path = record.get("localPath") if isinstance(record, dict) else None
        if isinstance(path, str) and path:
            by_path.setdefault(Path(path).expanduser().resolve(), []).append(record)
    for root in (cwd, *cwd.parents):
        matches = by_path.get(root, [])
        if not matches and not any((root / ".ferret" / f).is_file() for f in ("binding.json", "meta.json")):
            continue
        mirror, issue = manager.inspect_mirror(str(root))
        if (issue or len(matches) != 1 or matches[0].get("id") != mirror.id
                or matches[0].get("sandbox", mirror.sandbox) != mirror.sandbox):
            raise ValueError(f"镜像绑定缺失、未登记或身份不一致，请在 Ferret 核对 {root}")
        return mirror
    return None


def trust(agent, adapter, cwd, tx):
    if agent == "agy":
        settings = adapter.context.home / ".gemini/antigravity-cli/settings.json"
        trusted = json_object(tx.read(settings)).get("trustedWorkspaces")
        if isinstance(trusted, list) and str(cwd) in trusted:
            return "trusted"
    if agent == "codex":
        path = adapter.context.user_dir(".codex", "CODEX_HOME") / "config.toml"
        section = ()
        levels = {}
        for _, _, raw in toml._statements(toml._newline_document(tx.read(path))):
            line = toml._strip_comments(raw).strip()
            if line.startswith("["):
                section = toml._keys(line.strip("[]").strip())
            elif len(section) == 2 and section[0] == "projects":
                field = toml.FIELD.fullmatch(line)
                if field and toml._keys(field["key"]) == ("trust_level",):
                    levels[section[1]] = toml._decode(field["value"].strip())
        for folder in (cwd, *cwd.parents):
            if str(folder) in levels:
                level = levels[str(folder)]
                return level if folder == cwd or level == "untrusted" else "unknown"
    return "unknown"


def codex_entry(fields):
    # The settings editor preserves unknown fields as None. Decode tool lists
    # separately so a denied probe cannot appear usable on Python 3.9.
    entry = toml._values(fields)
    for key, raw, *_ in fields:
        if key in ("enabled_tools", "disabled_tools"):
            if not toml.ARGS.fullmatch(raw):
                raise ValueError(f"无法解析 Codex 的 {key}")
            entry[key] = [toml._decode(m[0]) for m in re.finditer(toml.STRING, raw)]
    return entry


def tool_allowed(entry, name):
    tool = SERVICES[name][1]
    for key in ("enabled_tools", "includeTools", "disabled_tools", "excludeTools"):
        if key not in entry:
            continue
        items = entry[key]
        if not isinstance(items, list) or not all(isinstance(item, str) for item in items):
            return False
        if (tool in items) != (key in ("enabled_tools", "includeTools")):
            return False
    return True


def configured(component, cwd, tx):
    # A project entry can shadow a working global one. Do not execute arbitrary
    # commands from project files, even when they have a familiar server name.
    for scope in ("project", "global"):
        target = component.target(scope, cwd, tx)
        data = tx.read(target.path)
        if isinstance(target, toml.TomlMCP):
            header, fields = toml._mcp_statements(toml._newline_document(data), component.name)
            if header is None:
                continue
            entry = codex_entry(fields)
            enabled = entry.pop("enabled", True)
        else:
            entries = object_at(json_object(data), target.parents)
            if target.key not in entries:
                continue
            entry = entries[target.key]
            if not isinstance(entry, dict):
                raise ValueError(f"{component.name} 配置无效，请检查 {target.path}")
            enabled = entry.get("enabled", True) is True and entry.get("disabled", False) is False
        if not tool_allowed(entry, component.name):
            raise ValueError(f"{component.name} 验收工具 {SERVICES[component.name][1]} 被限制，请检查 {target.path}")
        allowed = component.agent.context.script_paths(component.relative_script, component.script)
        if (enabled is not True or entry.get("command") != target.value["command"]
                or entry.get("args") not in [["-u", path] for path in allowed] or "url" in entry or "serverUrl" in entry
                or entry.get("type", "stdio") != "stdio"):
            raise ValueError(f"{component.name} 已禁用或启动命令不匹配，请检查 {target.path}")
        return scope
    raise ValueError(f"未配置 {component.name}，请检查 Ferret 设置中的 Agent 集成")


def probe(component):
    # The remote service is stdio-only. Its remote_info writes an audit event,
    # so leave that call to the actual helper. Never open SSH or auto-launch UI.
    name = component.name
    tool = SERVICES[name][1]
    requests = [dict(id=1, method="initialize", params={"capabilities": {}}),
                dict(method="notifications/initialized"), dict(id=2, method="tools/list")]
    if name != "ferret-remote":
        requests.append(dict(id=3, method="tools/call", params=dict(name=tool, arguments={})))
    payload = "".join(json.dumps(dict(req, jsonrpc="2.0")) + "\n" for req in requests)
    try:
        proc = subprocess.run(["/usr/bin/python3", "-I", "-B", "-u", str(component.script)],
                              env=dict(os.environ, FERRET_PREVIEW_AUTO_LAUNCH="0"),
                              input=payload.encode(), capture_output=True, timeout=6, check=True)
        replies = [json.loads(line) for line in proc.stdout.splitlines()]
        results = {row["id"]: row["result"] for row in replies}
        if results[1]["serverInfo"]["name"] != name or tool not in {t["name"] for t in results[2]["tools"]}:
            raise ValueError()
        if name != "ferret-remote" and results[3].get("isError") is not False:
            raise ValueError()
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, AttributeError):
        raise ValueError(f"{name} 无法启动或连接，请检查 Ferret 服务、脚本与本机 IPC 权限") from None


def check(agent, cwd, required, checked=None):
    if not required:
        return []
    adapter = Manager().adapters[AGENTS[agent]]
    tx = Transaction()
    warnings = []
    pending = {}
    level = None
    for name in required:
        component = adapter.component(SERVICES[name][0])
        scope = configured(component, cwd, tx)
        if scope == "project" and level is None:
            level = trust(agent, adapter, cwd, tx)
            if level == "untrusted":
                raise ValueError(f"{agent} 项目未受信任，请由用户确认 {cwd}")
            if level != "trusted":
                warnings.append(f"{agent} 无法预先确认项目信任，请留意授权提示")
        if checked is None or name not in checked:
            pending[name] = component
    if len(pending) == 1:
        probe(next(iter(pending.values())))
    elif pending:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=len(SERVICES)) as pool:
            list(pool.map(probe, pending.values()))
    if checked is not None:
        checked.update(pending)
    return warnings


def scope_key(agent, cwd, mirror):
    # Do not publish user directory paths in Herdr labels. Detect a stale Core
    # environment (different CODEX_HOME, MiniMax profile or mirror binding).
    context = Manager().context
    home = {"codex": (".codex", "CODEX_HOME"),
            "mcode": (".minimax", "MINIMAX_DATA_DIR", "MAVIS_DATA_DIR"),
            "agy": (".gemini",)}[agent]
    identity = [agent, str(cwd), str(context.user_dir(*home)), mirror.metadata() if mirror else None]
    return hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()


def verify_runtime(agent, labels):
    requested = labels.get("ferret.mcp", "")
    if not isinstance(requested, str) or not requested:
        raise ValueError("MCP 启动标签无效")
    cwd = Path.cwd()
    if not shutil.which(agent):
        raise ValueError(f"Herdr 的 PATH 中找不到 {agent}")
    mirror = workspace(cwd)
    required = requirements(requested.split(","), mirror)
    if (mirror and mirror.mirror_dir != cwd) or scope_key(agent, cwd, mirror) != labels.get("ferret.scope"):
        raise ValueError("Herdr 运行目录、配置目录或镜像绑定已变化")
    check(agent, cwd, required)
    return required


def acceptance(required, mirror, parent):
    if not required:
        return ""
    calls = []
    for name in required:
        if name == "ferret-remote":
            path = json.dumps(str(mirror.mirror_dir), ensure_ascii=False)
            calls.append(f"ferret-remote 调用 remote_info(workspace={path})，核对 mirrorPath、id={json.dumps(mirror.id)} 和 sandbox={mirror.sandbox}")
        else:
            calls.append(f"{name} 调用 {SERVICES[name][1]}({{}})")
    return ("执行任务前必须在当前会话发现并实际调用以下只读工具（含延迟工具），全部成功才继续。"
            + "。".join(calls) + "。任一工具缺失、拒绝、返回错误或绑定不符，立即停止任务，用 hc send "
            + parent + " 报告 MCP_BLOCKED、服务名和脱敏原因，无法发送则在终端明确显示。"
            "禁止自行提权、改配置或绕过工具。成功时在最终简报注明已验证的服务，不转发检查内容。\n")
