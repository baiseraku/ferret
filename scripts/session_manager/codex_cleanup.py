"""Codex shared-store cleanup and residual audit.

Copied out of :mod:`codex_store` so both files stay below the project's 20 KB
per-file limit. Every live database is revalidated immediately before opening.
"""

import json
import os
import sqlite3
import stat
import urllib.parse

from . import common

MAIN_DB = "state_5.sqlite"
HISTORY_DB = "thread_history_1.sqlite"
LOGS_DB = "logs_2.sqlite"
GOALS_DB = "goals_1.sqlite"
MEMORIES_DB = "memories_1.sqlite"
QUEUE_DB = "queue_1.sqlite"
SHARED_DBS = (MAIN_DB, HISTORY_DB, LOGS_DB, GOALS_DB, MEMORIES_DB, QUEUE_DB)
PRUNE_TARGETS = (
    (MAIN_DB, "threads", "id"),
    (MAIN_DB, "thread_read_receipts", "thread_id"),
    (MAIN_DB, "thread_spawn_edges", "parent_thread_id"),
    (MAIN_DB, "thread_spawn_edges", "child_thread_id"),
    (MAIN_DB, "session_model_ids", "session_id"),
    (HISTORY_DB, "thread_turns", "thread_id"),
    (HISTORY_DB, "thread_items", "thread_id"),
    (HISTORY_DB, "thread_realtime_items", "thread_id"),
    (HISTORY_DB, "thread_history_projection_state", "thread_id"),
    (LOGS_DB, "logs", "thread_id"),
    (GOALS_DB, "thread_goal_continuation_deferrals", "thread_id"),
    (GOALS_DB, "thread_goals", "thread_id"),
    (MEMORIES_DB, "stage1_outputs", "thread_id"),
    (QUEUE_DB, "queued_items", "thread_id"),
    (QUEUE_DB, "queued_thread_revisions", "thread_id"),
)


def _relative(root, candidate):
    absolute = os.path.abspath(candidate)
    for base in (os.path.abspath(root), os.path.realpath(root)):
        if absolute.startswith(base + os.sep):
            return absolute[len(base) + 1:].split(os.sep)
    raise common.SessionError("路径不在存储根内：%s" % candidate)


def _table_columns(connection, table):
    try:
        return {row[1] for row in connection.execute("PRAGMA table_info(%s)" % table)}
    except sqlite3.Error:
        return set()


def prune_database(root, path, uuid):
    """Delete only rows keyed by this exact thread id."""
    if not os.path.lexists(path):
        return [], []
    name = os.path.basename(path)
    pruned, residuals = [], []
    connection = None
    try:
        connection = common.sqlite_connect_rw(root, path)
        connection.execute("PRAGMA busy_timeout=3000")
        connection.execute("PRAGMA foreign_keys=ON")
        pending = []
        with connection:
            for database, table, column in PRUNE_TARGETS:
                if database != name:
                    continue
                if column not in _table_columns(connection, table):
                    continue
                cursor = connection.execute(
                    "DELETE FROM %s WHERE %s=?" % (table, column), (uuid,))
                if cursor.rowcount > 0:
                    pending.append("%s.%s[%s]: %d" % (database, table, column, cursor.rowcount))
        pruned.extend(pending)
        check = connection.execute("PRAGMA quick_check").fetchone()
        if not check or check[0] != "ok":
            residuals.append(common.residual(
                path, "quick_check 未通过：%s" % (check[0] if check else "?")))
    except (common.SessionError, sqlite3.Error) as error:
        residuals.append(common.residual(path, "SQLite 清理失败：%s" % error))
    finally:
        if connection is not None:
            try:
                connection.close()
            except sqlite3.Error:
                pass
    return pruned, residuals


def remove_files(root, files, residuals):
    removed, freed = [], 0
    for item in files:
        parts = _relative(root, item["path"])
        try:
            info = common.lstat_parts(root, parts)
            if stat.S_ISDIR(info.st_mode):
                size, paths = common.remove_tree(root, parts, item.get("identity"))
                freed += size
                removed.extend(paths)
            else:
                freed += common.remove_file(root, parts, item.get("identity"))
                removed.append(item["path"])
        except common.SessionError as error:
            residuals.append(common.residual(item["path"], str(error)))
    return removed, freed


