"""On-demand file transfers and per-file cache baselines."""

import json
import os
from pathlib import PurePosixPath
import stat

from . import binding, cache_store, mirror_docs, mirror_fs, remote_ops


MAX_FILES = 200
AUTO_CACHE_MAX_BYTES = 2 * 1024 * 1024
MAX_INDEX_BYTES = 4 * 1024 * 1024


def _reserved(path):
    return any(part.startswith(".ferret") for part in PurePosixPath(path).parts)


def _paths(workspace, paths, *, expand=False):
    if not paths or len(paths) > MAX_FILES:
        raise ValueError(f"Select between 1 and {MAX_FILES} paths")
    selected, skipped = [], []
    for path in paths:
        if not isinstance(path, str) or any(ord(char) < 32 for char in path):
            raise ValueError("Cache paths must be relative strings without control characters")
        if not expand or path != ".":
            binding.safe_cache_path(workspace.mirror_dir, path)
        relative = PurePosixPath(path).as_posix()
        if _reserved(relative):
            skipped.append(relative)
        elif relative not in selected:
            selected.append(relative)
    return selected, skipped


def _index(control):
    path = control / "cache-index.json"
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return {}
    except OSError as error:
        raise ValueError(f"Invalid cache index: {path}") from error
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_INDEX_BYTES:
            raise ValueError(f"Invalid cache index: {path}")
        chunks, remaining = [], MAX_INDEX_BYTES + 1
        while remaining > 0:
            chunk = os.read(fd, min(remaining, 1 << 20))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        raw = b"".join(chunks)
    finally:
        os.close(fd)
    if len(raw) > MAX_INDEX_BYTES:
        raise ValueError(f"Invalid cache index: {path}")
    try:
        data = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeError, RecursionError) as error:
        raise ValueError(f"Invalid cache index: {path}") from error
    if not isinstance(data, dict):
        raise ValueError(f"Invalid cache index: {path}")
    for key, entry in data.items():
        if not isinstance(key, str) or not cache_store.valid_entry(entry):
            raise ValueError(f"Invalid cache index entry {key!r}: {path}")
    return data


def _fingerprint(info):
    if not cache_store.valid_entry(info):
        return None
    return (info["size"], info["mtime"])


def _local_stat(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode):
        raise ValueError(f"Expected a regular cached file: {path}")
    return {"size": info.st_size, "mtime": info.st_mtime, "mtimeNs": info.st_mtime_ns,
            "mode": stat.S_IMODE(info.st_mode)}


def _content_matches(mirror, relative, entry):
    expected = cache_store.valid_sha256(entry)
    if expected is None:
        return True
    try:
        return cache_store.hash_cached_file(mirror, relative) == expected
    except (OSError, ValueError):
        return False


def _local_matches_baseline(mirror, relative, local_stat, entry):
    if local_stat is None or not cache_store.valid_entry(entry):
        return False
    if (local_stat["size"], local_stat["mtime"]) != (entry["size"], entry["mtime"]):
        return False
    # Legacy records have no content hash; size and mtime are the best baseline.
    return _content_matches(mirror, relative, entry)


def _record(workspace, control, index, relative, info, sha256=None):
    entry = {"size": info["size"], "mtime": info["mtime"], "cachedAt": binding.utc_now()}
    if sha256 is None:
        sha256 = cache_store.valid_sha256(index.get(relative))
    if sha256 is not None:
        entry["sha256"] = sha256
    candidate = {**index, relative: entry}
    payload = (json.dumps(candidate, indent=2, ensure_ascii=True) + "\n").encode("utf-8")
    if len(payload) > MAX_INDEX_BYTES:
        raise ValueError("Cache index exceeds maximum size")
    index[relative] = entry
    mirror_fs.write_json(workspace.mirror_dir, control / "cache-index.json", index)


def _conflict(local, remote, base, direction, *, local_hash_changed=False):
    if local_hash_changed and base is not None:
        # A same-size, same-mtime edit still differs from the recorded content,
        # so a matching fingerprint alone must not be trusted as "unchanged".
        if remote != base:
            return "both-changed"
        return "local-changed" if direction == "pull" else None
    if local == remote:
        return None
    if base is None and local is not None and remote is not None:
        return "no-shared-baseline"
    local_changed, remote_changed = local != base, remote != base
    if local_changed and remote_changed:
        return "both-changed"
    if direction == "pull" and local_changed:
        return "local-changed"
    if direction == "push" and remote_changed:
        return "remote-changed"
    return None


