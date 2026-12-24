"""Resolve local mirror bindings and enforce workspace path boundaries."""

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import posixpath
import re
import stat
from urllib.parse import unquote, urlsplit


MIRROR_ROOT = Path.home() / "FerretWorkspaces"
SANDBOX_MODES = ("read-only", "workspace-write", "full-access")
WRITE_OPERATIONS = {"write", "fs_op"}
BINDING_NAMES = ("binding.json", "meta.json")
BINDING_FIELDS = ("id", "name", "serverName", "probeHost", "remotePath", "sandbox", "createdAt")


class NotRemoteMirrorError(ValueError):
    """No valid remote binding was found for the local directory."""


@dataclass(frozen=True)
class Binding:
    mirror_dir: Path
    id: str
    name: str
    server_name: str
    probe_host: str
    remote_path: str
    sandbox: str
    created_at: str

    @property
    def cache_dir(self):
        return self.mirror_dir / "cache"

    def metadata(self):
        return {
            "version": 1, "id": self.id, "name": self.name, "serverName": self.server_name,
            "probeHost": self.probe_host, "remotePath": self.remote_path,
            "sandbox": self.sandbox, "createdAt": self.created_at,
        }

    def info(self):
        return {**self.metadata(), "mirrorPath": str(self.mirror_dir), "cachePath": str(self.cache_dir)}


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def normalize_remote_path(path, root="/"):
    if not isinstance(path, str) or not path or any(ord(char) < 32 for char in path):
        raise ValueError("Expected a nonempty remote path without control characters")
    path = path if path.startswith("/") else posixpath.join(root, path)
    return "/" + posixpath.normpath(path).lstrip("/")


def validate_host(host):
    if (not isinstance(host, str) or not host or host.startswith("-")
            or not re.fullmatch(r"[A-Za-z0-9_.@:\[\]%-]+", host)
            or host.count("@") > 1 or host.split("@")[-1].startswith("-")):
        raise ValueError("Expected an SSH host or config alias")
    return host


def sanitize_segment(value):
    return re.sub(r"[^A-Za-z0-9_-]+", "-", value).strip("-_")[:80] or "root"


def short_hash(value):
    return hashlib.sha1(value.encode()).hexdigest()[:6]


def mirror_id(probe_host, remote_path):
    return hashlib.sha256((probe_host + "\0" + remote_path).encode()).hexdigest()


def mirror_dir_for(mirror_root, server_name, probe_host, remote_path):
    root = Path(mirror_root).expanduser().resolve()
    remote_path = normalize_remote_path(remote_path)
    name = f"remote-{sanitize_segment(server_name)}-{sanitize_segment(posixpath.basename(remote_path))}"
    for path in sorted(root.glob("remote-*")):
        try:
            workspace = load_binding(path)
        except NotRemoteMirrorError:
            continue
        if (workspace.probe_host, workspace.remote_path) == (probe_host, remote_path):
            return path
    hashes = (short_hash(remote_path), short_hash(probe_host + "\0" + remote_path))
    for path in (root / name, *(root / f"{name}-{suffix}" for suffix in hashes)):
        if not os.path.lexists(path):
            return path
    raise ValueError(f"Mirror name and hash paths are occupied under {root}")


def load_binding(mirror_dir):
    path = Path(mirror_dir).expanduser().absolute()
    error = f"{path} is a local directory without valid Ferret remote mirror metadata"
    try:
        if path.is_symlink() or path == path.parent:
            raise NotRemoteMirrorError(error)
        path = path.resolve()
        if any(ord(char) < 32 for char in str(path)):
            raise NotRemoteMirrorError(error)
        fd = os.open(path / ".ferret", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            candidates = [_read_binding_file(fd, name) for name in BINDING_NAMES]
        finally:
            os.close(fd)
        current, legacy = candidates
        if current is not None and legacy is not None and any(
            current.get(key) != legacy.get(key) for key in ("version", *BINDING_FIELDS)
        ):
            raise ValueError("Ferret mirror binding files disagree")
        data = current if current is not None else legacy
        if not isinstance(data, dict):
            raise ValueError("Expected a Ferret mirror binding")
        if type(data["version"]) is not int or data["version"] != 1:
            raise ValueError("Unsupported metadata version")
        for key in BINDING_FIELDS:
            if not isinstance(data[key], str) or not data[key]:
                raise ValueError(f"Invalid metadata field {key}")
        if (data["sandbox"] not in SANDBOX_MODES
                or normalize_remote_path(data["remotePath"]) != data["remotePath"]):
            raise ValueError("Invalid sandbox or remote path")
        validate_host(data["probeHost"])
        return Binding(path, data["id"], data["name"], data["serverName"], data["probeHost"],
                       data["remotePath"], data["sandbox"], data["createdAt"])
    except NotRemoteMirrorError:
        raise
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
        raise NotRemoteMirrorError(error) from exc


def _read_binding_file(directory_fd, name):
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory_fd)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, "rb") as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > 64 * 1024:
            raise ValueError("Invalid Ferret binding file")
        data = json.loads(file.read(64 * 1024 + 1))
        if not isinstance(data, dict):
            raise ValueError("Invalid Ferret binding data")
        return data


