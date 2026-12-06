"""Local mirror storage and atomic staging under .ferret/tmp."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import stat
import tempfile

from . import binding
from .agents.config_io import absolute, directory


@contextmanager
def staged_file(mirror_dir, data, mode=None, mtime_ns=None):
    control = binding.real_child(mirror_dir, ".ferret")
    staging = binding.real_child(control, "tmp", create=True)
    fd, path = tempfile.mkstemp(prefix="stage-", dir=staging)
    try:
        with os.fdopen(fd, "wb") as file:
            file.write(data)
            file.flush()
            if mode is not None:
                os.fchmod(file.fileno(), mode)
            if mtime_ns is not None:
                os.utime(file.fileno(), ns=(mtime_ns, mtime_ns))
        yield Path(path)
    finally:
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass


def write_local(mirror_dir, target, data, *, mode=None):
    if target.is_symlink():
        raise ValueError(f"Mirror file cannot be a symlink: {target}")
    with staged_file(mirror_dir, data, mode=mode) as staged:
        os.replace(staged, target)


def write_json(mirror_dir, target, value):
    data = (json.dumps(value, ensure_ascii=True, indent=2) + "\n").encode()
    write_local(mirror_dir, target, data)


def mirror_stats(path):
    path = Path(path).expanduser().absolute()
    stats = {
        "mirrorPath": str(path), "exists": False,
        "logicalBytes": 0, "allocatedBytes": 0, "cacheBytes": 0,
        "cacheFileCount": 0, "metaBytes": 0, "totalFileCount": 0,
    }
    if path.is_symlink() or not path.is_dir():
        return stats
    stats["exists"] = True

    def raise_error(error):
        raise error

    for directory, dirs, files in os.walk(path, onerror=raise_error):
        parent = Path(directory)
        relative = parent.relative_to(path)
        category = relative.parts[0] if relative.parts else None
        for name in files + [name for name in dirs if (parent / name).is_symlink()]:
            try:
                info = (parent / name).lstat()
            except FileNotFoundError:
                continue
            stats["logicalBytes"] += info.st_size
            stats["allocatedBytes"] += info.st_blocks * 512
            stats["totalFileCount"] += 1
            if category == "cache" and stat.S_ISREG(info.st_mode):
                stats["cacheBytes"] += info.st_size
                stats["cacheFileCount"] += 1
            if category == ".ferret":
                stats["metaBytes"] += info.st_size
    return stats


def empty_directory(directory):
    for child in directory.iterdir():
        if not child.is_symlink() and child.is_dir():
            shutil.rmtree(child)
        else:
            child.unlink()


def clear_cache(path):
    workspace = binding.load_binding(path)
    mirror = workspace.mirror_dir
    control = binding.real_child(mirror, ".ferret")
    with binding.directory_lock(control):
        cache = binding.real_child(mirror, "cache", create=True)
        staging = binding.real_child(control, "tmp", create=True)
        before = mirror_stats(mirror)["logicalBytes"]
        empty_directory(cache)
        empty_directory(staging)
        write_json(mirror, control / "cache-index.json", {})
        after = mirror_stats(mirror)["logicalBytes"]
    return {"mirrorPath": str(mirror), "freedBytes": max(0, before - after)}


def delete_mirror(path, detach=None):
    target = absolute(Path(path).expanduser())
    with directory(target):
        workspace = binding.load_binding(target)
    mirror = workspace.mirror_dir
    control = binding.real_child(mirror, ".ferret")
    with binding.directory_lock(control):
        if workspace != binding.load_binding(mirror):
            raise ValueError("Mirror binding changed before deletion")
        output = {"mirrorPath": str(mirror), "freedBytes": mirror_stats(mirror)["logicalBytes"]}
        if detach is None:
            shutil.rmtree(mirror)
        else:
            output["agentDetach"] = detach(mirror, lambda: shutil.rmtree(mirror))
            if not output["agentDetach"]["ok"]:
                return {"ok": False, "error": "镜像的 Agent 配置解绑失败。", "agentDetach": output["agentDetach"]}
    return output
