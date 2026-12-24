"""One SSH session per request, with connections reused by OpenSSH."""

from contextlib import contextmanager
import hashlib
import json
import math
import os
from pathlib import Path
import re
import selectors
import shlex
import stat
import subprocess
import threading
import time

from .binding import validate_host
from . import ssh_gate


SOCKET_DIR = Path.home() / "Library/Caches/Ferret/ssh-mux"
STALE_MUX = re.compile(
    rb"control socket connect|mux_client_hello_exchange|mux_client_request_session:"
    rb".*(?:broken pipe|connection reset|read from master failed)|stale control socket",
    re.IGNORECASE,
)
# Only OpenSSH's own refusal to open another session on a busy master. Broader
# wording would also match direct-connection failures and unlink a healthy master.
MUX_BUSY = re.compile(rb"mux_client_request_session:\s*session request failed", re.IGNORECASE)
KEEPALIVE = ("-o", "ServerAliveInterval=10", "-o", "ServerAliveCountMax=2")
MAX_TIMEOUT = 86400.0


class RequestCancelledError(RuntimeError):
    """The MCP client cancelled the request before its SSH command finished."""


class CancelToken:
    """Cancellation flag that also kills the SSH process it currently owns."""

    def __init__(self):
        self._event = threading.Event()
        self._lock = threading.Lock()
        self._process = None

    def is_cancelled(self):
        return self._event.is_set()

    def attach(self, process):
        with self._lock:
            self._process = process
            cancelled = self._event.is_set()
        if cancelled:
            _kill(process)

    def detach(self, process):
        with self._lock:
            if self._process is process:
                self._process = None

    def cancel(self):
        self._event.set()
        with self._lock:
            process = self._process
        if process is not None:
            _kill(process)


def _kill(process):
    # SIGTERM first, then SIGKILL so a wedged ssh client cannot linger.
    for signal in (process.terminate, process.kill):
        try:
            signal()
        except OSError:
            return


def _check_timeout(timeout):
    """Reject non-finite or out-of-range timeouts before spawning anything."""
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)):
        raise ValueError("Invalid SSH timeout")
    if isinstance(timeout, float) and not math.isfinite(timeout):
        raise ValueError("Invalid SSH timeout")
    # Compare directly: arbitrary-size ints like 10**400 never overflow here.
    if timeout <= 0 or timeout > MAX_TIMEOUT:
        raise ValueError("Invalid SSH timeout")


_thread_state = threading.local()


def current_cancel_token():
    return getattr(_thread_state, "token", None)


@contextmanager
def use_cancel_token(token):
    previous = current_cancel_token()
    _thread_state.token = token
    try:
        yield token
    finally:
        _thread_state.token = previous


def _socket_path(host):
    SOCKET_DIR.mkdir(parents=True, mode=0o700, exist_ok=True)
    info = SOCKET_DIR.lstat()
    if not stat.S_ISDIR(info.st_mode):
        raise ValueError(f"Expected a real SSH socket directory: {SOCKET_DIR}")
    if stat.S_IMODE(info.st_mode) != 0o700:
        SOCKET_DIR.chmod(0o700)
    digest = hashlib.sha1(host.encode()).hexdigest()[:12]
    return SOCKET_DIR / f"mux-{digest}.sock"


def _ssh_argv(host, socket, remote_cmd, mux=True):
    return [
        "/usr/bin/ssh", "-T", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10",
        "-o", "ClearAllForwardings=yes", *KEEPALIVE,
        "-o", f"ControlMaster={'auto' if mux else 'no'}",
        "-o", f"ControlPath={socket if mux else 'none'}",
        "-o", "ControlPersist=10m", "--", host, remote_cmd,
    ]


def _close_stream(stream):
    if stream is None:
        return
    try:
        stream.close()
    except (OSError, ValueError):
        pass


def _stop(process, grace=0.2):
    """Terminate, then kill a still-running child within a bounded time."""
    if process.poll() is not None:
        return
    try:
        process.terminate()
    except OSError:
        return
    try:
        process.wait(timeout=grace)
        return
    except (subprocess.TimeoutExpired, OSError):
        pass
    try:
        process.kill()
    except OSError:
        pass


