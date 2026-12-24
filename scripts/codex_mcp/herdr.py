"""Herdr collaboration without a daemon of our own or automatic Core startup."""
from contextlib import closing
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import time

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from codex_switch.mode import selected_mode
from codex_switch.sessions import _rpc, _core_socket, agent_state
from codex_switch.vault import SwitchError


def support():
    return Path.home() / "Library/Application Support/Ferret"


def active():
    return selected_mode() == "herdr"


def stop_core():
    # Connect to the existing socket only. Calling hc can start a stopped Core.
    try:
        result = _rpc("server.stop", {}, timeout=8)
        if isinstance(result, dict) and result.get("stopped") is True:
            return "stopped"
    except (FileNotFoundError, ConnectionRefusedError):
        return "offline"
    except (OSError, ValueError):
        pass
    return "unconfirmed"


def _needs_studio_check(row):
    fg = row.get("foreground") or {}
    status = row.get("status") or {}
    program = Path(fg.get("name") or "").name.lower()
    if program in ("python", "python3") and status.get("app") in ("codex", "agy", "antigravity", "mcode"):
        return True
    program = re.sub(r"-[0-9]+(?:[.][0-9]+)+$", "", program)
    return program in ("python", "python3", "node", "bun", "deno") and not status.get("app")


def member(row, instances=None):
    fg = row.get("foreground") or {}
    status = row.get("status") or {}
    # A terminal may fall back to its shell after an agent exits. A name or
    # template alone never authorizes typing into that terminal.
    program = Path(fg.get("name") or "").name.lower()
    if program in ("sh", "bash", "zsh", "fish", "nu", "ssh", "sshd", "login", "sudo"):
        return None
    if program in ("python", "python3") and status.get("app") in ("codex", "agy", "antigravity", "mcode"):
        from codex_switch import studio_client
        if instances is None:
            instances = studio_client.list_instances()
        agent = "agy" if status.get("app") == "antigravity" else status.get("app")
        check = studio_client.match_instance(instances, agent, row.get("address"), fg.get("pid"))
        if check.get("verified") and check.get("sleeping"):
            return None
    names = ("agy", "antigravity", "codex", "claude", "opencode", "gemini", "pi",
             "mcode", "dsh", "minimax", "qoderclicn", "qoder", "qodercn", "glm", "zcode", "qwen", "kimi", "copilot", "cursor-agent")
    program = re.sub(r"-[0-9]+(?:[.][0-9]+)+$", "", program)
    candidates = (program, status.get("app"), row.get("template"))
    if program in ("python", "python3", "node", "bun", "deno") and not status.get("app"):
        # A generic runtime alone is not a verified recipient. Studio reports
        # whether this live launcher manages a CLI without granting TTY send.
        from codex_switch import studio_client
        if instances is None:
            instances = studio_client.list_instances()
        agent = None
        for name in ("agy", "mcode", "codex"):
            check = studio_client.match_instance(instances, name, row.get("address"), fg.get("pid"))
            if check.get("verified") and not check.get("sleeping"):
                agent = name
                break
        if not agent:
            return None
        candidates = (agent,)
    app = next((v for v in candidates if v and v.strip() and v.lower().split()[0] in names), None)
    if not app:
        return None
    address = row["address"]
    state = agent_state(status.get("state") or "unknown")
    ready = bool(row.get("reported") and (program in names or status.get("app")) and state == "idle"
                 and (program in names or program in ("node", "bun", "python", "python3", "deno")))
    return dict(id=f'{address}@{row["created_ms"]}', name=row.get("name") or app,
                state=state, model=app, address=address, canSend=ready, keep=bool(row.get("keep")),
                createdAt=row["created_ms"] / 1000)


def resume_ids():
    # Herdr does not expose saved resume commands over terminal.list.
    # Read only their presence. Never copy command text or edit Core state.
    try:
        state = _core_socket().parent / "terminals.json"
        if state.is_symlink() or state.stat().st_uid != os.getuid():
            return set()
        rows = json.loads(state.read_text())["terminals"]
        return {(row["address"], row["created_ms"]) for row in
                (rows.values() if isinstance(rows, dict) else rows)
                if row.get("state") == "live" and (row.get("resume") or {}).get("launch")}
    except (OSError, ValueError, AttributeError, TypeError, KeyError):
        return set()


def _load_instances_if_needed(rows):
    if any(_needs_studio_check(row) for row in rows):
        from codex_switch import studio_client
        return studio_client.list_instances()
    return None


def agents_online():
    rows = _rpc("terminal.list", dict(all=False, labels={}), timeout=3)["terminals"]
    live = [row for row in rows if row["state"] == "live" and re.fullmatch(r"t[0-9a-z]+", row["address"])]
    instances = _load_instances_if_needed(live)
    agents = {}
    for row in live:
        info = member(row, instances=instances)
        if info:
            agents[row["address"]] = (row, info)
    return agents


def enable_keep():
    rows = _rpc("terminal.list", dict(all=False, labels={}), timeout=3)["terminals"]
    live = [row for row in rows if row["state"] == "live" and re.fullmatch(r"t[0-9a-z]+", row["address"])]
    instances = _load_instances_if_needed(live)
    agents = {}
    for row in live:
        info = member(row, instances=instances)
        if info:
            agents[row["address"]] = (row, info)
    changed = []
    for address, (row, info) in agents.items():
        if not info["keep"]:
            current = _rpc("terminal.get", dict(terminal=address, caller=f"ppid:{os.getppid()}"))
            if current.get("created_ms") != row["created_ms"] or current["state"] != "live":
                continue
            if not member(current, instances=instances):
                continue
            result = _rpc("terminal.keep", dict(terminal=address, keep=True))
            if result.get("keep"):
                changed.append(address)
    return dict(active=len(agents), enabled=changed)


