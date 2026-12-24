"""Host-wide admission across independent ferret-remote stdio processes."""
from contextlib import contextmanager, ExitStack
import fcntl
import os
import subprocess
import time


SLOTS = 4
COOLDOWN = 8


class CooldownError(ValueError):
    code = "SSH_COOLDOWN"


def _lock(path):
    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(fd)
        return None
    except BaseException:
        os.close(fd)
        raise
    return fd


@contextmanager
def admit(socket, timeout, cancelled):
    deadline = time.monotonic() + timeout
    failure = socket.with_suffix(".down")
    with ExitStack() as locks:
        slot = None
        while True:
            cancelled()
            left = deadline - time.monotonic()
            if left <= 0:
                raise subprocess.TimeoutExpired(["ssh", "waiting for session"], timeout)
            if slot is None:
                for index in range(SLOTS):
                    slot = _lock(socket.with_suffix(f".slot-{index}"))
                    if slot is not None:
                        locks.callback(os.close, slot)
                        break
            if slot is not None:
                # Once OpenSSH publishes its socket, waiting clients can multiplex
                # even if the command that established the master is still running.
                if socket.exists():
                    break
                try:
                    delay = COOLDOWN - (time.time() - failure.stat().st_mtime)
                    if 0 < delay <= COOLDOWN:
                        raise CooldownError("SSH 连接刚中断，正在冷却，请稍后重试。")
                except FileNotFoundError:
                    pass
                leader = _lock(socket.with_suffix(".start"))
                if leader is not None:
                    locks.callback(os.close, leader)
                    break
            time.sleep(min(left, 0.05))
        yield left, failure


def record(result, failure):
    # Never retry a command here. Avoid reconnect storms after transport loss.
    if result.returncode != 255:
        failure.unlink(missing_ok=True)
    elif any(part in result.stderr.lower() for part in (
            b"connection closed by ", b"connection reset by ", b"connection refused",
            b"connection timed out", b"no route to host", b"kex_exchange_identification:")):
        failure.touch(mode=0o600)