def _drain(fd, buffer):
    """Read everything currently available; return True at EOF."""
    while True:
        try:
            chunk = os.read(fd, 65536)
        except BlockingIOError:
            return False
        except OSError:
            return True
        if not chunk:
            return True
        buffer.extend(chunk)


def _pump(process, selector, argv, stdin_bytes, timeout, token):
    """Feed stdin and drain stdout/stderr without blocking on a held-open pipe."""
    stdout = bytearray()
    stderr = bytearray()
    view = memoryview(stdin_bytes)
    offset = 0
    stdin_open = bool(view)
    out_eof = err_eof = False
    deadline = time.monotonic() + timeout

    for stream in (process.stdout, process.stderr):
        os.set_blocking(stream.fileno(), False)
        selector.register(stream, selectors.EVENT_READ)
    if stdin_open:
        os.set_blocking(process.stdin.fileno(), False)
        selector.register(process.stdin, selectors.EVENT_WRITE)
    else:
        _close_stream(process.stdin)

    while not (out_eof and err_eof):
        if token.is_cancelled():
            raise RequestCancelledError("Request cancelled during SSH command")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise subprocess.TimeoutExpired(argv, timeout)
        events = selector.select(min(0.1, remaining))
        if not events:
            # OpenSSH mux children can exit while the master keeps their pipes
            # open. No readable data and a dead child is a complete result.
            if process.poll() is not None:
                break
            continue
        for key, _ in events:
            stream = key.fileobj
            if stream is process.stdin:
                if not stdin_open:
                    continue
                if offset >= len(view):
                    stdin_open = False
                    selector.unregister(stream)
                    _close_stream(stream)
                    continue
                try:
                    written = os.write(stream.fileno(), view[offset:offset + 65536])
                except BlockingIOError:
                    continue
                except OSError:
                    written = 0
                offset += written
                if offset >= len(view) or not written:
                    stdin_open = False
                    selector.unregister(stream)
                    _close_stream(stream)
            elif stream is process.stdout:
                if _drain(stream.fileno(), stdout):
                    out_eof = True
                    selector.unregister(stream)
            elif _drain(stream.fileno(), stderr):
                err_eof = True
                selector.unregister(stream)
    # Both output pipes reached EOF: let a process that is already exiting finish
    # instead of SIGTERMing it during cleanup (it would report -15 instead of 0).
    while process.poll() is None and not stdin_open:
        if token.is_cancelled():
            raise RequestCancelledError("Request cancelled during SSH command")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise subprocess.TimeoutExpired(argv, timeout)
        try:
            process.wait(timeout=min(0.05, remaining))
        except subprocess.TimeoutExpired:
            continue
    return bytes(stdout), bytes(stderr)


def _run(argv, stdin_bytes, timeout, token=None):
    _check_timeout(timeout)
    if token is None:
        # Kept identical to the historical call so tests can patch subprocess.run.
        return subprocess.run(argv, input=stdin_bytes, capture_output=True, timeout=timeout)
    if token.is_cancelled():
        raise RequestCancelledError("Request cancelled before SSH started")
    # Create the selector first: an EMFILE failure here must never leave a
    # running Popen or its open pipes behind.
    selector = selectors.DefaultSelector()
    try:
        process = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE)
    except BaseException:
        selector.close()
        raise
    token.attach(process)
    try:
        try:
            stdout, stderr = _pump(process, selector, argv, stdin_bytes, timeout, token)
        except BaseException:
            token.detach(process)
            _stop(process)
            raise
    finally:
        selector.close()
        token.detach(process)
        # Close every pipe before waiting: a duplicate held by the mux master
        # must never turn cleanup into a second, unbounded communicate().
        for stream in (process.stdin, process.stdout, process.stderr):
            _close_stream(stream)
        if process.poll() is None:
            _stop(process)
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            try:
                process.kill()
            except OSError:
                pass
            try:
                process.wait(timeout=2)
            except (subprocess.TimeoutExpired, OSError):
                pass
        except OSError:
            pass
    if token.is_cancelled():
        raise RequestCancelledError("Request cancelled during SSH command")
    return subprocess.CompletedProcess(argv, process.returncode, stdout, stderr)


