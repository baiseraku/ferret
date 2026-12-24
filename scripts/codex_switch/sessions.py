"""Herdr Core RPC helpers and Studio-delegated session discovery/control."""
from contextlib import nullcontext
import ctypes
import json
import os
from pathlib import Path
import re
import socket
import stat
import subprocess
import time
import uuid

from . import studio_client, vault


def agent_state(state):
    return "idle" if state == "done" else state


def _instance(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", value):
        raise vault.SwitchError("invalid_instance")
    return value


def session_uuid(value):
    try:
        parsed = uuid.UUID(value)
        if str(parsed) == value.lower():
            return str(parsed)
    except (ValueError, AttributeError, TypeError):
        pass
    raise vault.SwitchError("invalid_session")


def peer_uid(conn):
    if hasattr(socket, "SO_PEERCRED"):
        raw = conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
        return int.from_bytes(raw[4:8], "little", signed=True)
    uid, gid = ctypes.c_uint(), ctypes.c_uint()
    if ctypes.CDLL(None).getpeereid(conn.fileno(), ctypes.byref(uid), ctypes.byref(gid)):
        raise vault.SwitchError("peer_rejected")
    return uid.value


def receive(conn, deadline=None):
    data = bytearray()
    while len(data) < 8192:
        if deadline is not None:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError
            conn.settimeout(remaining)
        chunk = conn.recv(8192 - len(data))
        if not chunk:
            break
        data.extend(chunk)
        if b"\n" in data:
            break
        if data.rstrip().endswith(b"}"):
            try:
                return json.loads(data.decode("utf-8"))
            except ValueError:
                continue
    return json.loads(data.decode("utf-8"))


def _core_socket():
    if os.getenv("HC_SOCKET"):
        return Path(os.environ["HC_SOCKET"]).expanduser()
    name = os.getenv("HC_SESSION") or "default"
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", name):
        raise ValueError("invalid session")
    root = Path(os.getenv("XDG_STATE_HOME") or Path.home() / ".local/state") / "herdr-core" / name
    lock = root / "core.lock"
    try:
        info = lock.lstat()
    except FileNotFoundError:
        return root / (name + ".sock")
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_size > 4096:
        raise ValueError("invalid core metadata")
    return Path(lock.read_text().strip())


def _rpc(method, params, timeout=4, *, send_guard=None):
    # Connect only. The hc CLI can bootstrap a daemon even for a read-only request.
    path = _core_socket()
    info = path.lstat()
    if not path.is_absolute() or not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.getuid():
        raise ValueError("invalid core socket")
    request = dict(jsonrpc="2.0", id=1, method=method, params=params)
    deadline = time.monotonic() + timeout
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
        conn.settimeout(timeout)
        conn.connect(str(path))
        if peer_uid(conn) != os.getuid():
            raise ValueError("core peer rejected")
        payload = json.dumps(request).encode() + b"\n"
        with send_guard if send_guard is not None else nullcontext():
            if send_guard is not None:
                conn.settimeout(min(1, timeout))
            conn.sendall(payload)
        data = bytearray()
        while len(data) < 4 * 1024 * 1024:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError
            conn.settimeout(remaining)
            chunk = conn.recv(65536)
            if not chunk:
                break
            data.extend(chunk)
            if b"\n" in chunk:
                break
    reply = json.loads(data.partition(b"\n")[0])
    if not isinstance(reply, dict) or reply.get("id") != 1 or "error" in reply:
        raise ValueError("invalid core response")
    return reply.get("result")


def _hc(args, runner):
    if runner is not None:
        return runner(args)
    if args[1] == "ls":
        return _rpc("terminal.list", dict(all=False, labels={}))
    if args[1] == "get":
        return _rpc("terminal.get", dict(terminal=args[2], caller=f"ppid:{os.getppid()}"))
    raise ValueError("unexpected terminal operation")


def send_notice(address, text, timeout):
    return _rpc("terminal.send", {
        "terminal": address, "caller": f"ppid:{os.getppid()}",
        "force": False, "if": None, "text": text, "timeout": None, "wait": False,
    }, timeout)


def register_session(instance_id, session_id, cwd=None, generation=None):
    return studio_client.register_session(instance_id, session_id, cwd=cwd, generation=generation)


def control_launchers(instance_ids, action, timeout=8.0, expected=None):
    if action not in ("stop_for_switch", "resume", "status"):
        raise vault.SwitchError("invalid_action")
    for instance in dict.fromkeys(instance_ids):
        _instance(instance)
    return studio_client.control_launchers(instance_ids, action, timeout=timeout, expected=expected)


def discover_sessions(hc_runner=None, codex_home=None):
    if hc_runner is None and studio_client.available():
        reply = studio_client.discover_sessions(codex_home)
        if reply.get("ok"):
            return reply
    # Fallback when Studio runtime is unavailable or when a custom hc_runner is injected.
    target_home = str(vault.home_path(codex_home).resolve())
    entries = [r for r in studio_client.list_instances("codex")
               if r.get("state") != "paused" and r.get("childPid") != 0] if hc_runner is None else []
    seen = set()
    sessions = []
    available = True
    try:
        listing = _hc(["hc", "ls", "--json"], hc_runner)
        terminals = listing["terminals"] if isinstance(listing, dict) else listing
        if not isinstance(terminals, list):
            raise ValueError
    except (FileNotFoundError, ConnectionRefusedError, NotADirectoryError):
        # No server and no managed terminals is a normal desktop-only configuration.
        terminals = []
        available = hc_runner is None and not entries
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, vault.SwitchError):
        terminals = []
        available = False

    for brief in terminals:
        addr = brief.get("address")
        if not addr or brief.get("state") in ("finished", "exited", "dead"):
            continue
        agent = str(brief.get("agent") or "").lower()
        if (agent and "codex" not in agent
                and not any(r.get("herdrAddress") == addr for r in entries)
                and agent not in ("python", "python3")):
            continue
        try:
            detail = _hc(["hc", "get", addr, "--json"], hc_runner)
            if not isinstance(detail, dict):
                raise ValueError
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, vault.SwitchError):
            detail = {"status": "unknown"}
            available = False
        fg = detail.get("foreground") or {}
        status = detail.get("status") or brief.get("status") or {}
        app = status.get("app") if isinstance(status, dict) else None
        state = status.get("state") if isinstance(status, dict) else status
        if not state:
            state = detail.get("state") or brief.get("state")
        if not state or state == "live":
            state = "unknown"
        match = None
        for row in entries:
            by_address = row.get("herdrAddress") == addr
            child = row.get("childPid")
            if fg.get("pid") and (child or row.get("launcherPid")):
                matches = (fg["pid"] in (child, row.get("launcherPid"))
                           and (not row.get("herdrAddress") or by_address))
            else:
                matches = by_address
            if matches and row["instanceId"] not in seen:
                match = row
                break
        if not match and not any("codex" in str(s).lower()
                                 for s in (agent, app, fg.get("name"), detail.get("agent"))):
            continue
        row = match or {}
        if match:
            seen.add(row["instanceId"])
        parent = detail.get("parent") or brief.get("parent")
        role = "helper" if parent else ("managed_main" if match else "unmanaged_main")
        state = agent_state(state)
        settled = state == "idle"
        restorable = bool(match and settled and row.get("state") == "running" and row.get("childPid"))
        reason = None if settled else state
        if match and not restorable and not reason:
            reason = "unverified_terminal"
        sessions.append(dict(
            herdrAddress=addr, parentAddress=parent,
            name=detail.get("name") or brief.get("name") or addr,
            cwd=fg.get("cwd") or detail.get("cwd") or brief.get("cwd"),
            state=state, role=role, instanceId=row.get("instanceId"),
            sessionId=row.get("sessionId"), launcherPid=row.get("launcherPid"),
            codexHome=row.get("codexHome"),
            childPid=row.get("childPid") or fg.get("pid"),
            canAutoRestore=restorable, blockingReason=reason,
        ))

    for item in sessions:
        if item.get("instanceId") and item.get("codexHome") != target_home:
            item.update(canAutoRestore=False, blockingReason="CODEX_HOME 不一致")
    count = sum(bool(s["blockingReason"]) for s in sessions)
    return dict(
        ok=True, hcAvailable=available, allIdle=available and count == 0,
        blockingCount=count,
        managedRestorableCount=sum(s["canAutoRestore"] for s in sessions),
        sessions=sessions,
    )
