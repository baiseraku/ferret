"""Codex session discovery, preview, and native-first guarded cleanup."""

import json
import os
import re
import sqlite3
import stat
import time
import urllib.parse

from . import common
from .codex_cleanup import (GOALS_DB, HISTORY_DB, LOGS_DB, MAIN_DB, MEMORIES_DB,
                            QUEUE_DB, SHARED_DBS, audit_records as _audit_records,
                            cleanup_records as _cleanup_records,
                            remove_files as _remove_files)

SOURCE = "codex"
CODEX_BINARIES = (
    "/opt/homebrew/bin/codex",
    "/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex",
)
SHELL_RE = r"\A(%s)(\.\d+)?\.(sh|zsh|bash)\Z"


def default_root():
    return os.path.expanduser(os.environ.get("CODEX_HOME") or "~/.codex")


def _db(root, name):
    return os.path.join(root, name)


def _threads(root):
    path = _db(root, MAIN_DB)
    if not os.path.isfile(path):
        raise common.SessionError("未找到 Codex 数据库：%s" % path)
    return common.sqlite_rows(path, [("SELECT * FROM threads", ())], root)[0]


def _title(row):
    for key in ("name", "title", "first_user_message", "preview"):
        value = row.get(key)
        if isinstance(value, str) and value.strip():
            return " ".join(value.split())[:240]
    return "(未命名会话)"


def _seconds(row, prefix):
    value = row.get(prefix + "_ms")
    if isinstance(value, (int, float)) and value:
        return float(value) / 1000.0
    value = row.get(prefix + "_at")
    return float(value) if isinstance(value, (int, float)) and value else None


def _relative(root, candidate):
    """Return safe relative components when candidate is an existing path under root."""
    if not isinstance(candidate, str) or not candidate:
        raise common.SessionError("空路径")
    absolute = os.path.abspath(candidate)
    for base in (os.path.abspath(root), os.path.realpath(root)):
        if absolute.startswith(base + os.sep):
            return absolute[len(base) + 1:].split(os.sep)
    raise common.SessionError("路径不在存储根内：%s" % candidate)


def _rollout_parts(root, uuid, stored):
    """Only <root>/sessions|archived_sessions/**-<uuid>.jsonl is accepted."""
    if not isinstance(stored, str):
        return None
    try:
        parts = _relative(root, stored)
    except common.SessionError:
        return None
    if parts[0] not in ("sessions", "archived_sessions") or len(parts) < 2:
        return None
    if not parts[-1].endswith("-" + uuid + ".jsonl"):
        return None
    return parts


def _file_specs(root, uuid, stored, residuals=None):
    specs = []
    parts = _rollout_parts(root, uuid, stored)
    if parts:
        specs.append((parts, "rollout"))
    snapshots = os.path.join(root, "shell_snapshots")
    if os.path.isdir(snapshots) and not os.path.islink(snapshots):
        pattern = re.compile(SHELL_RE % re.escape(uuid))
        for name in sorted(os.listdir(snapshots)):
            if pattern.match(name):
                specs.append((["shell_snapshots", name], "shell-snapshot"))
    references = os.path.join(root, "tui-thread-reference-capabilities")
    if os.path.isdir(references) and not os.path.islink(references):
        for name in (uuid + ".json", uuid):
            if os.path.lexists(os.path.join(references, name)):
                specs.append((["tui-thread-reference-capabilities", name], "tui-reference"))
    result = []
    for parts, kind in specs:
        try:
            result.append(common.entry(root, parts, kind))
        except common.SessionError as error:
            if residuals is not None and os.path.lexists(common.path_of(root, parts)):
                residuals.append(common.residual(common.path_of(root, parts), str(error)))
            continue
    return result


def _lock_path(root, uuid):
    return os.path.join(root, "thread-writer-locks", uuid + ".lock")


def _rollout_path(root, uuid, stored):
    parts = _rollout_parts(root, uuid, stored)
    return common.path_of(root, parts) if parts else None


def _stored_rollout(root, uuid, identity):
    """Reuse a confirmed rollout path after the threads row disappears."""
    for path in (identity or {}):
        if _rollout_parts(root, uuid, path):
            return path
    return None