def _plan(workspace, inventory, index, direction, result, force):
    planned = []
    for relative, remote in inventory.items():
        if _reserved(relative):
            result["skipped"].append(relative)
            continue
        local_path = binding.safe_cache_path(workspace.mirror_dir, relative)
        local = _local_stat(local_path)
        if direction == "push" and (local is None or (remote and remote["type"] != "file")):
            raise ValueError(f"Expected a cached file and a regular remote destination: {relative}")
        entry = index.get(relative)
        base = _fingerprint(entry)
        local_fp = _fingerprint(local)
        # Only a same-fingerprint local file can hide a content edit; any other
        # local file is already "local changed", so hashing it is wasted work.
        hash_changed = (not force and local_fp is not None and local_fp == base
                        and cache_store.valid_sha256(entry) is not None
                        and not _content_matches(workspace.mirror_dir, relative, entry))
        reason = None if force else _conflict(local_fp, _fingerprint(remote), base,
                                              direction, local_hash_changed=hash_changed)
        if reason is not None:
            result["conflicts"].append({"path": relative, "reason": reason})
        else:
            planned.append((relative, local, remote, hash_changed))
    return planned


def _unchanged(workspace, relative, previous):
    local = binding.safe_cache_path(workspace.mirror_dir, relative)
    if _local_stat(local) != previous:
        raise ValueError(f"Cached file changed during transfer: {local}")
    return local


def _mtime_ns(info):
    return info["mtimeNs"] if "mtimeNs" in info else round(info["mtime"] * 1_000_000_000)


def cache_pull(workspace, paths, max_file_bytes=20 * 1024 * 1024, force=False, *, regular_only=False):
    remote_ops.number(max_file_bytes, "max_file_bytes", 1)
    binding.check_sandbox(workspace.sandbox, "read", ".", workspace.remote_path)
    mirror = workspace.mirror_dir
    requested, skipped = _paths(workspace, paths, expand=not regular_only)
    result = {"pulled": [], "conflicts": [], "skipped": skipped, "localPaths": {}}
    control = binding.real_child(mirror, ".ferret")
    with binding.directory_lock(control):
        binding.append_audit(mirror, "remote_cache_pull", {"paths": requested, "force": force})
        index = _index(control)
        options = {"regular_only": True} if regular_only else {"expand": True}
        inventory = remote_ops.stat_many(workspace, requested, **options) if requested else {}
        if regular_only and any(not info or info["type"] != "file" for info in inventory.values()):
            raise ValueError("Expected an existing regular remote file")
        plan = _plan(workspace, inventory, index, "pull", result, force)
        for relative, local, remote, _ in plan:
            if remote["size"] > max_file_bytes:
                skipped.append(relative)
                continue
            local_path = binding.safe_cache_path(mirror, relative)
            data = None
            if force or _fingerprint(local) != _fingerprint(remote):
                options = {"regular_only": True} if regular_only else {}
                data = remote_ops.fetch_blob(workspace, relative, max_file_bytes, remote, **options)
                mode = local["mode"] if local else 0o600
                with mirror_fs.staged_file(mirror, data, mode=mode, mtime_ns=_mtime_ns(remote)) as staged:
                    _unchanged(workspace, relative, local)
                    cache_store.commit_cached_file(mirror, relative, staged)
                result["pulled"].append(relative)
            else:
                # The file is already up to date in cache/, so it is skipped but still linkable.
                skipped.append(relative)
            result["localPaths"][relative] = str(local_path)
            digest = cache_store.sha256_hex(data) if data is not None else None
            _record(workspace, control, index, relative, remote, sha256=digest)
    return result


def _workspace_relative(workspace, remote_target):
    root = PurePosixPath(workspace.remote_path)
    target = PurePosixPath(remote_target)
    if target == root or root not in target.parents:
        return None
    return target.relative_to(root).as_posix()


def _rollback_cached_file(mirror, relative, local, previous):
    """Best-effort restore after a cache-index write fails."""
    try:
        if local is None:
            cache_store.remove_cached_file(mirror, relative)
        elif previous is not None:
            with mirror_fs.staged_file(mirror, previous, mode=local["mode"],
                                       mtime_ns=local["mtimeNs"]) as staged:
                cache_store.commit_cached_file(mirror, relative, staged)
    except (OSError, ValueError):
        # The next write will see an untracked cache file and leave it alone.
        pass