_mux_locks = {}
_mux_locks_guard = threading.Lock()


def _mux_lock(host):
    with _mux_locks_guard:
        lock = _mux_locks.get(host)
        if lock is None:
            lock = _mux_locks[host] = threading.Lock()
        return lock


def _mux_alive(socket, host):
    try:
        check = subprocess.run(
            ["/usr/bin/ssh", "-O", "check", "-o", f"ControlPath={socket}", "--", host],
            capture_output=True, timeout=2,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return check.returncode == 0


def _evict(socket, before_info):
    """Unlink a stale socket only if it is still the exact inode we probed.

    Callers hold the per-host mux lock; another process may have replaced the
    socket between our failed connection and this check.
    """
    if before_info is None:
        return
    try:
        current = socket.lstat()
    except OSError:
        return
    if not stat.S_ISSOCK(current.st_mode):
        return
    if (before_info.st_dev, before_info.st_ino) != (current.st_dev, current.st_ino):
        return
    try:
        socket.unlink()
    except OSError:
        pass


def run_ssh(probe_host, remote_cmd, stdin_bytes=b"", timeout=30, retryable=True):
    _check_timeout(timeout)
    host = validate_host(probe_host)
    socket = _socket_path(host)
    token = current_cancel_token()
    def check_cancelled():
        if token is not None and token.is_cancelled():
            raise RequestCancelledError("Request cancelled before SSH started")

    with ssh_gate.admit(socket, timeout, check_cancelled) as (remaining, failure):
        result = _session(host, socket, remote_cmd, stdin_bytes, remaining, token, retryable)
        ssh_gate.record(result, failure)
        return result


def _session(host, socket, remote_cmd, stdin_bytes, timeout, token, retryable):
    deadline = time.monotonic() + timeout
    mux = True
    for attempt in range(2):
        used_mux = mux
        argv = _ssh_argv(host, socket, remote_cmd, mux)
        try:
            before_info = socket.lstat() if used_mux else None
        except OSError:
            before_info = None
        try:
            remaining = deadline - time.monotonic() if attempt else timeout
            if remaining <= 0:
                raise subprocess.TimeoutExpired(argv, timeout)
            result = _run(argv, stdin_bytes, remaining, token)
        except subprocess.TimeoutExpired:
            # The mux master may be wedged, but a direct retry never used the
            # socket, so never inspect or unlink it in that case. Never replay.
            if used_mux:
                with _mux_lock(host):
                    if not _mux_alive(socket, host):
                        _evict(socket, before_info)
            raise
        if result.returncode != 255:
            return result
        stale = used_mux and not attempt and STALE_MUX.search(result.stderr)
        busy = used_mux and not attempt and MUX_BUSY.search(result.stderr)
        if stale:
            # The master is gone whatever the caller does; evict it once.
            with _mux_lock(host):
                _evict(socket, before_info)
            if not retryable:
                return result
            continue
        if busy:
            # The shared master is healthy but out of sessions; never unlink it.
            if not retryable:
                return result
            mux = False
            continue
        return result
    return result


def run_remote_python(probe_host, helper_code, action, args, stdin_bytes=b"", timeout=30,
                      retryable=True):
    # Framing JSON on stdin leaves room for large edits without exceeding the shell's argv limit.
    frame = json.dumps({"action": action, "args": args}, ensure_ascii=True).encode() + b"\n"
    command = "python3 -c " + shlex.quote(helper_code)
    result = run_ssh(probe_host, command, frame + stdin_bytes, timeout, retryable=retryable)
    if result.returncode:
        detail = result.stderr.decode(errors="replace").strip()
        raise ValueError(f"SSH operation {action} failed ({result.returncode}): {detail or 'no error output'}")
    return result.stdout
