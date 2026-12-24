"""Bound remote tools, with sandbox decisions and local auditing."""

from contextlib import ExitStack, contextmanager
from functools import lru_cache
import json
from pathlib import Path
import subprocess
import threading

from . import binding, ssh_pool


@lru_cache(maxsize=2)
def _program(filename):
    return Path(__file__).with_name(filename).read_text(encoding="utf-8")


def _request(host, program, action, arguments, *, data=b"", timeout=30, raw=False,
             retryable=True):
    output = ssh_pool.run_remote_python(host, _program(program), action, arguments,
                                        stdin_bytes=data, timeout=timeout, retryable=retryable)
    return output if raw else json.loads(output)


_HELPER = "remote_helper.py"
_COMMANDS = "remote_commands.py"

_PATH_LOCKS = {}
_PATH_LOCKS_GUARD = threading.Lock()


def _path_lock(probe_host, target):
    """Return the lock serializing mutations of one remote path."""
    key = (probe_host, target)
    with _PATH_LOCKS_GUARD:
        lock = _PATH_LOCKS.get(key)
        if lock is None:
            lock = _PATH_LOCKS[key] = threading.Lock()
        return lock


@contextmanager
def _path_locks(probe_host, targets):
    # Sorted acquisition prevents deadlocks between overlapping move operations.
    with ExitStack() as stack:
        for probe, target in sorted({(probe_host, target) for target in targets}):
            stack.enter_context(_path_lock(probe, target))
        yield


def list_remote(host, path):
    return _request(host, _HELPER, "list_dir", {"path": binding.normalize_remote_path(path)})


def remote_info(workspace):
    binding.append_audit(workspace.mirror_dir, "remote_info", {})
    return workspace.info()


def _file_tool(workspace, tool, action, path, *, operation="read", data=b"", ssh_timeout=30,
               retryable=True, **args):
    binding.check_sandbox(workspace.sandbox, operation, path, workspace.remote_path)
    target = binding.normalize_remote_path(path, workspace.remote_path)
    if operation in binding.WRITE_OPERATIONS:
        # Advisory for every sandbox: full-access may resolve through a symlink.
        args["workspace_root"] = workspace.remote_path
        if workspace.sandbox == "workspace-write":
            args["root"] = workspace.remote_path
    binding.append_audit(workspace.mirror_dir, tool, {"path": target, "action": action})
    return _request(workspace.probe_host, _HELPER, action, {"path": target, **args},
                    data=data, timeout=ssh_timeout, retryable=retryable)


def remote_list_dir(workspace, path="."):
    return _file_tool(workspace, "remote_list_dir", "list_dir", path)


def remote_stat(workspace, path):
    return _file_tool(workspace, "remote_stat", "stat", path)


def remote_read(workspace, path, offset=0, limit=None, max_bytes=120000):
    number(offset, "offset", 0, 1_000_000)
    if limit is not None:
        number(limit, "limit", 0, 100_000)
    number(max_bytes, "max_bytes", 1, 2_097_152)
    return _file_tool(workspace, "remote_read", "read_file", path,
                      offset=offset, limit=limit, max_bytes=max_bytes)


def _preview_enabled():
    # Long-lived MCP sessions must see toggle changes without restarting.
    path = Path.home() / "Library/Application Support/Ferret/config.json"
    try:
        preview = json.loads(path.read_bytes())["agentFeatures"]["preview"]
        return any(isinstance(row, dict) and row.get("enabled") is True
                   for row in preview.values())
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return False


def _auto_mirror(workspace, target, info, data=None):
    # Imported locally: cache_ops imports this module at its top level.
    from . import cache_ops
    try:
        return cache_ops.mirror_written_file(workspace, target, info, data=data)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, subprocess.SubprocessError):
        # The remote write already succeeded; a local cache failure must not fail it.
        return None


INTERNAL_FIELDS = ("resolvedInsideWorkspace", "cacheConsistent")


def _write_result(workspace, target, info, data=None):
    # Never cache when a symlink resolved outside the workspace or a concurrent
    # writer changed the file after our atomic replace.
    eligible = (info.get("resolvedInsideWorkspace") is True
                and info.get("cacheConsistent") is not False
                and _preview_enabled())
    local_path = _auto_mirror(workspace, target, info, data) if eligible else None
    result = {key: value for key, value in info.items() if key not in INTERNAL_FIELDS}
    if local_path is not None:
        result["localPath"] = local_path
    return result


def remote_write(workspace, path, content):
    data = content.encode("utf-8")
    target = binding.normalize_remote_path(path, workspace.remote_path)
    with _path_lock(workspace.probe_host, target):
        info = _file_tool(workspace, "remote_write", "write_file", path,
                          operation="write", data=data, make_parents=True, retryable=False)
        return _write_result(workspace, target, info, data)


def remote_edit(workspace, path, old_string, new_string, replace_all=False):
    target = binding.normalize_remote_path(path, workspace.remote_path)
    with _path_lock(workspace.probe_host, target):
        info = _file_tool(workspace, "remote_edit", "edit_file", path, operation="write",
                          old_string=old_string, new_string=new_string, replace_all=replace_all,
                          retryable=False)
        return _write_result(workspace, target, info)