def mirror_written_file(workspace, remote_target, remote_info, data=None):
    """Best-effort local copy of a file just written remotely.

    Returns the local cache path, or None when the target is ineligible, the
    local cache holds unsaved work, or the file is too large to auto-mirror.
    """
    relative = _workspace_relative(workspace, remote_target)
    if relative is None or _reserved(relative):
        return None
    if not isinstance(remote_info, dict):
        return None
    size, mtime = remote_info.get("size"), remote_info.get("mtime")
    if type(size) is not int or size < 0 or not isinstance(mtime, (int, float)):
        return None
    if isinstance(mtime, bool) or size > AUTO_CACHE_MAX_BYTES:
        return None
    if data is not None and len(data) != size:
        # A concurrent remote write no longer matches the data we were handed.
        return None
    mirror = workspace.mirror_dir
    local_path = binding.safe_cache_path(mirror, relative)
    control = binding.real_child(mirror, ".ferret")
    with binding.directory_lock(control):
        index = _index(control)
        local = _local_stat(local_path)
        previous = None
        if local is not None:
            if local["size"] > AUTO_CACHE_MAX_BYTES:
                return None
            if not _local_matches_baseline(mirror, relative, local, index.get(relative)):
                # Untracked or unpushed local cache changes must never be overwritten.
                return None
            try:
                previous = cache_store.read_cached_file(mirror, relative)[0]
            except (OSError, ValueError):
                return None
        if data is None:
            # Only spend an SSH round-trip once the local cache is known to be safe.
            data = remote_ops.fetch_blob(workspace, relative, AUTO_CACHE_MAX_BYTES, remote_info)
        if len(data) != size:
            return None
        mode = local["mode"] if local else 0o600
        with mirror_fs.staged_file(mirror, data, mode=mode, mtime_ns=_mtime_ns(remote_info)) as staged:
            _unchanged(workspace, relative, local)
            cache_store.commit_cached_file(mirror, relative, staged)
        try:
            _record(workspace, control, index, relative, remote_info,
                    sha256=cache_store.sha256_hex(data))
        except Exception:
            # Keep cache/ matching the cache-index baseline that is still on disk.
            _rollback_cached_file(mirror, relative, local, previous)
            raise
    return str(local_path)


def _upload_file(workspace, relative, local, remote, force, local_hash_changed):
    target = _unchanged(workspace, relative, local)
    original = target.read_bytes()
    _unchanged(workspace, relative, local)
    data = original
    if target.name in mirror_docs.DOC_NAMES:
        data = mirror_docs.strip_managed_block(data.decode()).encode()
    if (not force and not local_hash_changed and data == original
            and _fingerprint(local) == _fingerprint(remote)):
        return remote, False, None, True
    with mirror_fs.staged_file(workspace.mirror_dir, data, mode=local["mode"]) as staged:
        info = remote_ops.push_blob(workspace, relative, staged.read_bytes(), remote, force=force)
        cache_consistent = info.pop("cacheConsistent", True)
        if not cache_consistent:
            # A concurrent writer won the replace: keep the local cache and its
            # index baseline untouched so the next sync reconciles explicitly.
            return info, True, None, False
        _unchanged(workspace, relative, local)
        modified = _mtime_ns(info)
        os.utime(staged, ns=(modified, modified))
        cache_store.commit_cached_file(workspace.mirror_dir, relative, staged)
    return info, True, cache_store.sha256_hex(data), True


def cache_push(workspace, paths, force=False):
    binding.check_sandbox(workspace.sandbox, "write", ".", workspace.remote_path)
    mirror = workspace.mirror_dir
    requested, skipped = _paths(workspace, paths)
    result = {"pushed": [], "conflicts": [], "skipped": skipped}
    control = binding.real_child(mirror, ".ferret")
    with binding.directory_lock(control):
        binding.append_audit(mirror, "remote_cache_push", {"paths": requested, "force": force})
        index = _index(control)
        inventory = remote_ops.stat_many(workspace, requested) if requested else {}
        plan = _plan(workspace, inventory, index, "push", result, force)
        for relative, local, remote, hash_changed in plan:
            try:
                info, uploaded, digest, consistent = _upload_file(
                    workspace, relative, local, remote, force, hash_changed)
            except (mirror_docs.MarkerError, UnicodeDecodeError):
                result["conflicts"].append({"path": relative, "reason": "invalid-instruction-document",
                                            "message": "请检查 UTF-8 编码和 Ferret 标记是否成对，未上传此文件"})
                continue
            result["pushed" if uploaded else "skipped"].append(relative)
            if consistent:
                _record(workspace, control, index, relative, info, sha256=digest)
            else:
                result["conflicts"].append({"path": relative, "reason": "remote-changed"})
    return result
