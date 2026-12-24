"""Herdr metadata, managed-session registry and local launcher control."""
from contextlib import nullcontext
import ctypes
import json
import os
from pathlib import Path
import re
import time
import socket
import stat
import struct
import subprocess
import uuid

from . import vault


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


def _registry():
    default = Path.home() / "Library/Application Support/Ferret/codex-sessions.json"
    path = Path(os.getenv("FERRET_CODEX_SESSIONS_FILE") or default).expanduser().absolute()
    if path.parent.exists():
        vault.directory(path.parent, private=False)
    else:
        vault.directory(path.parent)
    return path


def _load(path):
    raw = vault.read(path, True, private=True)
    return json.loads(raw.decode("utf-8")) if raw is not None else {}


def lookup(instance_id):
    return _load(_registry()).get(_instance(instance_id), {})


def register_session(instance_id, session_id, cwd=None, herdr_address=None,
                     launcher_pid=None, child_pid=None, generation=None, state=None, codex_home=None,
                     helper_options=None):
    key = _instance(instance_id)
    path = _registry()
    with vault.locked(path.with_suffix(".lock"), wait=True):
        entries = _load(path)
        row = entries.get(key, {})
        if generation is None and session_id is not None:
            generation = os.getenv("FERRET_CODEX_GENERATION")
        current = row.get("generation")
        if session_id is not None:
            if ((current is not None or generation is not None)
                    and (generation is None or current != int(generation)
                         or row.get("state") == "paused")):
                raise vault.SwitchError("stale_generation")
            row["sessionId"] = session_uuid(session_id)
        elif generation is not None:
            if current is not None and int(generation) < current:
                raise vault.SwitchError("stale_generation")
            row["generation"] = int(generation)
        if helper_options is not None:
            row["helperOptions"] = helper_options
        if state:
            row["state"] = state
        row.setdefault("state", "running")
        actual_home = str(vault.home_path(codex_home).resolve())
        if session_id is not None and row.get("codexHome", actual_home) != actual_home:
            raise vault.SwitchError("home_mismatch")
        row["codexHome"] = actual_home
        row.setdefault("sessionId", None)
        address = (herdr_address or row.get("herdrAddress") or os.getenv("HC_TERMINAL_ID")
                   or os.getenv("HERDR_PANE_ID"))
        row.update(instanceId=key, cwd=str(cwd or row.get("cwd") or os.getcwd()),
                   herdrAddress=address, launcherPid=launcher_pid or row.get("launcherPid"),
                   childPid=child_pid if child_pid is not None else row.get("childPid"))
        entries[key] = row
        vault.write(path, entries)
    return dict(ok=True, **row)


def unregister_session(instance_id, expected=None):
    path = _registry()
    with vault.locked(path.with_suffix(".lock"), wait=True):
        entries = _load(path)
        if expected is not None and entries.get(instance_id) != expected:
            return dict(ok=False)
        entries.pop(_instance(instance_id), None)
        vault.write(path, entries)
    return dict(ok=True)


def socket_path(instance_id):
    default = Path.home() / "Library/Caches/Ferret/codex-launchers"
    root = Path(os.getenv("FERRET_CODEX_LAUNCHERS_DIR") or default).expanduser()
    return vault.directory(root) / (_instance(instance_id) + ".sock")


def peer_uid(conn):
    if hasattr(socket, "SO_PEERCRED"):
        raw = conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
        return struct.unpack("3i", raw)[1]
    # Darwin's getpeereid is not exposed by all Python builds.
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


def _control(instance, action, timeout, expected=None):
    deadline = time.monotonic() + timeout
    path = socket_path(instance)
    info = path.lstat()
    if (not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) != 0o600):
        raise vault.SwitchError("unsafe_socket")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
        conn.settimeout(timeout)
        conn.connect(str(path))
        if peer_uid(conn) != os.getuid():
            raise vault.SwitchError("peer_rejected")
        request = dict(action=action, timeout=timeout)
        if expected:
            if action == "hibernate":
                request["created"] = expected["created"]
            for field in ("sessionId", "childPid"):
                key = "expected" + field[0].upper() + field[1:]
                if field in expected or key in expected:
                    request[key] = expected.get(field, expected.get(key))
        conn.sendall((json.dumps(request) + "\n").encode("utf-8"))
        return receive(conn, deadline)


def lifecycle_lock():
    # Never hold the registry lock across a socket request: launcher.record()
    # needs it while answering. Serialize Studio and account-switch commands.
    return vault.locked(_registry().with_suffix(".lifecycle.lock"))


def sleeping(row):
    mark = row.get("studioSleep") or {}
    return (row.get("state") == "paused" and row.get("childPid") == 0
            and isinstance(mark, dict) and bool(row.get("sessionId")) and mark.get("session") == row["sessionId"]
            and mark.get("address") == row.get("herdrAddress")
            and mark.get("launcher") == row.get("launcherPid")
            and bool(mark.get("created")))