def find_mirror(start_dir):
    try:
        current = Path(start_dir).expanduser().resolve()
    except (OSError, ValueError, RuntimeError) as exc:
        raise NotRemoteMirrorError(f"Cannot resolve local directory {start_dir!r} to a Ferret mirror") from exc
    for _ in range(13):
        control = current / ".ferret"
        if control.is_symlink() or any(os.path.lexists(control / name) for name in BINDING_NAMES):
            return load_binding(current)
        if current.parent == current:
            break
        current = current.parent
    return None


def resolve_binding(workspace_arg=None, roots=None, cwd=None, *, mirror_root=None):
    if workspace_arg is not None:
        if not isinstance(workspace_arg, str) or not workspace_arg:
            raise NotRemoteMirrorError("Specify an absolute mirror path or a Ferret workspace ID")
        if Path(workspace_arg).is_absolute():
            # An explicit local directory must never fall through to another binding.
            return load_binding(workspace_arg)
        if not re.fullmatch(r"[A-Za-z0-9_-]+", workspace_arg):
            raise NotRemoteMirrorError("Specify an absolute mirror path or a Ferret workspace ID")
        root = Path(mirror_root or MIRROR_ROOT).expanduser()
        if root.is_dir():
            for path in sorted(root.glob("remote-*")):
                try:
                    binding = load_binding(path)
                except NotRemoteMirrorError:
                    continue
                if binding.id == workspace_arg:
                    return binding
        raise NotRemoteMirrorError(f"{workspace_arg!r} is not a Ferret workspace ID under {root}")

    bindings = {}
    for root in roots or ():
        uri = root.get("uri") if isinstance(root, dict) else os.fspath(root)
        if not isinstance(uri, str):
            continue
        if uri.startswith("file:"):
            address = urlsplit(uri)
            if address.netloc not in ("", "localhost"):
                continue
            uri = unquote(address.path)
        if not Path(uri).is_absolute():
            continue
        binding = find_mirror(uri)
        if binding:
            bindings[binding.mirror_dir] = binding
    if len(bindings) > 1:
        raise NotRemoteMirrorError("Multiple MCP roots are Ferret mirrors. Pass the absolute workspace path")
    if bindings:
        return next(iter(bindings.values()))
    start = cwd if cwd is not None else Path.cwd()
    binding = find_mirror(start)
    if binding is None:
        raise NotRemoteMirrorError(
            f"{start} is a local directory outside a Ferret remote mirror. Pass workspace with an absolute mirror path"
        )
    return binding


def check_sandbox(mode, operation, remote_target, remote_root):
    if mode not in SANDBOX_MODES or operation not in {"read", "exec", *WRITE_OPERATIONS}:
        raise ValueError("Unknown sandbox mode or operation")
    if mode == "read-only" and operation != "read":
        raise PermissionError(f"read-only sandbox denies {operation}")
    if mode == "workspace-write" and operation == "exec":
        raise PermissionError("workspace-write 禁止执行远程命令或终止任务。仅 full-access 允许，勿自行修改权限。")
    if mode == "workspace-write" and operation in WRITE_OPERATIONS:
        root = PurePosixPath(normalize_remote_path(remote_root))
        if not remote_target.startswith("/"):
            remote_target = posixpath.join(str(root), remote_target)
        parts = PurePosixPath("/" + remote_target.lstrip("/")).parts
        if parts[:len(root.parts)] == root.parts:
            depth = len(root.parts)
            for part in parts[depth:]:
                depth += -1 if part == ".." else 1
                if depth < len(root.parts):
                    break
            else:
                return
        raise PermissionError(f"{operation} target {remote_target!r} escapes remote workspace {str(root)!r}")


def real_child(directory, name, *, create=False):
    path = directory / name
    if path.is_symlink():
        raise ValueError(f"Expected a real mirror directory: {path}")
    if create:
        path.mkdir(mode=0o700, exist_ok=True)
    if not path.is_dir():
        raise ValueError(f"Missing mirror directory: {path}")
    return path


@contextmanager
def directory_lock(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        info = os.fstat(fd)
        current = path.lstat()
        if (info.st_dev, info.st_ino) != (current.st_dev, current.st_ino):
            raise ValueError(f"Mirror directory changed while acquiring its lock: {path}")
        yield
    finally:
        os.close(fd)


def safe_cache_path(mirror_dir, rel_path):
    mirror = Path(mirror_dir).resolve()
    relative = PurePosixPath(rel_path)
    if relative.is_absolute() or not relative.parts or ".." in relative.parts or "\0" in str(relative):
        raise ValueError(f"Expected a file path inside the mirror cache: {rel_path!r}")
    path = mirror / "cache"
    for part in ("", *relative.parts):
        path = path / part
        if path.is_symlink():
            raise ValueError(f"Cache paths cannot use symlinks: {path}")
    return path


def append_audit(mirror_dir, tool, detail):
    control = real_child(Path(mirror_dir), ".ferret")
    record = json.dumps({"at": utc_now(), "tool": tool, **detail}, ensure_ascii=True) + "\n"
    fd = os.open(control / "audit.log", os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "ab", buffering=0) as log:
        log.write(record.encode())
