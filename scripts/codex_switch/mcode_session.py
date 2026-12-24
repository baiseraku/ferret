"""Bind MiniMax SessionStart to the direct CLI child. Never persist the event body."""
import json
import os
from pathlib import Path
import re
import shlex
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    __package__ = "codex_switch"

from . import agent_history, sessions, vault
from .agent_launcher import registry


def register(event, pid):
    sid = event.get("session_id")
    if (event.get("hook_event_name") != "SessionStart" or not isinstance(sid, str)
            or not re.fullmatch(r"mvs_[a-f0-9]{32}", sid) or not event.get("cwd")):
        return
    path = registry()
    with vault.locked(path.with_suffix(".lock"), wait=True):
        rows = sessions._load(path)
        targets = [row for row in rows.values() if row.get("agent") == "mcode"
                   and row.get("controllable") and row.get("childPid") == pid
                   and row.get("state") == "running" and row.get("herdrAddress")
                   and Path(row["cwd"]).resolve() == Path(event["cwd"]).resolve()]
        if len(targets) != 1:
            return
        row, = targets
        # Only the direct mcode parent is eligible. Verify it against the
        # current live supervisor, not a stale PID in the registry.
        status = sessions._control(row["instanceId"], "status", 1)
        if (status.get("ok") and status.get("childPid") == pid
                and status.get("launcherPid") == row["launcherPid"] and pid == os.getppid()):
            row["sessionId"] = sid
            vault.write(path, rows)


def install(root, script):
    path = root / "hooks.json"
    vault.directory(root, private=not root.exists())
    with vault.locked(root / ".ferret-hooks.lock"):
        raw = vault.read(path, optional=True)
        data = json.loads(raw) if raw is not None else {"enabled": True, "hooks": {}}
        if data.get("enabled") is not True:
            raise ValueError("MiniMax 用户 Hook 未启用，未更改")
        hooks = data.setdefault("hooks", {})
        items = hooks.setdefault("SessionStart", [])
        handler = dict(type="command", command="/usr/bin/python3 -I -B " + shlex.quote(str(script)), timeout=4)
        if any(handler in entry.get("hooks", []) for entry in items):
            return False
        items.append({"hooks": [handler]})
        if raw is not None:
            backup = root / "hooks.json.before-ferret-sleep"
            if not backup.exists():
                vault.write(backup, raw)
        if raw != vault.read(path, optional=True):
            raise ValueError("配置发生变化，请重试")
        vault.write(path, data)
        return True


if __name__ == "__main__":
    if sys.argv[1:] == ["--install"]:
        changed = install(Path(agent_history.runtime(os.environ)), Path(__file__).resolve())
        print("已安装 MiniMax 会话登记" if changed else "会话登记已安装")
    else:
        try:
            register(json.loads(sys.stdin.buffer.read(1024 * 1024)), os.getppid())
        except (AttributeError, KeyError, TypeError, ValueError, OSError, vault.SwitchError):
            pass
        print("{}")
