"""Client for Herdr Studio's public runtime/ctl.py control interface (protocol v1)."""
import json
import os
from pathlib import Path
import stat
import subprocess

def ctl_path():
    override = os.environ.get("HERDR_STUDIO_RUNTIME_CTL")
    path = Path(override).expanduser() if override else Path.home() / ".config/herdr-app/mods/studio/runtime/ctl.py"
    try:
        info = path.lstat()
    except OSError:
        return None
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
        return None
    return path


def available():
    return ctl_path() is not None


def call(*args, timeout=15):
    path = ctl_path()
    if path is None:
        return {"ok": False, "errorCode": "studio_unavailable", "error": "未安装支持受管会话接口的 Herdr Studio"}
    try:
        proc = subprocess.run(
            ["/usr/bin/python3", "-I", "-B", str(path), *args],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError):
        return {"ok": False, "errorCode": "studio_unavailable", "error": "无法调用 Herdr Studio 会话接口"}
    try:
        reply = json.loads(proc.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"ok": False, "errorCode": "invalid_response", "error": "Herdr Studio 会话接口返回异常"}
    if not isinstance(reply, dict):
        return {"ok": False, "errorCode": "invalid_response", "error": "Herdr Studio 会话接口返回异常"}
    return reply


def version():
    return call("version", timeout=5)


def launcher_path():
    reply = version()
    if reply.get("ok") and reply.get("launcher"):
        return Path(reply["launcher"])
    return None


def list_instances(agent=None):
    if not available():
        return []
    args = ["list"]
    if agent:
        args.extend(["--agent", agent])
    reply = call(*args, timeout=8)
    return reply.get("instances", []) if reply.get("ok") else []


def discover_sessions(codex_home=None):
    args = ["discover"]
    if codex_home:
        args.extend(["--codex-home", str(codex_home)])
    return call(*args, timeout=15)


def _not_exited(pid):
    if type(pid) is not int or pid < 2:
        return False
    try:
        os.kill(pid, 0)
        return True
    except PermissionError:
        return True
    except OSError:
        return False


def match_instance(instances, agent, address, pid, expected=None):
    if not agent or not address or type(pid) is not int or pid < 2:
        return {"ok": True, "verified": False, "sleeping": False}
    for row in instances or ():
        if row.get("agent", "codex") != agent or row.get("herdrAddress") != address:
            continue
        if not _not_exited(row.get("launcherPid")):
            continue
        if row.get("sleeping"):
            if pid == row.get("launcherPid"):
                return dict(ok=True, verified=True, sleeping=True,
                            instanceId=row.get("instanceId"),
                            launcherPid=row.get("launcherPid"), childPid=0)
            continue
        if (row.get("state") == "running" and pid in (row.get("launcherPid"), row.get("childPid"))
                and _not_exited(row.get("childPid"))):
            if expected is not None:
                actual = row.get("helperOptions") or {}
                if any(actual.get(k) != expected.get(k) for k in ("require_mcp", "mcp_scope")):
                    return {"ok": True, "verified": False, "sleeping": False}
                if not all(actual.get(k) == v for k, v in expected.items()):
                    return {"ok": True, "verified": False, "sleeping": False}
            return dict(ok=True, verified=True, sleeping=False,
                        instanceId=row.get("instanceId"),
                        launcherPid=row.get("launcherPid"), childPid=row.get("childPid"))
    return {"ok": True, "verified": False, "sleeping": False}


def verify(agent, address, pid, expected=None):
    if not available() or not agent or not address or type(pid) is not int or pid < 2:
        return {"ok": True, "verified": False, "sleeping": False}
    args = ["verify", "--agent", agent, "--address", address, "--pid", str(pid)]
    if expected is not None:
        args.extend(["--expected", json.dumps(expected)])
    reply = call(*args, timeout=6)
    if not reply.get("ok"):
        return {"ok": True, "verified": False, "sleeping": False}
    return reply


def control_launchers(instance_ids, action, timeout=8.0, expected=None):
    if not available():
        return {
            "ok": False, "errorCode": "studio_unavailable",
            "error": "未安装支持受管会话接口的 Herdr Studio",
            "results": [
                dict(instanceId=iid, ok=False, status="error",
                     sessionId=None, childPid=None, error="studio_unavailable")
                for iid in dict.fromkeys(instance_ids)
            ],
        }
    budget = max(timeout.values()) if isinstance(timeout, dict) and timeout else float(timeout or 8.0)
    args = [
        "control", "--action", action,
        "--instances", ",".join(dict.fromkeys(instance_ids)),
        "--expected", json.dumps(expected or {}),
        "--timeout", str(budget),
    ]
    return call(*args, timeout=max(15.0, budget * max(1, len(instance_ids)) + 10.0))


def register_session(instance_id, session_id, cwd=None, generation=None):
    args = ["register", "--instance", instance_id, "--session", session_id]
    if cwd:
        args.extend(["--cwd", str(cwd)])
    if generation is not None:
        args.extend(["--generation", str(generation)])
    return call(*args, timeout=8)