def _active_map(root, rows):
    paths = {}
    for row in rows:
        uuid = row["id"]
        paths[_lock_path(root, uuid)] = uuid
        rollout = _rollout_path(root, uuid, row.get("rollout_path"))
        if rollout:
            paths[rollout] = uuid
    holders = common.open_holders(list(paths))
    active, reasons = set(), {}
    for item in holders.get("processes") or []:
        uuid = paths.get(item["path"])
        if uuid:
            active.add(uuid)
            reasons.setdefault(uuid, "正在被 %s（PID %s）持有" % (item["command"], item["pid"]))
    if holders.get("error"):
        return None, holders["error"]
    return active, reasons


def _item(root, row, files, active, reason):
    uuid = row["id"]
    updated = _seconds(row, "updated")
    created = _seconds(row, "created")
    return {
        "source": SOURCE, "id": uuid, "kind": "conversation",
        "title": _title(row), "cwd": row.get("cwd") or "",
        "model": row.get("model") or row.get("model_provider") or "",
        "createdAt": created, "updatedAt": updated or created,
        "bytes": sum(item["bytes"] for item in files),
        "isActive": active, "activeReason": reason,
        "archived": bool(row.get("archived")),
        "path": _rollout_path(root, uuid, row.get("rollout_path")) or root,
        "tokensUsed": int(row.get("tokens_used") or 0),
        "fileCount": len(files),
    }


def list_sessions(root):
    root = os.path.abspath(os.path.expanduser(root))
    try:
        rows = _threads(root)
    except common.SessionError as error:
        return [], [str(error)]
    notes, valid = [], []
    for row in rows:
        if not common.is_uuid(row.get("id")):
            notes.append("跳过非 UUID 线程：%r" % (row.get("id"),))
            continue
        valid.append(row)
    active, reasons = _active_map(root, valid)
    if active is None:
        notes.append("占用检查失败，全部会话按活跃处理：%s" % reasons)
        active = {row["id"] for row in valid}
        reasons = {row["id"]: "占用未知" for row in valid}
    items = []
    for row in valid:
        files = _file_specs(root, row["id"], row.get("rollout_path"))
        items.append(_item(root, row, files, row["id"] in active, reasons.get(row["id"], "")))
    items.sort(key=lambda item: item["updatedAt"] or 0, reverse=True)
    return items, notes


def _record_counts(root, uuid):
    output = []
    specs = [
        (MAIN_DB, "threads", "id", "线程元数据"),
        (HISTORY_DB, "thread_turns", "thread_id", "回合投影"),
        (HISTORY_DB, "thread_items", "thread_id", "消息项投影"),
        (HISTORY_DB, "thread_realtime_items", "thread_id", "实时消息项"),
        (HISTORY_DB, "thread_history_projection_state", "thread_id", "投影游标"),
        (LOGS_DB, "logs", "thread_id", "线程日志（thread_id 非空）"),
        (GOALS_DB, "thread_goals", "thread_id", "目标"),
        (GOALS_DB, "thread_goal_continuation_deferrals", "thread_id", "目标延续"),
        (MEMORIES_DB, "stage1_outputs", "thread_id", "记忆投影"),
        (QUEUE_DB, "queued_items", "thread_id", "队列项"),
        (QUEUE_DB, "queued_thread_revisions", "thread_id", "队列修订"),
    ]
    for database, table, column, description in specs:
        path = _db(root, database)
        try:
            count = common.sqlite_rows(
                path, [("SELECT COUNT(*) AS n FROM %s WHERE %s=?" % (table, column), (uuid,))],
                root)[0][0]["n"]
        except common.SessionError:
            continue
        if count:
            output.append({"database": database, "table": table, "count": int(count),
                           "description": description})
    index = os.path.join(root, "session_index.jsonl")
    count = common.count_jsonl(index, "id", uuid)
    if count:
        output.append({"database": "session_index.jsonl", "table": "id", "count": count,
                       "description": "会话索引行"})
    history = os.path.join(root, "history.jsonl")
    count = common.count_jsonl(history, "session_id", uuid)
    if count:
        output.append({"database": "history.jsonl", "table": "session_id", "count": count,
                       "description": "输入历史行"})
    return output


