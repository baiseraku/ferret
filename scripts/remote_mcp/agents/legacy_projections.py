"""Find and withdraw the native config entries emitted by Magpie's Ferret integration."""

from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import shlex
import stat

from .config_io import AgentError, directory, json_bytes, json_object
from .formats.toml_config import TomlMCP, inline_guard_command, rewrite_inline_hooks


SERVER = "ferret-remote"
GUARD = "ferret-remote-guard"
PYTHON = "/usr/bin/python3"
RESOURCES = Path("/Applications/Ferret.app/Contents/Resources")
LEGACY_ENV = {"DO_NOT_TRACK": "1"}


def conflict():
    return AgentError("LEGACY_CONFLICT", "旧 Ferret 条目的归属或格式无法确认。")


def known_scripts(mcp_script):
    return frozenset((str(mcp_script), str(RESOURCES / "remote_mcp/server.py"),
                      str(Path(__file__).absolute().parents[1] / "server.py")))


def old_server(value, script_paths):
    return (
        isinstance(value, dict)
        and value.get("command") == PYTHON
        and isinstance(value.get("args"), list)
        and len(value["args"]) == 1
        and isinstance(value["args"][0], str)
        and value["args"][0] in script_paths
    )


def direct_server(value, script_paths):
    return (
        isinstance(value, dict)
        and value.get("command") == PYTHON
        and isinstance(value.get("args"), list)
        and len(value["args"]) == 2
        and value["args"][0] == "-u"
        and isinstance(value["args"][1], str)
        and value["args"][1] in script_paths
    )


def guard_command(value, root):
    if not isinstance(value, str) or any(char in value for char in "\r\n\0"):
        return False
    try:
        return shlex.split(value) == [PYTHON, str(root / "library/plugins" / GUARD / "hooks/hook_guard.py")]
    except ValueError:
        return False


@dataclass(frozen=True)
class Projection:
    path: Path
    agent: str
    kind: str
    keys: tuple = ()
    mirror: str = None

    def _data(self, tx):
        return tx.read(self.path)

    def apply(self, tx, root, script_paths, hook_paths, *, claimed=False, records=(), blocked=False):
        data = self._data(tx)
        if not data or (b"ferret-remote" not in data and b"hook_guard.py" not in data):
            return
        if self.kind == "toml":
            self._toml(tx, script_paths, claimed, blocked)
            before = tx.read(self.path)
            after = rewrite_inline_hooks(before, lambda command: guard_command(command, root)
                                         or inline_guard_command(command, hook_paths))
            if after != before:
                tx.write(self.path, after)
        elif self.kind == "dsh":
            self._dsh(tx, data, script_paths)
        else:
            current = json_object(data)
            node = current
            for key in self.keys:
                if not isinstance(node, dict):
                    raise conflict()
                if key not in node:
                    return
                node = node[key]
            if not isinstance(node, dict):
                raise conflict()
            if self.kind == "json":
                changed = _remove_server(node, script_paths, claimed)
            else:
                changed = _remove_hooks(node, root, records)
            if changed:
                tx.write(self.path, json_bytes(current))

    def _toml(self, tx, scripts, claimed, blocked):
        from .formats.toml_config import _mcp_statements, _newline_document, _values

        header, entries = _mcp_statements(_newline_document(tx.read(self.path)))
        entry = _values(entries)
        if header is None or direct_server(entry, scripts):
            return
        if not claimed and not blocked and not old_server(entry, scripts):
            return

        def owns(entry):
            if blocked and entry == {"enabled": False}:
                return True
            return (old_server(entry, scripts)
                    and set(entry) <= {"command", "args", "env"}
                    and (entry.get("env") == LEGACY_ENV or (claimed and not entry.get("env"))))

        TomlMCP(self.path, {}, owns).revise(tx, False)

    def _dsh(self, tx, data, scripts):
        updated = _remove_dsh(data, scripts)
        if updated != data:
            tx.write(self.path, updated)


