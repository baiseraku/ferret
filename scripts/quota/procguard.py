"""Track and reap only the child processes created by this quota run."""

import atexit
import os
import signal
import subprocess
import threading
import time
from typing import Dict, Optional

_LOCK = threading.RLock()
_CHILDREN = {}  # id(process) -> (Popen, tag)
_SHUTTING_DOWN = False
_SPAWNING = 0


def spawn_managed(tag: str, command, **kwargs):
    """Spawn under the guard; a shutdown signal cannot slip into the gap."""
    global _SPAWNING
    with _LOCK:
        if _SHUTTING_DOWN:
            raise RuntimeError("quota process guard is shutting down")
        _SPAWNING += 1
    try:
        kwargs.setdefault("start_new_session", True)
        process = subprocess.Popen(command, **kwargs)
    except BaseException:
        with _LOCK:
            _SPAWNING -= 1
        raise
    with _LOCK:
        shutting_down = _SHUTTING_DOWN
        _CHILDREN[id(process)] = (process, tag)
    if shutting_down:
        try:
            _kill(process)
        finally:
            with _LOCK:
                _CHILDREN.pop(id(process), None)
                _SPAWNING -= 1
        raise RuntimeError("quota process guard is shutting down")
    with _LOCK:
        _SPAWNING -= 1
    return process


def register(process, tag: str) -> None:
    with _LOCK:
        if not _SHUTTING_DOWN:
            _CHILDREN[id(process)] = (process, tag)


def unregister(process) -> None:
    with _LOCK:
        _CHILDREN.pop(id(process), None)


def _signal(process, number) -> None:
    pid = process.pid
    try:
        if os.getpgid(pid) == pid:
            os.killpg(pid, number)
        else:
            process.send_signal(number)
    except OSError:
        pass


def _kill(process) -> None:
    if process.poll() is not None:
        return
    pid = process.pid
    try:
        pgid = pid if os.getpgid(pid) == pid else None
    except OSError:
        pgid = None
    try:
        if pgid is not None:
            os.killpg(pgid, signal.SIGTERM)
        else:
            process.send_signal(signal.SIGTERM)
    except OSError:
        pass
    try:
        process.wait(timeout=0.4)
    except Exception:
        pass
    if pgid is not None:
        try:
            os.killpg(pgid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    else:
        try:
            process.send_signal(signal.SIGKILL)
        except OSError:
            pass
    if process.poll() is None:
        try:
            process.wait(timeout=0.4)
        except Exception:
            pass


def terminate_process(process) -> None:
    with _LOCK:
        _CHILDREN.pop(id(process), None)
    _kill(process)


def terminate_tag(tag: str) -> None:
    with _LOCK:
        selected = [(key, value[0]) for key, value in _CHILDREN.items() if value[1] == tag]
        for key, _ in selected:
            _CHILDREN.pop(key, None)
    for _, process in selected:
        _kill(process)


def terminate_all() -> None:
    with _LOCK:
        selected = list(_CHILDREN.values())
        _CHILDREN.clear()
    for process, _ in selected:
        _kill(process)


def sanitized_env(env: Optional[dict] = None) -> Dict[str, str]:
    clean = dict(os.environ if env is None else env)
    for key in list(clean):
        upper = str(key).upper()
        if any(part in upper for part in
               ("API_KEY", "APIKEY", "_KEY", "TOKEN", "SECRET", "PASSWORD",
                "COOKIE", "CREDENTIAL", "OAUTH", "AUTH")):
            clean.pop(key, None)
    return clean


def _shutdown(signum) -> None:
    global _SHUTTING_DOWN
    with _LOCK:
        _SHUTTING_DOWN = True
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        with _LOCK:
            if _SPAWNING == 0:
                break
        time.sleep(0.01)
    terminate_all()
    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline:
        with _LOCK:
            if _SPAWNING == 0 and not _CHILDREN:
                break
        terminate_all()
        time.sleep(0.01)
    os._exit(128 + signum)


def install_signal_handlers() -> Dict[int, object]:
    if threading.current_thread() is not threading.main_thread():
        return {}
    previous = {}

    def terminate(signum, frame):
        _shutdown(signum)

    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            previous[sig] = signal.getsignal(sig)
            signal.signal(sig, terminate)
        except (ValueError, OSError):
            pass
    atexit.register(terminate_all)
    return previous


def restore_signal_handlers(previous: Dict[int, object]) -> None:
    for sig, handler in previous.items():
        try:
            signal.signal(sig, handler)
        except (ValueError, OSError):
            pass
