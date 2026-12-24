"""Studio sleep/wake for managed local terminals, including older launchers."""
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import time

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    __package__ = "codex_switch"

from . import agent_history, sessions, vault


class Refused(Exception):
    pass


def require(condition, message="对话状态已改变，请重试"):
    if not condition:
        raise Refused(message)


def listing():
    return sessions._rpc("terminal.list", dict(all=False, labels={}), timeout=2)["terminals"]


def records():
    rows = list(sessions._load(sessions._registry()).values())
    agents = Path.home() / "Library/Application Support/Ferret/agent-processes.json"
    rows.extend(row for row in sessions._load(agents).values() if row.get("controllable")
                and row.get("agent") in ("agy", "mcode"))
    return rows


def match(term, rows):
    address = term["address"]
    if (not re.fullmatch(r"t[0-9a-z]+", address) or term.get("parent")
            or term.get("state") != "live" or not term.get("created_ms")):
        return None
    pid = (term.get("foreground") or {}).get("pid")
    matches = [r for r in rows if r.get("herdrAddress") == address and (r.get("agent") or r.get("sessionId"))
               and pid and pid in (r.get("launcherPid"), r.get("childPid"))
               and (r.get("agent") or r.get("codexHome") == str(vault.home_path().resolve()))]
    if len(matches) != 1:
        return None
    row = matches[0]
    if sessions.sleeping(row):
        if row["studioSleep"]["created"] == term["created_ms"]:
            return row
    elif row.get("state") == "running" and row.get("childPid"):
        return row
    return None


def scan():
    rows = records()
    result = {}
    for term in listing():
        row = match(term, rows)
        if row:
            result[term["address"]] = dict(created=term["created_ms"], sleeping=sessions.sleeping(row))
    return result


def verify_foreground(address, created, row, auto):
    terms = listing()
    require(not any(t.get("parent") == address and t["state"] == "live" for t in terms),
            "有在线子对话，暂不休眠")
    term = next((t for t in terms if t["address"] == address), None)
    require(term and term.get("created_ms") == created and match(term, [row]))
    status = term.get("status") or {}
    apps = {"agy": ("agy", "antigravity"), "mcode": ("mcode",), None: ("codex",)}
    require(term.get("reported") and status.get("app") in apps[row.get("agent")]
            and status.get("state") in ("idle", "done"), "请等助手空闲后再休眠")
    require(not any(k.startswith("herdr.pin") for k in term.get("labels", {})), "对话已固定")
    if auto:
        since = term.get("status_ms")
        require(since and time.time() * 1000 - since >= 900000, "空闲未满 15 分钟")
    return term


def background(address):
    # Re-read the window after the timer fires; the user may have switched tabs.
    app = Path.home() / ".local/bin/herdr-app"
    output = subprocess.check_output([str(app), "ls"], timeout=3, stderr=subprocess.DEVNULL)
    spaces = json.loads(output)["spaces"]
    targets = [(s, t, p) for s in spaces for t in s["tabs"] for p in t["terminals"]
               if p.get("terminal") == address]
    require(len(targets) == 1)
    space, tab, pane = targets[0]
    require(not space.get("machine") and not (space["active"] and tab["active"]),
            "请先切换到其他对话")
    require(not pane.get("sub_agents") and pane.get("status") in ("idle", "done"),
            "仍有子任务或正在等待确认")


def empty_prompt(address, row):
    screen = sessions._rpc("terminal.read", dict(terminal=address, lines=0,
                           caller=f"ppid:{os.getppid()}"), timeout=2)
    require(screen.get("how") == "screen" and screen.get("complete"), "无法确认输入栏")
    text = screen["text"]
    if row.get("agent"):
        title = agent_history.mcode_title(row) if row["agent"] == "mcode" else None
        require(agent_history.empty(row["agent"], text, title), "未确认原会话或输入栏有草稿")
        return
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    # Only accept the actual default composer and footer. Unknown layouts,
    # popovers, pasted attachments and multiline drafts fail closed.
    prompt = next((i for i in range(len(lines)-1, -1, -1) if lines[i].startswith("›")), -1)
    require(prompt >= 0 and lines[prompt] == "› Ask Codex to do anything"
            and 1 <= len(lines)-prompt-1 <= 5
            and re.match(r"(?i)^(gpt-|codex|o[1-9])", lines[prompt+1])
            and not re.search(r"(?i)background (terminal|process)|queued message|\[Image #|后台终端",
                              "\n".join(lines[max(0, prompt-3):])),
            "输入栏可能有草稿或后台任务，暂不休眠")


def connected(address, created):
    path = Path.home() / "Library/Application Support/Ferret/peer-links.sqlite3"
    if not path.exists():
        return False
    key = f"{address}@{created}"
    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=.3)
    try:
        return bool(db.execute("SELECT 1 FROM links WHERE a=? OR b=?", (key, key)).fetchone())
    finally:
        db.close()