def _audit_database(root, path, name, uuid):
    residuals = []
    try:
        tables = {row["name"] for row in common.sqlite_rows(
            path, [("SELECT name FROM sqlite_master WHERE type='table'", ())], root)[0]}
    except common.SessionError as error:
        return [common.residual(path, str(error))]
    for database, table, column in PRUNE_TARGETS:
        if database != name or table not in tables:
            continue
        try:
            columns = {row["name"] for row in common.sqlite_rows(
                path, [("PRAGMA table_info(%s)" % table, ())], root)[0]}
        except common.SessionError as error:
            residuals.append(common.residual(path, str(error)))
            continue
        if column not in columns:
            continue
        try:
            count = int(common.sqlite_rows(
                path, [("SELECT COUNT(*) AS n FROM %s WHERE %s=?" % (table, column),
                        (uuid,))], root)[0][0]["n"])
        except common.SessionError as error:
            residuals.append(common.residual(path, str(error)))
            continue
        if count:
            residuals.append(common.residual(
                path, "仍残留 %s[%s] 记录 %d 条" % (table, column, count)))
    return residuals


def cleanup_records(root, uuid, pruned, residuals):
    for name in SHARED_DBS:
        path = os.path.join(root, name)
        if not os.path.lexists(path):
            continue
        remaining = _audit_database(root, path, name, uuid)
        if not remaining:
            continue
        targets = [path + suffix for suffix in ("", "-wal", "-shm", "-journal")
                   if os.path.lexists(path + suffix)]
        holders = common.open_holders(targets)
        if holders.get("error"):
            residuals.append(common.residual(
                path, "占用检查失败，未写回：%s" % holders["error"]))
            continue
        if holders.get("processes"):
            residuals.append(common.residual(
                path, "正被 %s 持有，未写回（关闭后可点「重试残留」补清）" % common.holder_note(holders)))
            continue
        done, issues = prune_database(root, path, uuid)
        pruned.extend(done)
        residuals.extend(issues)
    for name, key in (("session_index.jsonl", "id"), ("history.jsonl", "session_id")):
        path = os.path.join(root, name)
        try:
            before = jsonl_count(path, key, uuid)
        except common.SessionError as error:
            residuals.append(common.residual(path, str(error)))
            continue
        if not before:
            continue
        holders = common.open_holders([path])
        if holders.get("error"):
            residuals.append(common.residual(
                path, "占用检查失败，未写回：%s" % holders["error"]))
            continue
        if holders.get("processes"):
            residuals.append(common.residual(
                path, "正被 %s 持有，未写回" % common.holder_note(holders)))
            continue
        try:
            count = common.filter_jsonl(
                path, lambda record, k=key: record.get(k) == uuid)
            if count:
                pruned.append("%s[%s]: %d" % (name, key, count))
        except common.SessionError as error:
            residuals.append(common.residual(path, str(error)))
            continue
        try:
            after = jsonl_count(path, key, uuid)
        except common.SessionError as error:
            residuals.append(common.residual(path, str(error)))
            continue
        if after:
            residuals.append(common.residual(path, "JSONL 仍含该会话记录"))


def audit_records(root, uuid):
    """Residual rows/files via snapshot copies only; never opens the live DBs."""
    residuals = []
    for name in SHARED_DBS:
        path = os.path.join(root, name)
        if not os.path.lexists(path):
            continue
        residuals.extend(_audit_database(root, path, name, uuid))
    for name, key in (("session_index.jsonl", "id"), ("history.jsonl", "session_id")):
        path = os.path.join(root, name)
        try:
            count = jsonl_count(path, key, uuid)
        except common.SessionError as error:
            residuals.append(common.residual(path, str(error)))
            continue
        if count:
            residuals.append(common.residual(path, "JSONL 仍含该会话记录"))
    return residuals


def jsonl_count(path, key, value, invalid=None):
    """Return None when absent, else a verified count of matching object lines."""
    if not os.path.lexists(path):
        return None
    if os.path.islink(path) or not os.path.isfile(path):
        raise common.SessionError("JSONL 不是普通文件：%s" % path)
    count = 0
    try:
        with open(path, "rb") as handle:
            for line in handle:
                try:
                    record = json.loads(line.decode("utf-8"))
                except (ValueError, UnicodeDecodeError):
                    continue
                if not isinstance(record, dict):
                    if invalid is not None:
                        invalid.append(line)
                    continue
                if record.get(key) == value:
                    count += 1
    except OSError as error:
        raise common.SessionError("读取 JSONL 失败 %s：%s" % (path, error.strerror))
    return count
