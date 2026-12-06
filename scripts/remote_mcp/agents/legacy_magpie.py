"""Plan removal of only the old Ferret assignments from Magpie's v0.1 library."""

from pathlib import Path
import re

from .base import Context, HOOK_REL
from .config_io import AgentError, Transaction, absolute, json_bytes, json_object
from .legacy_projections import (GUARD, RESOURCES, SERVER, conflict, global_projections,
                                 guard_command, known_scripts, mirror_projections, old_server)


HOOK_NAME = re.compile(r"ferret-remote-guard(?:-[1-9][0-9]*)?\Z")
ALIASES = {"agy": "antigravity", "antigravity": "antigravity", "dsh": "dsh",
           "dsh-tui": "dsh", "codex": "codex", "minimax": "minimax",
           "minimax-code": "minimax", "zcode": "zcode", "claude": "claude"}


def _detail(code="OK", message=""):
    return {"code": code, "message": message, "runtimeState": "unknown"}


def _result(agent, outcome, code="OK", message="", mirror=None):
    return {"agentId": agent, "mirrorPath": mirror, "outcome": outcome, "detail": _detail(code, message)}


def _failed(error, agent=None, mirror=None):
    return _result(agent, "failed", error.code, str(error), mirror)


def _map(value):
    if not isinstance(value, dict):
        raise conflict()
    return value


def _list(value):
    if not isinstance(value, list):
        raise conflict()
    return value


def _hook_name(value):
    return isinstance(value, str) and HOOK_NAME.fullmatch(value) is not None


def _names(values):
    return {ALIASES[name] for name in _list(values) if isinstance(name, str) and name in ALIASES}


def _own_plugin(row, hook_file):
    roots = {Path(hook_file).parent.parent, RESOURCES / "remote_plugin",
             Path(__file__).absolute().parents[2] / "remote_plugin"}
    source = row.get("source")
    # A plugin that acquired components outside this guard is left with its owner.
    return (isinstance(source, str) and Path(source) in roots
            and all(_hook_name(name) for name in _list(row.get("hooks", [])))
            and all(not row.get(key) for key in ("skills", "mcp", "servers", "subagents", "commands", "rules")))


def _prune_top(library, constraints, scripts, root, hook_script):
    keep = {}
    agents = set()
    for key in ("mcp", "hooks", "plugins"):
        rows = _list(library.get(key, []))
        remaining = []
        for raw in rows:
            row = _map(raw)
            name = row.get("name")
            match = (name == SERVER if key == "mcp" else name == GUARD if key == "plugins"
                     else row.get("bundle") == GUARD or _hook_name(name))
            if not match:
                remaining.append(raw)
                continue
            if key == "mcp":
                owned = old_server(row, scripts) and row.get("local", True) is True
            elif key == "hooks":
                owned = _hook_name(name) and row.get("bundle") == GUARD and guard_command(row.get("command"), root)
            else:
                owned = _own_plugin(row, hook_script)
            if not owned:
                constraints.append(conflict())
                remaining.append(raw)
                agents.update(_names(row.get("agents", [])))
                continue
            # Plugin agent targets can include Agents with no Ferret projection.
            if key != "plugins":
                agents.update(_names(row.get("agents", [])))
        if remaining != rows:
            keep[key] = remaining
    return keep, agents


def _remove_values(value, matches):
    return [item for item in _list(value) if not matches(item)]


def _prune_map(record, key, names):
    current = _map(record.get(key, {}))
    remaining = {k: value for k, value in current.items() if not names(k)}
    if remaining != current:
        record[key] = remaining


def _prune_array(record, key, matches):
    current = _list(record.get(key, []))
    remaining = _remove_values(current, matches)
    if remaining != current:
        record[key] = remaining


def _written_hooks(row):
    return [entry for entry in _list(row) if isinstance(entry, dict) and _hook_name(entry.get("name"))]