def tools_only(child):
    # An unrecognised child (including a shell, a job using a separate PTY,
    # or a subprocess of an MCP tool) is a reason to preserve the whole tree.
    data = subprocess.check_output(["/bin/ps", "-axww", "-o", "pid=,ppid=,command="],
                                   timeout=2, text=True, errors="replace")
    tasks = {}
    for line in data.splitlines():
        fields = line.split(None, 2)
        if len(fields) == 3:
            tasks[int(fields[0])] = (int(fields[1]), fields[2])
    require(child in tasks)
    direct = {pid for pid, (parent, _) in tasks.items() if parent == child}
    for parent, command in tasks.values():
        if parent in direct:
            raise Refused("检测到后台子进程")
        if parent == child:
            require(re.search(r"/(?:node_repl|SkyComputerUseClient|codex-code-mode-host)(?: |$)"
                              r"|/(?:Chumi/server/mcp/main.ts|obsidian-cli-mcp/dist/index.js|"
                              r"mcp/zotero-server.mjs|typesafe-mcp/launch.py|"
                              r"(?:manage|remote|preview)_mcp/server.py)(?: |$)", command),
                    "检测到后台命令或未知工具")


def history(row):
    if row.get("agent"):
        require(Path(row["cwd"]).is_dir() and row.get("sessionId") and agent_history.saved(row),
                "未确认已保存的原会话，暂不操作")
        return
    sid = sessions.session_uuid(row["sessionId"])
    home = Path(row["codexHome"])
    require(Path(row["cwd"]).is_dir() and any(p.is_file() and p.stat().st_size
            for p in (home / "sessions").glob("*/*/*/*-" + sid + ".jsonl")),
            "找不到原工作目录或已保存的对话，暂不操作")


def mark(row, created=None):
    path = sessions._registry()
    with vault.locked(path.with_suffix(".lock"), wait=True):
        rows = sessions._load(path)
        current = rows.get(row["instanceId"])
        require(current and all(current.get(k) == row.get(k) for k in
                ("sessionId", "launcherPid", "herdrAddress", "childPid", "state", "generation")))
        if created:
            current["studioSleep"] = dict(created=created, address=row["herdrAddress"],
                                          launcher=row["launcherPid"], session=row["sessionId"])
        else:
            current.pop("studioSleep", None)
        vault.write(path, rows)


def check(row, created, auto):
    address = row["herdrAddress"]
    term = verify_foreground(address, created, row, auto)
    require(not connected(address, created), "正在使用 Ferret 自由通信")
    background(address)
    tools_only(row["childPid"])
    empty_prompt(address, row)
    latest = verify_foreground(address, created, row, auto)
    require(all(term.get(k) == latest.get(k) for k in ("turn", "status_ms")))


def operate(action, address, created):
    require(action in ("sleep", "auto", "wake", "check"))
    rows = records()
    term = next((t for t in listing() if t["address"] == address), None)
    require(term and term["created_ms"] == created)
    row = match(term, rows)
    require(row, "未找到对应的受管会话")
    instance = row["instanceId"]
    status = sessions._control(instance, "status", 1)
    require(status.get("ok") and status.get("sessionId") == row.get("sessionId")
            and status.get("launcherPid") == row["launcherPid"]
            and (status.get("childPid") or 0) == row["childPid"])
    if row.get("agent") == "agy" and row.get("childPid"):
        row["sessionId"] = agent_history.agy_id(row["childPid"])
    history(row)
    sid = row["sessionId"]
    agent = row.get("agent")
    if action == "wake":
        require(sessions.sleeping(row) and status["status"] == "stopped")
        result = sessions._control(instance, "wake" if agent else "resume", 7, row)
        latest = next((r for r in records() if r["instanceId"] == instance), {})
        require(result.get("ok") and result.get("sessionId") == sid
                and latest.get("state") == "running" and latest.get("sessionId") == sid
                and result.get("childPid") == latest.get("childPid") and latest.get("childPid"),
                "未能恢复原会话，请重试")
        if not agent:
            mark(latest)
        return
    require(not sessions.sleeping(row) and status["status"] == "running")
    check(row, created, action == "auto")
    if action == "check":
        return
    if agent:
        result = sessions._control(instance, "hibernate", 9, dict(row, created=created))
        require(result.get("ok") and result.get("sessionId") == sid and not result.get("childPid"),
                "未能确认会话身份或停止进程，已取消休眠")
        return
    # Record ownership before stop. A lost reply or plugin reload can then
    # recover using the registry, without taking over an account-switch pause.
    mark(row, created)
    result = sessions._control(instance, "stop_for_switch", 7, row)
    latest = sessions.lookup(instance)
    if latest.get("state") == "running" and latest.get("childPid") == row["childPid"] and latest.get("studioSleep"):
        mark(latest)
    require(result.get("ok") and result.get("sessionId") == sid and sessions.sleeping(latest),
            "未确认休眠，请刷新状态")


def main(args):
    try:
        if args == ["scan"]:
            return dict(ok=True, items=scan())
        action, address, created = args
        if action == "check":
            operate(action, address, int(created))
        else:
            with sessions.lifecycle_lock():
                operate(action, address, int(created))
        return dict(ok=True)
    except Refused as error:
        return dict(ok=False, error=str(error))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, vault.SwitchError,
            sqlite3.Error, subprocess.SubprocessError):
        return dict(ok=False, error="无法核实当前会话或正在切号，请稍后重试")


if __name__ == "__main__":
    print(json.dumps(main(sys.argv[1:]), ensure_ascii=False))