def remote_search(workspace, pattern, path=".", literal=False, max_matches=100, timeout=10):
    number(max_matches, "max_matches", 1, 1000)
    number(timeout, "timeout", 1, 60)
    return _file_tool(workspace, "remote_search", "search", path, ssh_timeout=timeout + 12,
                      pattern=pattern, literal=literal, max_matches=max_matches, timeout=timeout)


def remote_fs_op(workspace, operation, path, destination=None, recursive=False):
    if operation not in ("mkdir", "move", "remove"):
        raise ValueError(f"Unknown filesystem operation: {operation}")
    binding.check_sandbox(workspace.sandbox, "fs_op", path, workspace.remote_path)
    if destination is not None:
        binding.check_sandbox(workspace.sandbox, "fs_op", destination, workspace.remote_path)
        destination = binding.normalize_remote_path(destination, workspace.remote_path)
    target = binding.normalize_remote_path(path, workspace.remote_path)
    args = {"path": target, "operation": operation, "destination": destination,
            "recursive": recursive}
    if workspace.sandbox == "workspace-write":
        args["root"] = workspace.remote_path
    binding.append_audit(workspace.mirror_dir, "remote_fs_op", args)
    targets = [target] if destination is None else [target, destination]
    with _path_locks(workspace.probe_host, targets):
        return _request(workspace.probe_host, _HELPER, "fs_op", args, retryable=False)


def number(value, name, minimum, maximum=None):
    if type(value) is not int or value < minimum:
        raise ValueError(f"{name} must be an integer >= {minimum}")
    if maximum is not None and value > maximum:
        raise ValueError(f"{name} must be <= {maximum}")


def remote_exec(workspace, command, subdir="", timeout=30, max_output=120000, background=False):
    binding.check_sandbox(workspace.sandbox, "exec", subdir, workspace.remote_path)
    number(timeout, "timeout", 1)
    number(max_output, "max_output", 1)
    path = binding.normalize_remote_path(subdir or ".", workspace.remote_path)
    binding.append_audit(workspace.mirror_dir, "remote_exec", {"path": path, "background": background})
    args = {"path": path, "command": command}
    if background:
        return _request(workspace.probe_host, _COMMANDS, "launch", args, timeout=timeout,
                        retryable=False)
    return _request(workspace.probe_host, _COMMANDS, "foreground",
                    {**args, "timeout": timeout, "max_output": max_output}, timeout=timeout + 12,
                    retryable=False)


def remote_job(workspace, action, job_id, tail_lines=100):
    if action not in ("status", "kill"):
        raise ValueError(f"Unknown job action: {action}")
    binding.check_sandbox(workspace.sandbox, "exec" if action == "kill" else "read",
                          workspace.remote_path, workspace.remote_path)
    number(tail_lines, "tail_lines", 0)
    args = {"action": action, "job_id": job_id, "tail_lines": tail_lines}
    binding.append_audit(workspace.mirror_dir, "remote_job", args)
    return _request(workspace.probe_host, _COMMANDS, "job", args,
                    retryable=action == "status")


def documents(workspace, names, max_bytes):
    binding.check_sandbox(workspace.sandbox, "read", ".", workspace.remote_path)
    binding.append_audit(workspace.mirror_dir, "refresh-docs", {"paths": names})
    return _request(workspace.probe_host, _HELPER, "documents",
                    dict(base=workspace.remote_path, names=names, max_bytes=max_bytes))


def stat_many(workspace, paths, *, expand=False, regular_only=False):
    return _request(workspace.probe_host, _HELPER, "stat_many",
                    {"base": workspace.remote_path, "paths": paths, "expand": expand, "regular_only": regular_only})


def fetch_blob(workspace, path, max_bytes, expected=None, *, regular_only=False):
    output = _request(workspace.probe_host, _HELPER, "fetch_blob", {
        "path": binding.normalize_remote_path(path, workspace.remote_path), "root": workspace.remote_path,
        "max_bytes": max_bytes, "expected": expected, "regular_only": regular_only,
    }, raw=True, timeout=120, retryable=True)
    if len(output) > max_bytes or (expected is not None and len(output) != expected["size"]):
        raise ValueError(f"SSH transfer returned an unexpected byte count: {path}")
    return output


def push_blob(workspace, path, data, expected, *, force=False):
    binding.check_sandbox(workspace.sandbox, "write", path, workspace.remote_path)
    target = binding.normalize_remote_path(path, workspace.remote_path)
    with _path_lock(workspace.probe_host, target):
        info = _request(workspace.probe_host, _HELPER, "write_file", {
            "path": target, "root": workspace.remote_path,
            "check_expected": not force, "expected": expected, "make_parents": True,
        }, data=data, timeout=120, retryable=False)
    # Never leak the internal resolution flag; cache consistency stays visible
    # so cache_push can refuse to record a baseline the remote no longer matches.
    info.pop("resolvedInsideWorkspace", None)
    return info