def _preview(root, uuid, stored):
    parts = _rollout_parts(root, uuid, stored)
    if not parts:
        return []
    lines = common.preview_lines(root, parts, limit=8)
    try:
        fd = os.open(common.path_of(root, parts), os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        try:
            size = os.fstat(fd).st_size
            os.lseek(fd, max(0, size - 48 * 1024), os.SEEK_SET)
            tail = os.read(fd, 48 * 1024)
        finally:
            os.close(fd)
        for line in tail.splitlines():
            try:
                text = common.extract_text(json.loads(line.decode("utf-8")))
            except (ValueError, UnicodeDecodeError):
                continue
            if text and text.strip()[:1200] not in lines:
                lines.append(text.strip()[:1200])
            if len(lines) >= 14:
                break
    except OSError:
        pass
    return lines


def inspect_session(root, uuid, allow_missing=False, identity=None):
    root = os.path.abspath(os.path.expanduser(root))
    uuid = common.require_uuid(uuid)
    expected_identity = identity
    identity = identity or {}
    db_error = None
    try:
        rows = [row for row in _threads(root) if row.get("id") == uuid]
    except common.SessionError as error:
        if not allow_missing:
            raise
        rows = []
        db_error = str(error)
    if db_error:
        item = {
            "source": SOURCE, "id": uuid, "kind": "residual",
            "title": "Codex 主库不可验证", "cwd": "", "model": "",
            "createdAt": None, "updatedAt": None, "bytes": 0, "isActive": False,
            "activeReason": "", "archived": False, "path": root, "tokensUsed": 0,
            "fileCount": 0, "workspaceKey": None, "childCount": 0,
        }
        return {
            "source": SOURCE, "id": uuid, "item": item, "files": [], "records": [],
            "preview": [], "preserved": [],
            "native": {"available": False, "note": "主库不可验证，禁止删除"},
            "canDelete": False, "blockedReason": "Codex 主库不可验证：%s" % db_error,
            "totalBytes": 0, "identityChanges": [],
        }
    if not rows and not allow_missing:
        raise common.SessionError("未找到 Codex 会话：%s" % uuid)
    row = rows[0] if rows else {"id": uuid, "rollout_path": _stored_rollout(root, uuid, identity)}
    files = _file_specs(root, uuid, row.get("rollout_path"))
    records = _record_counts(root, uuid)
    active, reasons = _active_map(root, [row])
    can_delete = active is not None and uuid not in active
    reason = "" if can_delete else (reasons.get(uuid) if active else "占用检查失败，拒绝删除")
    binary = common.find_binary(CODEX_BINARIES + (common.which("codex"),))
    item = _item(root, row, files, not can_delete, reason)
    preview = []
    if rows:
        preview = _preview(root, uuid, row.get("rollout_path"))
    elif allow_missing:
        for residual in _audit_records(root, uuid):
            records.append({"database": residual["path"], "table": "residual",
                            "count": 1, "description": residual["reason"]})
        if not files and not records:
            raise common.SessionError("未找到 Codex 会话或可复核残留：%s" % uuid)
        item["kind"] = "residual"
        item["title"] = "残留：%s" % uuid[:8]
        item["path"] = root
    return {
        "source": SOURCE, "id": uuid, "item": item,
        "files": files, "records": records, "preview": preview,
        "preserved": [
            {"path": os.path.join(root, "attachments"), "reason": "跨会话内容寻址共享附件"},
            {"path": os.path.join(root, "sqlite"), "reason": "其他客户端或版本的共享库"},
            {"path": _db(root, "logs_2.sqlite"), "reason": "thread_id IS NULL 的共享日志保留"},
            {"path": os.path.join(root, "thread-writer-locks"), "reason": "锁文件生命周期由原生实现管理"},
            {"path": "projects / thread_sections", "reason": "多线程共享的项目与分组主体保留"},
        ],
        "native": {"available": bool(binary), "binary": binary,
                   "command": "codex delete --force <uuid>" if binary else ""},
        "canDelete": can_delete, "blockedReason": reason,
        "totalBytes": sum(item["bytes"] for item in files),
        "identityChanges": common.identity_changes(files, expected_identity),
    }


def delete_session(root, uuid, identity=None, allow_direct_for_test=False):
    root = os.path.abspath(os.path.expanduser(root))
    uuid = common.require_uuid(uuid)
    identity = identity or {}
    if allow_direct_for_test and os.path.realpath(root) == os.path.realpath(default_root()):
        raise common.SessionError("--allow-direct-for-test 只能用于非默认 Codex 根")
    common.verify_identity(identity)
    try:
        rows = [row for row in _threads(root) if row.get("id") == uuid]
    except common.SessionError as error:
        return common.result_item(
            SOURCE, uuid, "failed",
            error="Codex 主库不可验证，拒绝删除：%s" % error,
            preserved=["未改动任何文件"])
    row = rows[0] if rows else {"id": uuid,
                                "rollout_path": _stored_rollout(root, uuid, identity)}
    residuals = []
    files = _file_specs(root, uuid, row.get("rollout_path"), residuals)
    for item in files:
        if item["path"] in identity and item["identity"] != identity[item["path"]]:
            raise common.SessionError("目标身份在预览后变化，拒绝删除：%s" % item["path"])
        common.lstat_parts(root, _relative(root, item["path"]))
    active, reasons = _active_map(root, [row])
    if active is None:
        return common.result_item(SOURCE, uuid, "blocked", error="占用检查失败，拒绝删除")
    if uuid in active:
        return common.result_item(SOURCE, uuid, "blocked",
                                  error="会话活跃：%s" % reasons.get(uuid, "未知进程"),
                                  preserved=["未改动任何文件"])
    before = {item["path"]: item["bytes"] for item in files}
    if rows:
        binary = common.find_binary(CODEX_BINARIES + (common.which("codex"),))
        if allow_direct_for_test:
            native = {"ok": True, "status": 0, "stdout": "direct test mode", "stderr": ""}
        elif not binary:
            return common.result_item(SOURCE, uuid, "failed",
                                      error="未找到本机 codex 原生 CLI，拒绝静默回退手删数据库")
        else:
            for name in SHARED_DBS:
                path = _db(root, name)
                if os.path.lexists(path):
                    try:
                        common.ensure_regular_db_in_root(root, path)
                    except common.SessionError as error:
                        return common.result_item(SOURCE, uuid, "failed", error=str(error),
                                                  preserved=["未执行原生删除"])
            environment = os.environ.copy()
            environment["CODEX_HOME"] = root
            native = common.run_command([binary, "delete", "--force", uuid],
                                        env=environment, timeout=90)
        if not native["ok"]:
            message = (native.get("stderr") or native.get("stdout")
                       or native.get("error") or "").strip()
            blocked = any(word in message.lower()
                          for word in ("active", "busy", "in use", "locked", "running"))
            return common.result_item(SOURCE, uuid, "blocked" if blocked else "failed",
                                      error="原生删除未完成：%s" % message[:500],
                                      preserved=["未执行任何手删数据库的补清"])
    pruned = []
    surviving = [item for item in files if os.path.lexists(item["path"])]
    removed, freed = _remove_files(root, surviving, residuals)
    _cleanup_records(root, uuid, pruned, residuals)
    for path, size in before.items():
        if path not in removed and not os.path.lexists(path):
            freed += size
            removed.append(path)
    residuals.extend(_audit_records(root, uuid))
    for item in _file_specs(root, uuid, row.get("rollout_path"), residuals):
        if os.path.lexists(item["path"]):
            residuals.append(common.residual(item["path"], "清理后仍存在残留文件"))
    status = "deleted" if not residuals else "partial"
    if allow_direct_for_test:
        detail = "测试模式直接补清"
    elif rows:
        detail = "原生 codex delete 完成"
    else:
        detail = "正文已不存在，仅补清共享记录残留"
    return common.result_item(
        SOURCE, uuid, status, removed=removed, pruned=pruned, residuals=residuals,
        preserved=["attachments/、projects、thread_sections 与 thread_id IS NULL 的日志保留"],
        freed=freed, detail=detail)