def _remove_server(mapping, scripts, claimed):
    if SERVER not in mapping or direct_server(mapping[SERVER], scripts):
        return False
    entry = mapping[SERVER]
    if not old_server(entry, scripts) or set(entry) - {"command", "args", "env", "type"}:
        if claimed:
            raise conflict()
        return False
    if entry.get("type", "stdio") != "stdio" or not (
        entry.get("env") == LEGACY_ENV or (claimed and not entry.get("env"))
    ):
        if claimed:
            raise conflict()
        return False
    del mapping[SERVER]
    return True


def _without_handlers(items, root):
    kept = []
    for handler in items:
        if (isinstance(handler, dict) and handler.get("type") == "command"
                and guard_command(handler.get("command"), root)):
            if set(handler) - {"type", "command", "timeout", "timeoutMs"}:
                raise conflict()
            continue
        kept.append(handler)
    return kept


def _prune_event(groups, root, records):
    if not isinstance(groups, list):
        raise conflict()
    kept = []
    for group in groups:
        if group in records and isinstance(group, dict) and guard_command(group.get("command"), root):
            continue
        if isinstance(group, dict) and isinstance(group.get("hooks"), list):
            children = group["hooks"]
            remaining = _without_handlers(children, root)
            if remaining != children:
                if remaining or set(group) - {"matcher", "hooks"}:
                    kept.append({**group, "hooks": remaining})
                continue
        kept.extend(_without_handlers([group], root))
    return kept


def _remove_hooks(node, root, records):
    changed = False
    for name, groups in list(node.items()):
        exact = [row["entry"] for row in records if row.get("event") == name and "entry" in row]
        if isinstance(groups, list):
            remaining = _prune_event(groups, root, exact)
            if remaining != groups:
                if remaining:
                    node[name] = remaining
                else:
                    del node[name]
                changed = True
        elif isinstance(groups, dict):
            # Antigravity groups events under their own named Hook.
            events = {k: v for k, v in groups.items() if isinstance(v, list)}
            if _remove_hooks(events, root, records):
                for event in set(groups) - set(events):
                    if isinstance(groups[event], list):
                        del groups[event]
                groups.update(events)
                if not groups or (name.startswith(GUARD) and set(groups) == {"enabled"}):
                    del node[name]
                changed = True
    return changed


INSERT = re.compile(r"(?m)^- insert:[ \t]*(?:#[^\r\n]*)?\r?$")
ROOT_ENTRY = re.compile(r"(?m)^-[ \t]+")
DSH_ID = "magpie-mcp-ferret-remote"
DSH_ENTRY = re.compile(r"(?m)^([ ]+)- id:[ \t]*(?:\"magpie-mcp-ferret-remote\"|'magpie-mcp-ferret-remote'|magpie-mcp-ferret-remote)[ \t]*\r?$")


def _scalar(text):
    text = text.strip()
    if text.startswith(('"', '[')):
        return json.loads(text)
    if text.startswith("'") and text.endswith("'"):
        return text[1:-1].replace("''", "'")
    return text


def _dsh_owns(body, scripts, indentation):
    expected = {"id", "name", "config", "serverName", "transport", "command", "args", "env", "DO_NOT_TRACK"}
    values = {}
    for line in body.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        match = re.fullmatch(r"([ ]*)(- )?([A-Za-z_]+):[ \t]*(.*)", line)
        if not match or match[3] not in expected or match[3] in values:
            return False
        width = indentation + ({"id": 0, "name": 2, "config": 2, "DO_NOT_TRACK": 6}.get(match[3], 4))
        if len(match[1]) != width or bool(match[2]) != (match[3] == "id"):
            return False
        try:
            values[match[3]] = _scalar(match[4])
        except ValueError:
            return False
    return (values.get("id") == DSH_ID and values.get("name") == "@deepseek-ai/dsh-mcp-client"
            and values.get("serverName") == SERVER and values.get("transport") == "stdio"
            and values.get("config") == "" and old_server(values, scripts)
            and ("env" not in values or (values["env"] == "" and values.get("DO_NOT_TRACK") == "1")))