def teams(agents=None):
    if agents is None:
        agents = agents_online()
    saved = resume_ids() if agents else set()
    for row, info in agents.values():
        info["resume"] = (row["address"], row["created_ms"]) in saved
    from codex_mcp import peer_links
    return peer_links.groups(agents)


def log_path():
    return support() / "herdr-notes.sqlite3"


def record(key, sender, recipient, body):
    path = log_path()
    if path.is_symlink():
        raise ValueError("invalid history")
    path.parent.mkdir(exist_ok=True, parents=True, mode=0o700)
    path.touch(mode=0o600, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=2)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS messages(
            team TEXT, sender TEXT, recipient TEXT, body TEXT, stamp REAL)""")
        db.execute("INSERT INTO messages VALUES(?,?,?,?,?)", (key, sender, recipient, body, time.time()))


def history(key, members=()):
    path = log_path()
    if not path.is_file() or path.is_symlink():
        return [], []
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        # Legacy keys contain the original parent terminal ID. Only display
        # messages whose endpoints still belong to this workspace.
        live = set(members) | {"user:ferret"}
        db.create_function("legacy", 3, lambda team, a, b:
                           team.startswith("herdr:") and a in live and b in live)
        rows = db.execute("""SELECT sender,recipient,body,stamp FROM messages
            WHERE team=? OR (team LIKE 'herdr:%' AND legacy(team,sender,recipient)) ORDER BY rowid DESC LIMIT 60""", (key,)).fetchall()
        # Older events keep their arrows without loading entire message bodies.
        earlier = db.execute("""SELECT sender,recipient,substr(body,1,160) AS body,stamp FROM messages
            WHERE team=? OR (team LIKE 'herdr:%' AND legacy(team,sender,recipient)) ORDER BY rowid DESC LIMIT -1 OFFSET 60""", (key,)).fetchall()
        return [dict(row) for row in reversed(rows)], [dict(row) for row in reversed(earlier)]


def validate(text):
    if not isinstance(text, str) or not text.strip() or len(text) > 4000 or re.search(r"[\x00-\x08\x0b-\x1f\x7f]", text):
        raise ValueError("invalid text")


def reply(text):
    """Record an explicit reply in Ferret. No keystrokes or agent wakeups."""
    validate(text)
    address = os.environ.get("HC_TERMINAL_ID")
    for group in teams():
        for item in [group["leader"], *group["members"]]:
            if item["address"] == address:
                record(group["key"], item["id"], "user:ferret", text)
                return
    raise ValueError("未找到当前 Herdr 协作组")


class NotReady(ValueError):
    """No message was submitted. A queued notice can safely wait."""


def deliver(target, text, guard=None):
    if not target["canSend"]:
        raise NotReady("终端未就绪")
    address = target["address"]
    caller = f"ppid:{os.getppid()}"
    row = _rpc("terminal.get", dict(terminal=address, caller=caller))
    current = member(row) if row.get("state") == "live" else None
    if not current or current["id"] != target["id"] or not current["canSend"] or current["model"] != target["model"]:
        raise NotReady("终端已变化或不空闲")
    # Core 0.1.23 rejects if=done and does not match done with if=idle.
    # Only a freshly verified done terminal uses an unforced send without if.
    params = dict(terminal=address, caller=caller, force=False, text=text, timeout=None, wait=False)
    params["if"] = None if row["status"]["state"] == "done" else "idle"
    result = _rpc("terminal.send", params, timeout=70, send_guard=guard)
    if not isinstance(result, dict) or "turn" not in result:
        raise ValueError("投递未确认")


def request(args):
    from codex_mcp import peer_links
    if "notifyPeers" in args:
        return peer_links.notify()
    marker = support() / "herdr-auto-keep"
    if "autoKeep" in args:
        if args["autoKeep"] is True:
            marker.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
            marker.touch(mode=0o600, exist_ok=True)
        else:
            marker.unlink(missing_ok=True)
    if "maintain" in args:
        if not marker.is_file():
            return dict(disabled=True)
        try:
            return enable_keep()
        except (OSError, ValueError, SwitchError):
            return dict(unavailable=True)
    try:
        agents = agents_online()
        groups = teams(agents)
    except (OSError, ValueError, KeyError, SwitchError):
        if "text" in args or "pair" in args:
            raise
        return dict(groups=[], notes=[], key=None, launch=False, autoKeep=marker.is_file(), core="offline")
    group = next((g for g in groups if g["key"] == args.get("key")), None)
    if "pair" in args:
        return peer_links.change(group, args)
    if "text" in args:
        validate(args["text"])
        if not group:
            raise ValueError("协作组已断开")
        target = next((m for m in [group["leader"], *group["members"]] if m["id"] == args["to"]), None)
        if not target or not target["canSend"]:
            raise ValueError("终端未就绪")
        deliver(target, "【Ferret 用户消息】" + args["text"] +
                "\n请用 herdr-helper 技能的 reply 命令回复协作页。")
        try:
            record(group["key"], "user:ferret", target["id"], args["text"])
        except (OSError, sqlite3.Error, ValueError):
            return dict(sent=True, logged=False)
        return dict(sent=True, logged=True)
    group = group or next(iter(groups), None)
    notes, earlier = history(group["key"], peer_links.roster(group)) if group else ([], [])
    from codex_mcp import dashboard_boards
    return dict(groups=groups, key=group and group["key"], board=dashboard_boards.view(args, group, agents=agents),
                launch=False, autoKeep=marker.is_file(), core="online",
                notes=notes, earlier=earlier, links=peer_links.links(group) if group else [])


if __name__ == "__main__":
    if sys.argv[1:] != ["reply"]:
        sys.exit("usage: herdr.py reply < message")
    reply(sys.stdin.read().strip())
