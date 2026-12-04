"""Shared safety primitives: UUIDs, lsof probing, SQLite snapshots, JSON views.

Low-level no-follow traversal and atomic writes live in :mod:`fs_safe` and are
re-exported here for the stores. All reads of live SQLite files go through a
temporary copy so that no WAL or SHM sidecar is ever created in the real storage
directory; SQLite paths are validated as regular files inside their root first.
"""

import errno
import json
import os
import re
import shutil
import sqlite3
import stat
import subprocess
import tempfile
import urllib.parse

from .fs_safe import (  # noqa: F401 - re-exported for stores and tests
    DIR_FLAGS, FILE_FLAGS, PartialTreeError, SessionError, atomic_write_at, check_component,
    entry, filter_jsonl, identity, identity_of, list_names, lstat_at, lstat_parts, open_dir,
    open_dir_at, open_regular_file, path_of, read_bytes, read_json, read_json_file,
    regular_file, remove_file, remove_tree, tree_stat,
)

UUID_RE = re.compile(r"\A[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
                     r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\Z")
LSOF = "/usr/sbin/lsof"
DB_SIDECARS = ("", "-wal", "-shm", "-journal")


def is_uuid(value):
    return isinstance(value, str) and UUID_RE.match(value) is not None


def require_uuid(value):
    if not is_uuid(value):
        raise SessionError("拒绝非标准 UUID：%r" % (value,))
    return value.lower()


def require_source(value):
    if value not in ("codex", "agy-cli", "agy-desktop", "dsh"):
        raise SessionError("未知会话来源：%r" % (value,))
    return value


def _db_relative_parts(root, db_path):
    root = os.path.abspath(root)
    path = os.path.abspath(db_path)
    relative = os.path.relpath(path, root)
    if relative == os.pardir or relative.startswith(os.pardir + os.sep) or os.path.isabs(relative):
        raise SessionError("SQLite 库不在存储根内：%s" % db_path)
    return [part for part in relative.split(os.sep) if part not in ("", ".")]


def ensure_regular_db_in_root(root, db_path):
    """Reject a symlinked root, symlinked components, DB file or sidecars."""
    root = os.path.abspath(root)
    path = os.path.abspath(db_path)
    parts = _db_relative_parts(root, path)
    try:
        root_info = os.lstat(root)
    except OSError as error:
        raise SessionError("无法检查存储根 %s：%s" % (root, error.strerror))
    if stat.S_ISLNK(root_info.st_mode):
        raise SessionError("存储根是软链接，拒绝操作：%s" % root)
    if not stat.S_ISDIR(root_info.st_mode):
        raise SessionError("存储根不是目录：%s" % root)
    current = root
    for component in parts:
        current = os.path.join(current, component)
        try:
            info = os.lstat(current)
        except OSError as error:
            raise SessionError("无法检查 SQLite 路径 %s：%s" % (current, error.strerror))
        if stat.S_ISLNK(info.st_mode):
            raise SessionError("SQLite 路径含软链接，拒绝操作：%s" % current)
    try:
        main = os.lstat(path)
    except OSError as error:
        raise SessionError("无法检查 SQLite 库 %s：%s" % (db_path, error.strerror))
    if not stat.S_ISREG(main.st_mode):
        raise SessionError("SQLite 库不是普通文件：%s" % db_path)
    real_root = os.path.realpath(root)
    real_path = os.path.realpath(path)
    if real_path != real_root and not real_path.startswith(real_root + os.sep):
        raise SessionError("SQLite 库解析后不在存储根内：%s" % db_path)
    for suffix in DB_SIDECARS[1:]:
        sidecar = path + suffix
        if not os.path.lexists(sidecar):
            continue
        info = os.lstat(sidecar)
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
            raise SessionError("SQLite 伴随文件不是普通文件：%s" % sidecar)
    return path


def sqlite_connect_rw(root, db_path):
    """Open an existing DB read-write after validating and binding its inode."""
    ensure_regular_db_in_root(root, db_path)
    info = os.lstat(db_path)
    connection = sqlite3.connect(
        "file:%s?mode=rw" % urllib.parse.quote(db_path), uri=True, timeout=3)
    try:
        rows = connection.execute("PRAGMA database_list").fetchall()
        opened = next((row[2] for row in rows if row[1] == "main"), "")
        if not opened:
            raise SessionError("SQLite 未报告主库路径：%s" % db_path)
        opened_info = os.lstat(opened)
        if identity_of(opened_info) != identity_of(info):
            raise SessionError("SQLite 连接对象与校验目标不一致：%s" % db_path)
        after = os.lstat(db_path)
        if identity_of(after) != identity_of(info):
            raise SessionError("SQLite 库在打开时被替换：%s" % db_path)
        ensure_regular_db_in_root(root, db_path)
    except Exception:
        connection.close()
        raise
    return connection


def sqlite_db_parts(root, db_path):
    """No-follow relative components for a validated DB path."""
    return _db_relative_parts(os.path.abspath(root), db_path)


def _copy_opened_file(source_fd, destination):
    with open(destination, "wb") as writer:
        while True:
            chunk = os.read(source_fd, 1024 * 1024)
            if not chunk:
                break
            writer.write(chunk)


def sqlite_rows(db_path, queries, root=None):
    """Copy DB + WAL/SHM/journal through no-follow FDs, then query the copy."""
    root = os.path.abspath(root or os.path.dirname(os.path.abspath(db_path)))
    ensure_regular_db_in_root(root, db_path)
    parts = _db_relative_parts(root, db_path)
    temp = tempfile.mkdtemp(prefix="ferret-session-db-")
    base = os.path.basename(db_path)
    try:
        for suffix in DB_SIDECARS:
            source = db_path + suffix
            if suffix and not os.path.lexists(source):
                continue
            source_parts = parts[:-1] + [parts[-1] + suffix]
            try:
                fd = open_regular_file(root, source_parts)
            except SessionError:
                if suffix and not os.path.lexists(source):
                    continue
                raise
            try:
                _copy_opened_file(fd, os.path.join(temp, base + suffix))
            finally:
                os.close(fd)
        connection = sqlite3.connect(os.path.join(temp, base))
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA query_only=ON")
            output = []
            for sql, params in queries:
                output.append([dict(row) for row in connection.execute(sql, params).fetchall()])
            return output
        finally:
            connection.close()
    except sqlite3.Error as error:
        raise SessionError("SQLite 读取失败 %s：%s" % (db_path, error))
    finally:
        shutil.rmtree(temp, ignore_errors=True)


def table_names(db_path):
    return {row["name"] for row in sqlite_rows(
        db_path, [("SELECT name FROM sqlite_master WHERE type IN ('table','view')", ())])[0]}


def write_json_file(path, data):
    parent, name = os.path.dirname(path), os.path.basename(path)
    if not os.path.isdir(parent) or os.path.islink(path):
        raise SessionError("拒绝写入非普通路径：%s" % path)
    fd, temporary = tempfile.mkstemp(prefix=".ferret-json-", dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        try:
            mode = stat.S_IMODE(os.stat(path).st_mode)
        except OSError:
            mode = 0o600
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def update_json_file(path, mutate):
    data = read_json_file(path)
    if data is None:
        raise SessionError("JSON 缺失或损坏：%s" % path)
    result = mutate(data)
    if result is False:
        return False
    write_json_file(path, data)
    return True


def count_jsonl(path, key, value):
    if not os.path.isfile(path) or os.path.islink(path):
        return 0
    count = 0
    try:
        with open(path, "rb") as handle:
            for line in handle:
                try:
                    record = json.loads(line.decode("utf-8"))
                except (ValueError, UnicodeDecodeError):
                    continue
                if isinstance(record, dict) and record.get(key) == value:
                    count += 1
    except OSError:
        return 0
    return count


def open_holders(paths, timeout=8):
    """Run lsof live on existing files. Unknown result never means safe."""
    existing = sorted({path for path in paths if path and os.path.lexists(path)})
    if not existing:
        return {"processes": [], "error": None}
    originals = {}
    for path in existing:
        originals[os.path.realpath(path)] = path
    command = [LSOF, "-Fpcn", "--"] + existing
    try:
        result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                timeout=timeout)
    except subprocess.TimeoutExpired:
        return {"processes": [], "error": "lsof 超时，按占用未知处理"}
    except OSError as error:
        return {"processes": [], "error": "lsof 无法执行：%s" % error}
    stderr = result.stderr.decode("utf-8", "replace").strip()
    if result.returncode not in (0, 1) or (result.returncode == 1 and stderr):
        return {"processes": [], "error": "lsof 失败：%s" % (stderr or result.returncode)}
    processes, pid, command_name = [], None, ""
    for line in result.stdout.decode("utf-8", "replace").splitlines():
        if line.startswith("p"):
            pid = int(line[1:]) if line[1:].isdigit() else None
            command_name = ""
        elif line.startswith("c"):
            command_name = line[1:]
        elif line.startswith("n") and pid and pid != os.getpid():
            reported = line[1:]
            path = originals.get(reported) or originals.get(os.path.realpath(reported)) or reported
            item = {"pid": pid, "command": command_name, "path": path}
            if item not in processes:
                processes.append(item)
    return {"processes": processes, "error": None}


def identity_changes(files, expected_identity):
    """Paths whose current dev:ino differs from the confirmed preview map."""
    if expected_identity is None:
        return []
    changes = []
    for entry in files:
        path = entry.get("path")
        if expected_identity.get(path) != entry.get("identity"):
            changes.append(path)
    return changes


def holder_note(holders):
    seen, notes = set(), []
    for item in holders.get("processes") or []:
        key = (item["command"], item["pid"])
        if key not in seen:
            seen.add(key)
            notes.append("%s（PID %s）" % (item["command"] or "进程", item["pid"]))
    return "、".join(notes)


def pid_alive(pid):
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except OSError as error:
        return error.errno == errno.EPERM


def run_command(argv, env=None, timeout=60, cwd=None):
    try:
        result = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                timeout=timeout, env=env, cwd=cwd)
    except subprocess.TimeoutExpired:
        return {"ok": False, "status": None, "stdout": "",
                "error": "命令超时（%ss）：%s" % (timeout, argv[0])}
    except OSError as error:
        return {"ok": False, "status": None, "stdout": "", "error": str(error)}
    stdout = result.stdout.decode("utf-8", "replace")
    stderr = result.stderr.decode("utf-8", "replace")
    return {"ok": result.returncode == 0, "status": result.returncode,
            "stdout": stdout, "stderr": stderr, "error": None}


