"""No-follow dirfd traversal, atomic writes and progress-aware deletes."""

import json
import os
import secrets
import stat
import tempfile

DIR_FLAGS = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
FILE_FLAGS = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)


class SessionError(Exception):
    """A validation or safety failure that must abort the operation."""


class PartialTreeError(SessionError):
    """Deletion stopped after some entries were already removed."""

    def __init__(self, message, removed, freed):
        super().__init__(message)
        self.removed = list(removed)
        self.freed = int(freed)


def check_component(name):
    if not isinstance(name, str) or name in ("", ".", "..") or "/" in name or "\x00" in name:
        raise SessionError("拒绝非法路径分量：%r" % (name,))
    return name


def open_dir(path):
    try:
        return os.open(path, DIR_FLAGS)
    except OSError as error:
        raise SessionError("无法打开目录 %s：%s" % (path, error.strerror))


def open_dir_at(parent_fd, name):
    check_component(name)
    try:
        return os.open(name, DIR_FLAGS, dir_fd=parent_fd)
    except OSError as error:
        raise SessionError("无法打开子目录 %s：%s" % (name, error.strerror))


def lstat_at(parent_fd, name):
    check_component(name)
    try:
        return os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
    except OSError as error:
        raise SessionError("无法读取 %s：%s" % (name, error.strerror))


def list_names(fd):
    try:
        return sorted(os.listdir(fd))
    except OSError as error:
        raise SessionError("无法列出目录：%s" % error.strerror)


def identity_of(info):
    return "%d:%d" % (info.st_dev, info.st_ino)


identity = identity_of


def _open_parts(root, parts, want_file=False):
    """Open root/parts; every component after root is O_NOFOLLOW."""
    fd = open_dir(root)
    try:
        for index, name in enumerate(parts):
            check_component(name)
            last = index == len(parts) - 1
            try:
                if last and want_file:
                    next_fd = os.open(name, FILE_FLAGS, dir_fd=fd)
                else:
                    next_fd = open_dir_at(fd, name)
            except SessionError:
                raise
            except OSError as error:
                raise SessionError("无法打开 %s：%s" % (path_of(root, parts), error.strerror))
            old_fd = fd
            fd = next_fd
            os.close(old_fd)
    except BaseException:
        os.close(fd)
        raise
    return fd


def lstat_parts(root, parts):
    if not parts:
        raise SessionError("缺少目标路径")
    fd = _open_parts(root, parts[:-1])
    try:
        return lstat_at(fd, parts[-1])
    finally:
        os.close(fd)


def path_of(root, parts):
    return root.rstrip(os.sep) + os.sep + os.sep.join(parts)


def regular_file(root, parts):
    info = lstat_parts(root, parts)
    if not stat.S_ISREG(info.st_mode):
        raise SessionError("目标不是普通文件：%s" % path_of(root, parts))
    return info


def open_regular_file(root, parts):
    """Open an existing regular file without following links."""
    if not parts:
        raise SessionError("缺少目标路径")
    info = lstat_parts(root, parts)
    target = path_of(root, parts)
    if stat.S_ISLNK(info.st_mode):
        raise SessionError("拒绝跟随软链接：%s" % target)
    if not stat.S_ISREG(info.st_mode):
        raise SessionError("目标不是普通文件：%s" % target)
    parent = _open_parts(root, parts[:-1])
    try:
        name = check_component(parts[-1])
        try:
            fd = os.open(name, FILE_FLAGS, dir_fd=parent)
        except OSError as error:
            raise SessionError("无法打开文件 %s：%s" % (target, error.strerror))
    finally:
        os.close(parent)
    opened = os.fstat(fd)
    if not stat.S_ISREG(opened.st_mode) or identity_of(opened) != identity_of(info):
        os.close(fd)
        raise SessionError("文件身份在打开时变化：%s" % target)
    return fd


def entry(root, parts, kind, size=None):
    info = lstat_parts(root, parts)
    if stat.S_ISLNK(info.st_mode):
        raise SessionError("拒绝跟随软链接：%s" % path_of(root, parts))
    if stat.S_ISDIR(info.st_mode):
        size, files, _ = tree_stat(root, parts)
    else:
        size, files = info.st_size, 1
    return {"path": path_of(root, parts), "bytes": int(size), "kind": kind,
            "fileCount": files, "identity": identity(info)}


