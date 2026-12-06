"""Read and atomically replace explicitly named configuration files."""


from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import errno
import fcntl
import json
import os
from pathlib import Path
import stat
import uuid


MAX_CONFIG_BYTES = 8 * 1024 * 1024
DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
READ_FILE = os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW
PRIVATE_COMPONENTS = frozenset({
    "auth", ".auth", "auth.json", "credentials", ".credentials",
    "credentials.json", "credentials.yaml", ".credentials.yaml",
})


class AgentError(ValueError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Snapshot:
    path: Path
    data: bytes | None
    mode: int | None = None
    version: tuple | None = None


@dataclass(frozen=True)
class Edit:
    snapshot: Snapshot
    data: bytes | None


def absolute(path):
    path = Path(path)
    if not path.is_absolute() or ".." in path.parts or any(ord(ch) < 32 for ch in str(path)):
        raise AgentError("INVALID_PATH", "配置路径必须是无上级跳转的绝对路径。")
    # Darwin exposes the same system-owned temporary tree under both names.
    if os.uname().sysname == "Darwin" and path.parts[:2] in (("/", "var"), ("/", "tmp")):
        path = Path("/private") / path.relative_to("/")
    return path


def _location_error(error):
    if error.errno in (errno.ELOOP, errno.ENOTDIR):
        return AgentError("UNSAFE_PATH", "配置路径含符号链接或非目录组件。")
    return AgentError("CONFIG_IO", "无法访问配置路径。")


def _check_private(path):
    if any(part.lower() in PRIVATE_COMPONENTS for part in path.parts):
        raise AgentError("UNSAFE_PATH", "认证和凭据文件不属于集成配置。")


@contextmanager
def directory(path, *, create=False):
    path = absolute(path)
    _check_private(path)
    fd = os.open("/", DIRECTORY)
    try:
        for name in path.parts[1:]:
            try:
                child = os.open(name, DIRECTORY, dir_fd=fd)
            except FileNotFoundError:
                if not create:
                    raise
                try:
                    os.mkdir(name, mode=0o700, dir_fd=fd)
                except FileExistsError:
                    pass
                child = os.open(name, DIRECTORY, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def _version(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_mode)


def _read_at(path, parent):
    try:
        fd = os.open(path.name, READ_FILE, dir_fd=parent)
    except FileNotFoundError:
        return Snapshot(path, None)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise AgentError("UNSAFE_PATH", "配置目标必须是普通文件。")
        if info.st_size > MAX_CONFIG_BYTES:
            raise AgentError("INVALID_CONFIG", "配置文件超过大小上限。")
        data = stream.read(MAX_CONFIG_BYTES + 1)
        if len(data) > MAX_CONFIG_BYTES:
            raise AgentError("INVALID_CONFIG", "配置文件超过大小上限。")
        if _version(info) != _version(os.fstat(stream.fileno())):
            raise AgentError("CONCURRENT_CHANGE", "配置在读取期间发生变化，可重试。")
    return Snapshot(path, data, stat.S_IMODE(info.st_mode), _version(info))


def read(path):
    path = absolute(path)
    if not path.name:
        raise AgentError("INVALID_PATH", "配置路径必须指向文件。")
    _check_private(path)
    try:
        with directory(path.parent) as parent:
            return _read_at(path, parent)
    except FileNotFoundError:
        return Snapshot(path, None)
    except OSError as error:
        raise _location_error(error) from None


def _check_snapshot(expected, parent):
    if _read_at(expected.path, parent) != expected:
        raise AgentError("CONCURRENT_CHANGE", "配置自读取后发生变化，可重试。")
    with directory(expected.path.parent) as current:
        a = os.fstat(parent)
        b = os.fstat(current)
        if (a.st_dev, a.st_ino) != (b.st_dev, b.st_ino):
            raise AgentError("CONCURRENT_CHANGE", "配置目录在写入前发生变化，可重试。")


def _replace(expected, data, new_mode=None):
    path = expected.path
    with directory(path.parent, create=data is not None) as parent:
        _check_snapshot(expected, parent)
        if data is None:
            os.unlink(path.name, dir_fd=parent)
            return Snapshot(path, None)
        name = f".ferret-{uuid.uuid4().hex}.tmp"
        fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                     0o600, dir_fd=parent)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
                stream.flush()
                mode = expected.mode if new_mode is None else new_mode
                os.fchmod(stream.fileno(), 0o600 if mode is None else mode)
                os.fsync(stream.fileno())
            _check_snapshot(expected, parent)
            os.replace(name, path.name, src_dir_fd=parent, dst_dir_fd=parent)
            return _read_at(path, parent)
        finally:
            try:
                os.unlink(name, dir_fd=parent)
            except FileNotFoundError:
                pass


def _sync_parent(path):
    with directory(path.parent) as parent:
        try:
            os.fsync(parent)
        except OSError as error:
            if error.errno not in (errno.EINVAL, errno.ENOTSUP):
                raise


def commit(edits):
    """Precheck the complete write set and revert committed files on failure."""
    pending = [edit for edit in edits if edit.snapshot.data != edit.data]
    if len({edit.snapshot.path for edit in pending}) != len(pending):
        raise AgentError("INVALID_CONFIG", "一次变更重复指定了配置目标。")
    for edit in pending:
        if read(edit.snapshot.path) != edit.snapshot:
            raise AgentError("CONCURRENT_CHANGE", "配置自读取后发生变化，可重试。")
    changed = []
    try:
        for edit in pending:
            applied = _replace(edit.snapshot, edit.data)
            changed.append((edit, applied))
            _sync_parent(applied.path)
    except (AgentError, OSError) as error:
        unreverted = []
        for edit, applied in reversed(changed):
            try:
                _replace(applied, edit.snapshot.data, edit.snapshot.mode)
                _sync_parent(applied.path)
            except (AgentError, OSError):
                unreverted.append(edit.snapshot.path.name)
        if unreverted:
            names = "、".join(unreverted)
            raise AgentError("ROLLBACK_FAILED", f"配置未完全恢复，请核对 {names}。") from None
        if isinstance(error, AgentError):
            raise
        raise _location_error(error) from None
    return bool(changed)


@contextmanager
def lock(path):
    path = absolute(path)
    _check_private(path)
    try:
        with directory(path.parent, create=True) as parent:
            flags = os.O_CREAT | os.O_RDWR | os.O_NONBLOCK | os.O_NOFOLLOW
            fd = os.open(path.name, flags, 0o600, dir_fd=parent)
            try:
                if not stat.S_ISREG(os.fstat(fd).st_mode):
                    raise AgentError("UNSAFE_PATH", "配置锁必须是普通文件。")
                fcntl.flock(fd, fcntl.LOCK_EX)
                if _version(os.fstat(fd)) != _version(os.stat(
                        path.name, dir_fd=parent, follow_symlinks=False)):
                    raise AgentError("CONCURRENT_CHANGE", "配置锁自打开后发生变化，可重试。")
                yield
            finally:
                os.close(fd)
    except OSError as error:
        raise _location_error(error) from None


class Transaction:
    """Keep combined updates to a file in one replacement."""

    def __init__(self):
        self.snapshots = {}
        self.changes = {}

    def snapshot(self, path):
        path = absolute(path)
        if path not in self.snapshots:
            self.snapshots[path] = read(path)
        return self.snapshots[path]

    def read(self, path):
        snapshot = self.snapshot(path)
        return self.changes.get(snapshot.path, snapshot.data)

    def write(self, path, data):
        snapshot = self.snapshot(path)
        self.changes[snapshot.path] = data

    def commit(self):
        for snapshot in self.snapshots.values():
            if read(snapshot.path) != snapshot:
                raise AgentError("CONCURRENT_CHANGE", "配置自读取后发生变化，可重试。")
        return commit(Edit(self.snapshots[path], data) for path, data in self.changes.items())


def _object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("duplicate key")
        obj[key] = value
    return obj


def _invalid_number(_value):
    raise ValueError("invalid JSON number")


def json_object(data):
    if data is None:
        return {}
    try:
        value = json.loads(data.decode("utf-8"), object_pairs_hook=_object,
                           parse_constant=_invalid_number)
        if isinstance(value, dict):
            return value
    except (ValueError, RecursionError):
        pass
    raise AgentError("INVALID_CONFIG", "配置文件不是有效的 JSON 对象。")


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()