def _prune_applied(library, refs, agents, failures):
    for name, raw in _map(library.get("applied", {})).items():
        record = _map(raw)
        mcp = SERVER in _list(record.get("mcp", []))
        hooks = _written_hooks(record.get("hooks", []))
        agent = ALIASES.get(name)
        if mcp or hooks:
            if agent is None or agent == "claude":
                error = AgentError("LEGACY_UNSUPPORTED", "旧 Ferret 全局投影使用了未核实的 Agent 格式。")
                failures.append(_failed(error, agent))
                continue
            agents.add(agent)
            claimed, records = refs.get(agent, (False, []))
            refs[agent] = (claimed or mcp, [*records, *hooks])
        _prune_array(record, "mcp", lambda item: item == SERVER)
        _prune_array(record, "hooks", lambda item: isinstance(item, dict) and _hook_name(item.get("name")))
        for key in ("startup", "calls", "toolsOff"):
            _prune_map(record, key, lambda item: item == SERVER)


def _project_claims(row):
    wrote = _map(row.get("wrote", {}))
    hooks = _map(row.get("hookRecs", {}))
    refs = {
        "written": {path for path, names in wrote.items() if SERVER in _list(names)},
        "hooks": {name: _written_hooks(records) for name, records in hooks.items()},
        "servers": _names(_map(row.get("servers", {})).get(SERVER, [])),
        "blocked": SERVER in _list(row.get("codexOff", [])),
    }
    claimed = (refs["written"] or any(refs["hooks"].values()) or refs["servers"] or refs["blocked"]
               or GUARD in _map(row.get("plugins", {}))
               or any(_hook_name(name) for name in _map(row.get("hooks", {})))
               or SERVER in _map(row.get("serversOff", {}))
               or any(SERVER in _map(prior) for key in ("startup", "calls")
                      for prior in _map(row.get(key, {})).values()))
    return refs if claimed else None


def _prune_project(row):
    for key in ("servers", "serversOff"):
        _prune_map(row, key, lambda name: name == SERVER)
    _prune_map(row, "plugins", lambda name: name == GUARD)
    _prune_map(row, "hooks", _hook_name)
    _prune_array(row, "codexOff", lambda name: name == SERVER)
    for key, matches in (("wrote", lambda item: item == SERVER),
                         ("hookRecs", lambda item: isinstance(item, dict) and _hook_name(item.get("name")))):
        for name in tuple(_map(row.get(key, {}))):
            _prune_array(row[key], name, matches)
    for key in ("startup", "calls"):
        for values in _map(row.get(key, {})).values():
            if isinstance(values, dict):
                values.pop(SERVER, None)


def _project_refs(rows, mirrors, refs, agents, library_only, failures):
    for raw in _list(rows):
        project = _map(raw)
        claim = _project_claims(project)
        if claim is not None:
            path = project.get("dir")
            if not isinstance(path, str):
                raise conflict()
            mirror = absolute(path)
            if mirror not in mirrors:
                library_only.add(mirror)
            else:
                files = mirror_projections(mirror)
                known_paths = {str(item.path.relative_to(mirror)): item.agent for item in files if item.kind != "hooks"}
                hook_agents = {item.agent for item in files if item.kind == "hooks"}
                claimed_hooks = {ALIASES.get(name) for name, values in claim["hooks"].items() if values}
                agents.update(claim["servers"] | (claimed_hooks - {None}))
                agents.update(known_paths[name] for name in claim["written"] if name in known_paths)
                if claim["blocked"]:
                    agents.add("codex")
                if mirror in refs:
                    failures.append(_failed(conflict(), mirror=str(mirror)))
                refs[mirror] = claim
                if not claim["written"].issubset(known_paths) or not claimed_hooks.issubset(hook_agents):
                    error = AgentError("LEGACY_UNSUPPORTED", "镜像包含未核实格式的旧 Ferret 投影。")
                    failures.append(_failed(error, mirror=str(mirror)))
            _prune_project(project)
        _project_refs(project.get("trees", []), mirrors, refs, agents, library_only, failures)


