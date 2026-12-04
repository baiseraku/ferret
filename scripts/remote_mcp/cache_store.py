"""Dirfd-anchored cache commits and cache-index record checks."""

from contextlib import contextmanager
import hashlib
import os
from pathlib import Path, PurePosixPath
import stat


def sha256_hex(data):
    return hashlib.sha256(data).hexdigest()


def valid_entry(entry):
    """A baseline must describe size and mtime, and any hash must be valid.

    Legacy records without a ``sha256`` key stay valid; a present but malformed
    hash means the index is corrupted and must not be trusted.
    """
    if not (isinstance(entry, dict)
            and type(entry.get("size")) is int
            and entry["size"] >= 0
            and isinstance(entry.get("mtime"), (int, float))
            and not isinstance(entry.get("mtime"), bool)):
        return False
    return "sha256" not in entry or valid_sha256(entry) is not None


def valid_sha256(entry):
    value = entry.get("sha256") if isinstance(entry, dict) else None
    if isinstance(value, str) and len(value) == 64:
        lowered = value.lower()
        if all(char in "0123456789abcdef" for char in lowered):
            return lowered
    return None


def _parts(relative):
    path = PurePosixPath(relative)
    if path.is_absolute() or not path.parts or ".." in path.parts or "\0" in str(path):
        raise ValueError(f"Expected a relative cache path: {relative!r}")
    return path.parts


def _open_directory(path, dir_fd=None):
    if dir_fd is None:
        return os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    return os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=dir_fd)


def _open_cache(mirror_dir):
    cache = Path(mirror_dir) / "cache"
    try:
        return _open_directory(cache)
    except FileNotFoundError:
        try:
            os.mkdir(cache, 0o700)
        except FileExistsError:
            pass
        try:
            return _open_directory(cache)
        except OSError as error:
            raise ValueError(f"Cache directory is not a real directory: {cache}") from error
    except OSError as error:
        raise ValueError(f"Cache directory is not a real directory: {cache}") from error


@contextmanager
def _parent_directory(mirror_dir, relative, *, create):
    parts = _parts(relative)
    handles = [_open_cache(mirror_dir)]
    try:
        current = handles[0]
        for part in parts[:-1]:
            if create:
                try:
                    os.mkdir(part, 0o700, dir_fd=current)
                except FileExistsError:
                    pass
            try:
                child = _open_directory(part, current)
            except OSError as error:
                raise ValueError(f"Cache path is not a real directory: {part}") from error
            handles.append(child)
            current = child
        yield current, parts[-1]
    finally:
        for handle in reversed(handles):
            os.close(handle)


def read_cached_file(mirror_dir, relative, max_bytes=None):
    """Read a cache file through verified fds without following symlinks.

    Returns ``(data, stat_dict)`` for the regular file that was actually read.
    """
    with _parent_directory(mirror_dir, relative, create=False) as (parent_fd, leaf):
        fd = os.open(leaf, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent_fd)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode):
                raise ValueError(f"Cache target must be a regular file: {relative}")
            limit = -1 if max_bytes is None else max_bytes + 1
            chunks, remaining = [], limit
            while remaining != 0:
                chunk = os.read(fd, 1 << 20 if remaining < 0 else min(remaining, 1 << 20))
                if not chunk:
                    break
                chunks.append(chunk)
                if remaining > 0:
                    remaining -= len(chunk)
            data = b"".join(chunks)
            if max_bytes is not None and len(data) > max_bytes:
                raise ValueError(f"Cached file exceeds {max_bytes} bytes: {relative}")
        finally:
            os.close(fd)
    return data, {"size": info.st_size, "mtime": info.st_mtime,
                  "mtimeNs": info.st_mtime_ns, "mode": stat.S_IMODE(info.st_mode)}


def hash_cached_file(mirror_dir, relative):
    """Stream a cache file's SHA-256 through verified fds, never loading it whole."""
    with _parent_directory(mirror_dir, relative, create=False) as (parent_fd, leaf):
        fd = os.open(leaf, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent_fd)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode):
                raise ValueError(f"Cache target must be a regular file: {relative}")
            digest = hashlib.sha256()
            while True:
                chunk = os.read(fd, 64 * 1024)
                if not chunk:
                    break
                digest.update(chunk)
        finally:
            os.close(fd)
    return digest.hexdigest()


def commit_cached_file(mirror_dir, relative, staged_path):
    """Atomically move a staged file under cache/ without trusting path names."""
    with _parent_directory(mirror_dir, relative, create=True) as (parent_fd, leaf):
        try:
            info = os.lstat(leaf, dir_fd=parent_fd)
        except FileNotFoundError:
            info = None
        if info is not None and not stat.S_ISREG(info.st_mode):
            raise ValueError(f"Cache target must be a regular file: {relative}")
        os.replace(staged_path, leaf, dst_dir_fd=parent_fd)


def remove_cached_file(mirror_dir, relative):
    """Best-effort unlink of a cache file reached through verified directory fds."""
    with _parent_directory(mirror_dir, relative, create=False) as (parent_fd, leaf):
        try:
            os.unlink(leaf, dir_fd=parent_fd)
        except FileNotFoundError:
            pass
