"""Background application launch is separate from handing off a thread."""
import os
import pwd
from pathlib import Path
import subprocess
import uuid
import threading


_launch_lock = threading.Lock()


def base_dir():
    return Path.home() / "Library/Application Support/Ferret/codex-agy"


def enabled():
    return (base_dir() / "launch-desktop").is_file()


def ensure_running():
    if not enabled():
        return "disabled"
    # LaunchServices coalesces launches across MCP processes. Never pass a
    # thread URL here: the helper may already have an active writer.
    with _launch_lock:
        return _open()


def reveal(tid):
    return _open(tid)


def _open(tid=None):
    # Alternate/test homes must never navigate the user's desktop.
    home = Path.home()
    if home != Path(pwd.getpwuid(os.getuid()).pw_dir) or (
            Path(os.environ.get("CODEX_HOME") or home / ".codex").resolve() != (home / ".codex").resolve()):
        return "separate_home"
    try:
        app = "com.openai.codex"
        running = subprocess.run(["/usr/bin/lsappinfo", "find", "bundleID=" + app],
                                 capture_output=True, timeout=2, check=True)
        if tid is None:
            if running.stdout.strip():
                return "running"
            subprocess.run(["/usr/bin/open", "-g", "-b", app], capture_output=True, timeout=4, check=True)
            return "launch_requested"
        if not running.stdout.strip():
            return "not_running"
        url = "codex://threads/" + str(uuid.UUID(tid))
        subprocess.run(["/usr/bin/open", "-g", "-b", app, url], capture_output=True, timeout=4, check=True)
        return "requested"
    except (OSError, ValueError, subprocess.SubprocessError):
        return "unavailable"