def find_binary(candidates):
    for candidate in candidates:
        if candidate and os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


def which(name):
    return shutil.which(name)


def verify_identity(identity):
    """Reject previewed targets that were replaced by symlinks or new inodes."""
    for path, expected in (identity or {}).items():
        if not isinstance(path, str) or not isinstance(expected, str):
            raise SessionError("identity 必须是路径到 dev:ino 的字符串映射")
        if not os.path.lexists(path):
            continue
        info = os.lstat(path)
        if stat.S_ISLNK(info.st_mode):
            raise SessionError("目标被替换为软链接：%s" % path)
        if identity_of(info) != expected:
            raise SessionError("目标身份在预览后变化：%s" % path)


def result_item(source, session_id, status, removed=None, pruned=None, residuals=None,
                preserved=None, freed=0, error=None, detail=""):
    return {"source": source, "id": session_id, "status": status,
            "removedPaths": removed or [], "prunedRecords": pruned or [],
            "residuals": residuals or [], "preservedNotes": preserved or [],
            "freedBytes": int(freed), "error": error, "detail": detail}


def residual(path, reason):
    return {"path": path, "reason": reason}


def preview_lines(root, parts, limit=12, max_bytes=96 * 1024):
    try:
        raw = read_bytes(root, parts, max_bytes)
    except SessionError:
        return []
    lines = []
    for line in raw.splitlines():
        try:
            record = json.loads(line.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            continue
        text = extract_text(record)
        if text:
            lines.append(text.strip()[:1200])
        if len(lines) >= limit:
            break
    return lines


def extract_text(record):
    """Best-effort user/assistant text from Codex rollout or AGY transcript."""
    payload = record.get("payload") if isinstance(record, dict) else None
    if isinstance(payload, dict) and payload.get("type") == "message":
        if payload.get("role") in ("developer", "system"):
            return ""
        pieces = [item.get("text", "") for item in payload.get("content") or []
                  if isinstance(item, dict) and item.get("type") in ("input_text", "output_text")]
        if pieces:
            return "\n".join(pieces)
    if isinstance(payload, dict) and payload.get("type") == "task_complete":
        return payload.get("last_agent_message") or ""
    for key in ("text", "content", "display"):
        value = record.get(key) if isinstance(record, dict) else None
        if isinstance(value, str) and value.strip():
            return value
    return ""