def control_launchers(instance_ids, action, timeout=8.0, expected=None):
    if action not in ("stop_for_switch", "resume", "status"):
        raise vault.SwitchError("invalid_action")
    results = []
    for instance in dict.fromkeys(instance_ids):
        _instance(instance)
        result = dict(instanceId=instance, ok=False, status="error",
                      sessionId=None, childPid=None, error=None)
        try:
            budget = timeout.get(instance, 8.0) if isinstance(timeout, dict) else timeout
            checks = (expected or {}).get(instance)
            with lifecycle_lock() if action != "status" else nullcontext():
                if action != "status":
                    row = lookup(instance)
                    if sleeping(row):
                        raise vault.SwitchError("studio_sleeping")
                    if row.get("studioSleep") and row.get("state") == "running":
                        # Drop stale intent after a previous caller lost its reply.
                        from .dormancy import mark
                        mark(row)
                reply = _control(instance, action, float(budget), checks)
            result.update(ok=reply.get("ok") is True, status=reply["status"],
                          sessionId=reply.get("sessionId"), childPid=reply.get("childPid"),
                          error=reply.get("error"))
        except (OSError, ValueError, KeyError, TypeError, AttributeError, vault.SwitchError):
            result["error"] = "launcher_unavailable"
        results.append(result)
    ok = bool(results) and all(r["ok"] for r in results)
    response = dict(ok=ok, results=results)
    if not ok:
        response.update(errorCode="control_failed", error="部分启动器未完成操作")
    return response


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
        # Serialize peer revocation only with the socket write, never the reply.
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
    return _rpc("terminal.send", {"terminal": address, "caller": f"ppid:{os.getppid()}",
                "force": False, "if": None, "text": text, "timeout": None, "wait": False}, timeout)


def _pid_alive(pid):
    try:
        value = int(pid)
        if value <= 1:
            return False
        os.kill(value, 0)
        return True
    except PermissionError:
        return True
    except (OSError, ValueError, TypeError):
        return False


def _paused(row):
    try:
        pid = int(row["launcherPid"])
        if pid <= 1:
            return False
        os.kill(pid, 0)
        status = _control(row["instanceId"], "status", 1.0)
        return (status.get("ok") and status.get("status") in ("paused", "stopped")
                and status.get("launcherPid") == pid and status.get("sessionId") == row.get("sessionId")
                and not status.get("childPid"))
    except (OSError, ValueError, TypeError, KeyError, vault.SwitchError):
        return False


def discover_sessions(hc_runner=None, codex_home=None):
    target_home = str(vault.home_path(codex_home).resolve())
    records = list(_load(_registry()).values())
    paused = [r for r in records if r.get("state") == "paused" or r.get("childPid") == 0]
    entries = [r for r in records if r not in paused]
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
        available = hc_runner is None and not any(_pid_alive(r.get("launcherPid")) for r in records)
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, vault.SwitchError):
        terminals = []
        available = False
    dormant = set()
    for row in paused:
        # Only ESRCH proves the launcher is gone. Preserve ambiguous rows for recheck.
        pid = row.get("launcherPid")
        if isinstance(pid, int) and pid > 1:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                unregister_session(row["instanceId"], expected=row)
                continue
            except OSError:
                pass
        valid = _paused(row)
        addr = row.get("herdrAddress") or "instance:" + row["instanceId"]
        if valid and sleeping(row):
            dormant.add((addr, row["studioSleep"]["created"]))
            continue
        sessions.append(dict(row, herdrAddress=addr, parentAddress=None, name=addr,
                             state="paused" if valid else "unknown", role="managed_main",
                             canAutoRestore=bool(valid),
                             blockingReason=None if valid else "launcher_unavailable"))
    for brief in terminals:
        addr = brief.get("address")
        if (addr, brief.get("created_ms")) in dormant:
            continue
        if not addr or brief.get("state") in ("finished", "exited", "dead"):
            continue
        if any(s["herdrAddress"] == addr for s in sessions):
            continue
        agent = str(brief.get("agent") or "").lower()
        if agent and "codex" not in agent and not any(
                r.get("herdrAddress") == addr for r in entries) and agent not in ("python", "python3"):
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
            if child == 0:
                continue
            if fg.get("pid") and (child or row.get("launcherPid")):
                matches = (fg["pid"] in (child, row.get("launcherPid")) and
                           (not row.get("herdrAddress") or by_address))
            else:
                matches = by_address or (not row.get("herdrAddress") and row.get("launcherPid") and
                                          row["launcherPid"] == detail.get("pid"))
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
        restorable = bool(match and settled and row.get("state") == "running"
                          and row.get("childPid"))
        reason = None if settled else state
        if match and not restorable and not reason:
            reason = "unverified_terminal"
        sessions.append(dict(herdrAddress=addr, parentAddress=parent,
                             name=detail.get("name") or brief.get("name") or addr,
                             cwd=fg.get("cwd") or detail.get("cwd") or brief.get("cwd"),
                             state=state, role=role, instanceId=row.get("instanceId"),
                             sessionId=row.get("sessionId"), launcherPid=row.get("launcherPid"),
                             codexHome=row.get("codexHome"),
                             childPid=row.get("childPid") or fg.get("pid"),
                             canAutoRestore=restorable,
                             blockingReason=reason))
    for row in entries:
        if row["instanceId"] not in seen:
            if not _pid_alive(row.get("launcherPid")):
                unregister_session(row["instanceId"], expected=row)
                continue
            existing = next((s for s in sessions if s["herdrAddress"] == row.get("herdrAddress")), None)
            if existing:
                existing.update(canAutoRestore=False, blockingReason="unverified_terminal")
                continue
            sessions.append(dict(row, parentAddress=None, name=row["instanceId"], state="unknown",
                                 role="managed_main", canAutoRestore=False,
                                 blockingReason="unverified_terminal"))
    for item in sessions:
        if not item.get("herdrAddress"):
            item["herdrAddress"] = "instance:" + item["instanceId"]
        if not item.get("instanceId"):
            continue
        if item.get("codexHome") != target_home:
            item.update(canAutoRestore=False, blockingReason="CODEX_HOME 不一致")
    count = sum(bool(s["blockingReason"]) for s in sessions)
    return dict(ok=True, hcAvailable=available, allIdle=available and count == 0,
                blockingCount=count, managedRestorableCount=sum(s["canAutoRestore"] for s in sessions),
                sessions=sessions)
