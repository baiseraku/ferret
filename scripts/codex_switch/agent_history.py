"""Identify the exact agent conversation. No directory/latest-session heuristics."""
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
from contextlib import closing

from . import sessions


def agy_id(pid):
    # A stale lock on disk means nothing. Only this CLI's open presence file counts.
    root = Path.home() / ".gemini/antigravity-cli/presence"
    data = subprocess.check_output(["/usr/sbin/lsof", "-nP", "-a", "-p", str(pid), "-Fn"],
                                   text=True, errors="replace", timeout=3)
    ids = {Path(line[1:]).stem for line in data.splitlines() if line.startswith("n")
           and Path(line[1:]).parent == root and line.endswith(".lock")}
    if len(ids) == 1:
        return sessions.session_uuid(ids.pop())
    return None


def runtime(env):
    return str(Path(env.get("MINIMAX_DATA_DIR") or env.get("MAVIS_DATA_DIR")
                    or Path.home()/".minimax").expanduser().resolve())


def mcode_title(row):
    sid = row["sessionId"]
    if not sid or not re.fullmatch(r"mvs_[0-9a-f]{32}", sid):
        return None
    root = Path(row["runtime"]) / "v2"
    db = root / "sqlite/runtime-state.sqlite"
    with closing(sqlite3.connect(db.as_uri()+"?mode=ro", uri=True, timeout=.3)) as conn:
        saved = conn.execute("""SELECT title, history_relative_dir FROM local_runtime_sessions
            WHERE session_id=? AND workspace_dir=? AND status='idle' AND archived=0""",
            (sid, row["cwd"])).fetchone()
        if not saved or not saved[0] or not saved[1]:
            return None
        title, folder = saved
        # /new and a history selection may precede their first SessionStart.
        # A second session with the same displayed name is ambiguous.
        count = conn.execute("""SELECT count(*) FROM local_runtime_sessions
            WHERE workspace_dir=? AND title=? AND archived=0""", (row["cwd"], title)).fetchone()
        busy = conn.execute("""SELECT 1 FROM local_runtime_background_tasks WHERE owner_session_id=?
            AND ended_at_ms IS NULL AND is_deleted=0""", (sid,)).fetchone()
        queued = conn.execute("""SELECT 1 FROM local_runtime_queue_items WHERE session_id=?
            AND status NOT IN ('completed','cancelled','failed','delivered')""", (sid,)).fetchone()
        if busy or queued or count[0] != 1:
            return None
    manifest = (root / "sessions" / folder / "manifest.json").resolve()
    if root / "sessions" not in manifest.parents or not manifest.is_file():
        return None
    if json.loads(manifest.read_text()).get("sessionId") == sid:
        return title
    return None


def saved(row):
    if row["agent"] == "agy":
        sid = sessions.session_uuid(row["sessionId"])
        f = Path.home() / ".gemini/antigravity-cli/conversations" / (sid + ".db")
        return f.is_file() and f.stat().st_size > 0
    return bool(mcode_title(row))


def empty(agent, text, title=None):
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if len(lines) < 4:
        return False
    for i in range(len(lines)-2, max(0, len(lines)-7), -1):
        if not lines[i-1].startswith("──") or not lines[i+1].startswith("──"):
            continue
        footer = " ".join(lines[i+2:])
        if agent == "agy":
            return lines[i] == ">" and "? for shortcuts" in footer
        return bool(re.fullmatch(r"› {1,2}Ask Mcode to do anything", lines[i]) and title
                    and "◇ " + title + " │" in footer)
    return False


def resume_args(agent, args, sid):
    # Only retain explicit, non-task launch options. An unsupported invocation
    # stays running rather than silently changing profiles or permissions.
    result = []
    option = "--conversation" if agent == "agy" else "--session"
    allowed = {"--model", option}
    if agent == "agy":
        allowed.add("--effort")
    else:
        allowed.add("--profile")
    it = iter(args)
    for arg in it:
        if arg == "--server" and agent == "agy":
            result.append(arg)
            continue
        key, sep, value = arg.partition("=")
        if key not in allowed:
            return None
        if not sep:
            value = next(it, "")
        if not value or value.startswith("-"):
            return None
        if key != option:
            result.extend([key, value])
    return [*result, option, sid]