def tree_stat(root, parts):
    """Return (bytes, files, dirs); refuses symlinks and special files."""
    fd = _open_parts(root, parts)
    try:
        info = os.fstat(fd)
        if not stat.S_ISDIR(info.st_mode):
            return int(info.st_size), 1, 0
        total = files = folders = 0
        for name in list_names(fd):
            child = lstat_at(fd, name)
            if stat.S_ISLNK(child.st_mode):
                raise SessionError("目录内含软链接，拒绝统计：%s" % path_of(root, parts + [name]))
            if stat.S_ISDIR(child.st_mode):
                sub = tree_stat(root, parts + [name])
                total += sub[0]
                files += sub[1]
                folders += sub[2] + 1
            elif stat.S_ISREG(child.st_mode):
                total += int(child.st_size)
                files += 1
            else:
                raise SessionError("目录内含特殊文件，拒绝统计：%s" % path_of(root, parts + [name]))
        return total, files, folders
    finally:
        os.close(fd)


def read_bytes(root, parts, limit):
    fd = _open_parts(root, parts, want_file=True)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise SessionError("目标不是普通文件：%s" % path_of(root, parts))
        chunks, total = [], 0
        while total < limit:
            chunk = os.read(fd, min(65536, limit - total))
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
        return b"".join(chunks)
    finally:
        os.close(fd)