def _projection_claim(projection, global_refs, projects):
    if projection.mirror is None:
        claimed, records = global_refs.get(projection.agent, (False, []))
        return claimed, records, False
    path = Path(projection.mirror)
    claim = projects.get(path)
    if not claim:
        return False, [], False
    records = [r for agent, values in claim["hooks"].items() if ALIASES.get(agent) == projection.agent for r in values]
    claimed = str(projection.path.relative_to(path)) in claim["written"] or projection.agent in claim["servers"]
    return claimed, records, claim["blocked"] and projection.agent == "codex"


def _plan(home, mirrors, mcp_script, hook_script):
    root = home / ".config/magpie"
    library_path = root / "library.json"
    tx = Transaction()
    agents, failures = set(), []
    scripts = known_scripts(mcp_script)
    hook_paths = Context(home, {}, mcp_script, hook_script).script_paths(HOOK_REL, hook_script)
    projects, global_refs = {}, {}
    library_only = set()
    library_changed = False
    try:
        before = tx.read(library_path)
        library = json_object(before)
        conflicts = []
        updated, agents = _prune_top(library, conflicts, scripts, root, hook_script)
        failures.extend(_failed(error) for error in conflicts)
        original = json_bytes(library)
        library.update(updated)
        _prune_applied(library, global_refs, agents, failures)
        _project_refs(library.get("projects", []), set(mirrors), projects, agents, library_only, failures)
        proposed = json_bytes(library)
        library_changed = proposed != original
    except AgentError as error:
        return tx, agents, [*failures, _failed(error)], [], projects
    if library_changed:
        tx.write(library_path, proposed)
    changes = []
    if library_changed:
        changes.append(_result(None, "applied", "LEGACY_LIBRARY", "解绑旧 Ferret 库引用。"))
    changes.extend(_result(None, "applied", "LEGACY_LIBRARY_ONLY", "镜像未登记或绑定无效，仅清理旧库记录。",
                           str(path)) for path in sorted(library_only))
    candidates = []
    try:
        candidates.extend(global_projections(home))
    except AgentError as error:
        failures.append(_failed(error, "dsh"))
        agents.add("dsh")
    for path in mirrors:
        candidates.extend(mirror_projections(path))
    for projection in candidates:
        claimed, records, blocked = _projection_claim(projection, global_refs, projects)
        try:
            # An unreadable unrelated config matters only when there is an ownership claim.
            previous = tx.read(projection.path)
        except AgentError as error:
            if claimed or records or blocked:
                failures.append(_failed(error, projection.agent, projection.mirror))
                agents.add(projection.agent)
            continue
        try:
            projection.apply(tx, root, scripts, hook_paths, claimed=claimed, records=records, blocked=blocked)
            if tx.read(projection.path) != previous:
                agents.add(projection.agent)
                changes.append(_result(projection.agent, "applied", "LEGACY_PROJECTION",
                                       "解绑已确认的旧 Ferret 配置。", projection.mirror))
        except AgentError as error:
            failures.append(_failed(error, projection.agent, projection.mirror))
            agents.add(projection.agent)
    return tx, agents, failures, changes, projects


def scan(home, mirrors, mcp_script, hook_script):
    _, agents, failures, changes, projects = _plan(home, mirrors, mcp_script, hook_script)
    return {"detected": bool(changes or failures), "agentIds": sorted(agents),
            "mirrorPaths": sorted(map(str, projects)),
            "incomplete": any(row["agentId"] is None and row["mirrorPath"] is None for row in failures),
            "detail": failures[0]["detail"] if failures else None}


def cleanup(home, mirrors, mcp_script, hook_script, *, dry_run=False):
    tx, _, failures, changes, _ = _plan(home, mirrors, mcp_script, hook_script)
    if failures:
        return {"ok": False, "results": failures}
    if dry_run:
        return {"ok": True, "results": [{**row, "outcome": "skipped",
                                        "detail": _detail("DRY_RUN", row["detail"]["message"])}
                                       for row in changes] or [_result(None, "unchanged")]}
    try:
        tx.commit()
    except AgentError as error:
        return {"ok": False, "results": [_failed(error)]}
    return {"ok": True, "results": changes or [_result(None, "unchanged")]}
