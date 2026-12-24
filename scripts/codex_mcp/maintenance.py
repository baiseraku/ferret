"""Conservative cleanup of local staging files."""
import fcntl
import os
from pathlib import Path
import re
import stat
import time


def owned_dir(path):
    try:
        info = path.lstat()
        return stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() and path.resolve() == path
    except (OSError, RuntimeError):
        return False


def folders(base):
    if owned_dir(base):
        for path in base.iterdir():
            if re.fullmatch("[0-9a-f]{64}", path.name) and owned_dir(path):
                yield path


def stale(path, cutoff):
    info = path.lstat()
    # Mirror downloads copy remote mtimes. A recent inode change always wins.
    return (stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_nlink == 1
            and max(info.st_mtime, info.st_ctime) < cutoff)


def prune(folder, pattern, cutoff):
    count = 0
    if owned_dir(folder):
        for item in folder.iterdir():
            try:
                if re.fullmatch(pattern, item.name) and stale(item, cutoff):
                    with item.open("rb") as stream:
                        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        if stale(item, cutoff) and os.path.samestat(os.fstat(stream.fileno()), item.lstat()):
                            item.unlink()
                            count += 1
            except OSError:
                continue
    return count


def clean(base, mirrors, now=None):
    now = time.time() if now is None else now
    count = 0
    for folder in folders(base):
        count += prune(folder, r"tmp[a-z0-9_]{8}", now - 86400)
    for mirror in mirrors:
        control = Path(mirror) / ".ferret"
        if not owned_dir(control):
            continue
        try:
            fd = os.open(control, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                count += prune(control / "tmp", r"stage-[a-z0-9_]{8}", now - 86400)
            finally:
                os.close(fd)
        except OSError:
            continue
    return count