def _remove_dsh(data, scripts):
    try:
        text = data.decode("utf-8")
    except UnicodeError:
        raise conflict() from None
    if DSH_ID not in text:
        return data
    candidates = list(DSH_ENTRY.finditer(text))
    if len(candidates) != 1:
        raise conflict()
    item = candidates[0]
    roots = list(ROOT_ENTRY.finditer(text))
    owner = next((m for m in reversed(roots) if m.start() < item.start()), None)
    if owner is None or not INSERT.match(text, owner.start()):
        raise conflict()
    end = next((m.start() for m in roots if m.start() > item.start()), len(text))
    indentation = len(item[1])
    members = list(re.finditer(rf"(?m)^ {{{indentation}}}-[ \t]+", text[owner.start():end]))
    siblings = [owner.start() + m.start() for m in members]
    start = owner.start() if len(siblings) == 1 else item.start()
    item_end = next((s for s in siblings if s > item.start()), end)
    if not _dsh_owns(text[item.start():item_end], scripts, indentation):
        raise conflict()
    comments = "".join(line for line in text[start:item_end].splitlines(keepends=True)
                       if line.lstrip().startswith("#"))
    return (text[:start] + comments + text[item_end:]).encode("utf-8")


def global_projections(home):
    env = os.environ
    codex = Path(env.get("CODEX_HOME") or home / ".codex").expanduser()
    dsh = Path(env.get("DSH_HOME") or home / ".dsh").expanduser()
    minimax = Path(env.get("MINIMAX_DATA_DIR") or env.get("MAVIS_DATA_DIR") or home / ".minimax").expanduser()
    gemini = home / ".gemini/config"
    zcode = home / ".zcode/cli/config.json"
    yield from (
        Projection(gemini / "mcp_config.json", "antigravity", "json", ("mcpServers",)),
        Projection(gemini / "hooks.json", "antigravity", "hooks"),
        Projection(codex / "config.toml", "codex", "toml"),
        Projection(codex / "hooks.json", "codex", "hooks", ("hooks",)),
        Projection(dsh / "cordis.patch.yml", "dsh", "dsh"),
        Projection(dsh / "magpie-hooks.json", "dsh", "hooks", ("hooks",)),
        Projection(minimax / "mcp.json", "minimax", "json", ("mcpServers",)),
        Projection(minimax / "hooks.json", "minimax", "hooks", ("hooks",)),
        Projection(zcode, "zcode", "json", ("mcp", "servers")),
        Projection(zcode, "zcode", "hooks", ("hooks", "events")),
    )
    profiles = dsh / "profiles"
    try:
        with directory(profiles) as fd:
            for name in sorted(os.listdir(fd)):
                if stat.S_ISDIR(os.stat(name, dir_fd=fd, follow_symlinks=False).st_mode):
                    yield Projection(profiles / name / "cordis.patch.yml", "dsh", "dsh")
    except FileNotFoundError:
        pass
    except OSError:
        raise AgentError("UNSAFE_PATH", "无法安全读取旧 DSH profile 目录。") from None


def mirror_projections(mirror):
    return [Projection(mirror / path, agent, kind, keys, str(mirror)) for path, agent, kind, keys in (
        (".agents/mcp_config.json", "antigravity", "json", ("mcpServers",)),
        (".agents/hooks.json", "antigravity", "hooks", ()),
        (".codex/config.toml", "codex", "toml", ()),
        (".codex/hooks.json", "codex", "hooks", ("hooks",)),
        (".mcp.json", "minimax", "json", ("mcpServers",)),
        (".minimax/hooks.json", "minimax", "hooks", ("hooks",)),
        (".zcode/config.json", "zcode", "json", ("mcp", "servers")),
        (".zcode/config.json", "zcode", "hooks", ("hooks", "events")),
        (".claude/settings.json", "claude", "hooks", ("hooks",)),
    )]