def read_json_file(path, limit=8 * 1024 * 1024):
    if not os.path.isfile(path) or os.path.islink(path):
        return None
    try:
        with open(path, "rb") as handle:
            data = handle.read(limit)
        return json.loads(data.decode("utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return None


def read_json(root, parts, limit=8 * 1024 * 1024):
    try:
        return json.loads(read_bytes(root, parts, limit).decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise SessionError("JSON 无法解析：%s" % path_of(root, parts))


def _unlink_checked(parent_fd, name, info, target):
    current = lstat_at(parent_fd, name)
    if stat.S_ISLNK(current.st_mode):
        raise SessionError("目标被替换为软链接：%s" % target)
    if identity_of(current) != identity_of(info):
        raise SessionError("删除前身份复核失败：%s" % target)
    os.unlink(name, dir_fd=parent_fd)


def remove_file(root, parts, expected=None):
    """Unlink one regular file, refusing symlinks and identity swaps."""
    if not parts:
        raise SessionError("缺少删除目标")
    parent = _open_parts(root, parts[:-1])
    try:
        name = check_component(parts[-1])
        info = lstat_at(parent, name)
        target = path_of(root, parts)
        if stat.S_ISLNK(info.st_mode):
            raise SessionError("目标被替换为软链接：%s" % target)
        if not stat.S_ISREG(info.st_mode):
            raise SessionError("目标不是普通文件：%s" % target)
        if expected and identity_of(info) != expected:
            raise SessionError("目标身份已变化：%s" % target)
        _unlink_checked(parent, name, info, target)
    finally:
        os.close(parent)
    return int(info.st_size)


def _remove_entry(root, parent_fd, name, rel, expected, removed, freed):
    """Delete one directory through open parent descriptors."""
    target = path_of(root, rel)
    info = lstat_at(parent_fd, name)
    if stat.S_ISLNK(info.st_mode):
        raise SessionError("目标被替换为软链接：%s" % target)
    if not stat.S_ISDIR(info.st_mode):
        raise SessionError("remove_tree 仅删除目录：%s" % target)
    if expected and identity_of(info) != expected:
        raise SessionError("目标身份已变化：%s" % target)
    fd = open_dir_at(parent_fd, name)
    try:
        current = os.fstat(fd)
        if not stat.S_ISDIR(current.st_mode) or identity_of(current) != identity_of(info):
            raise SessionError("目录身份在删除过程中变化：%s" % target)
        names = list_names(fd)
        children = {}
        for child in names:
            check_component(child)
            child_info = lstat_at(fd, child)
            if stat.S_ISLNK(child_info.st_mode):
                raise SessionError("目录内含软链接，拒绝删除：%s" % path_of(root, rel + [child]))
            if not (stat.S_ISDIR(child_info.st_mode) or stat.S_ISREG(child_info.st_mode)):
                raise SessionError("目录内含特殊文件，拒绝删除：%s" % path_of(root, rel + [child]))
            children[child] = child_info
        for child in names:
            child_info = children[child]
            if stat.S_ISDIR(child_info.st_mode):
                _remove_entry(root, fd, child, rel + [child],
                              identity_of(child_info), removed, freed)
            else:
                child_target = path_of(root, rel + [child])
                _unlink_checked(fd, child, child_info, child_target)
                removed.append(child_target)
                freed[0] += int(child_info.st_size)
        current_entry = lstat_at(parent_fd, name)
        if stat.S_ISLNK(current_entry.st_mode) or identity_of(current_entry) != identity_of(current):
            raise SessionError("目录名称在删除前变化：%s" % target)
        os.rmdir(name, dir_fd=parent_fd)
    finally:
        os.close(fd)
    removed.append(target)


def remove_tree(root, parts, expected=None):
    """Recursively remove a directory. Files must use remove_file."""
    if not parts:
        raise SessionError("缺少删除目标")
    parent = _open_parts(root, parts[:-1])
    removed, freed = [], [0]
    try:
        name = check_component(parts[-1])
        info = lstat_at(parent, name)
        if stat.S_ISLNK(info.st_mode):
            raise SessionError("目标被替换为软链接：%s" % path_of(root, parts))
        if not stat.S_ISDIR(info.st_mode):
            raise SessionError("remove_tree 仅删除目录：%s" % path_of(root, parts))
        try:
            _remove_entry(root, parent, name, parts, expected, removed, freed)
        except OSError as error:
            raise PartialTreeError("删除中断：%s" % error, removed, freed[0]) from error
        except SessionError as error:
            if removed or freed[0]:
                raise PartialTreeError(str(error), removed, freed[0]) from error
            raise
    finally:
        os.close(parent)
    return freed[0], removed


def atomic_write_at(root, parts, data, mode=0o600):
    """Replace a file through its parent dirfd without following links."""
    if not parts:
        raise SessionError("缺少写入目标")
    name = check_component(parts[-1])
    target = path_of(root, parts)
    parent = _open_parts(root, parts[:-1])
    temporary = None
    created = False
    try:
        try:
            old = os.stat(name, dir_fd=parent, follow_symlinks=False)
            if stat.S_ISLNK(old.st_mode):
                raise SessionError("拒绝写入软链接：%s" % target)
            if not stat.S_ISREG(old.st_mode):
                raise SessionError("拒绝写入非普通文件：%s" % target)
            mode = stat.S_IMODE(old.st_mode)
        except FileNotFoundError:
            pass
        temporary = ".ferret-tmp-%d-%s-%s" % (
            os.getpid(), secrets.token_hex(4), name[:32])
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL |
                     getattr(os, "O_NOFOLLOW", 0), 0o600, dir_fd=parent)
        created = True
        try:
            view = memoryview(data)
            while view:
                written = os.write(fd, view)
                view = view[written:]
            os.fchmod(fd, mode)
            os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(temporary, name, src_dir_fd=parent, dst_dir_fd=parent)
        created = False
        try:
            os.fsync(parent)
        except OSError:
            pass
    except OSError as error:
        raise SessionError("写入 %s 失败：%s" % (target, error.strerror))
    finally:
        if created:
            try:
                os.unlink(temporary, dir_fd=parent)
            except OSError:
                pass
        os.close(parent)


def filter_jsonl(path, drop, invalid=None):
    if not os.path.isfile(path) or os.path.islink(path):
        return 0
    try:
        if os.stat(path).st_size > 64 * 1024 * 1024:
            raise SessionError("JSONL 过大，拒绝原地重写：%s" % path)
        with open(path, "rb") as handle:
            raw = handle.read()
    except OSError as error:
        raise SessionError("读取 %s 失败：%s" % (path, error.strerror))
    kept, removed = [], 0
    for line in raw.splitlines(keepends=True):
        try:
            record = json.loads(line.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            kept.append(line)
            continue
        if not isinstance(record, dict):
            kept.append(line)
            if invalid is not None:
                invalid.append(line)
            continue
        if drop(record):
            removed += 1
        else:
            kept.append(line)
    if removed:
        parent, name = os.path.split(path)
        atomic_write_at(parent, [name], b"".join(kept))
    return removed
