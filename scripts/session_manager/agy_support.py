"""AGY summary SQLite helpers: snapshots, cascade ownership, guarded prune.

Kept apart from :mod:`agy_store` so discovery/deletion code stays within the
20 KB file budget. All reads go through :func:`common.sqlite_rows`, which copies
the database before opening it and rejects symlinked paths.
"""

import json
import os
import sqlite3

from . import common

SUMMARY_DB = "conversation_summaries.db"


def _db_path(root, uuid):
    return os.path.join(root, "conversations", uuid + ".db")


def _summary_path(root):
    return os.path.join(root, SUMMARY_DB)


def summary_rows(root):
    path = _summary_path(root)
    if not os.path.isfile(path):
        return {}
    try:
        rows = common.sqlite_rows(path, [("SELECT * FROM conversation_summaries", ())], root)[0]
    except common.SessionError:
        return {}
    return {row["conversation_id"]: row for row in rows if row.get("conversation_id")}


def parents(root):
    path = _summary_path(root)
    if not os.path.isfile(path):
        return {}
    try:
        rows = common.sqlite_rows(path, [("SELECT * FROM conversation_parents", ())], root)[0]
    except common.SessionError:
        return {}
    output = {}
    for row in rows:
        if row.get("parent_id"):
            output.setdefault(row["parent_id"], []).append(row.get("conversation_id"))
    return output


def cascade_id(root, uuid):
    path = _db_path(root, uuid)
    if not os.path.isfile(path):
        return None
    try:
        rows = common.sqlite_rows(path, [("SELECT cascade_id FROM trajectory_meta", ())], root)[0]
    except common.SessionError:
        return None
    return rows[0].get("cascade_id") if rows and isinstance(rows[0].get("cascade_id"), str) else None


def records(root, uuid):
    path = _summary_path(root)
    output = []
    for table, column, description in (
            ("conversation_summaries", "conversation_id", "会话摘要"),
            ("conversations_fts", "conversation_id", "全文索引分块"),
            ("conversation_parents", "conversation_id", "父子关系"),
            ("conversation_parents", "parent_id", "子会话关系")):
        try:
            rows = common.sqlite_rows(
                path, [("SELECT COUNT(*) AS n FROM %s WHERE %s=?" % (table, column), (uuid,))],
                root)[0]
            count = int(rows[0]["n"])
        except common.SessionError:
            continue
        if count:
            output.append({"database": SUMMARY_DB, "table": table,
                           "count": count, "description": description})
    return output


def prune_summaries(root, uuid, pruned, residuals):
    path = _summary_path(root)
    if not os.path.lexists(path):
        return
    try:
        common.ensure_regular_db_in_root(root, path)
    except common.SessionError as error:
        residuals.append(common.residual(path, str(error)))
        return
    if not summary_residuals(root, uuid):
        return
    holders = common.open_holders([path + suffix for suffix in ("", "-wal", "-shm", "-journal")])
    if holders.get("error"):
        residuals.append(common.residual(path, "摘要库占用检查失败：%s" % holders["error"]))
        return
    if holders.get("processes"):
        residuals.append(common.residual(path, "摘要库正被 %s 持有" % common.holder_note(holders)))
        return
    connection = None
    try:
        connection = common.sqlite_connect_rw(root, path)
        connection.execute("PRAGMA busy_timeout=3000")
        names = {row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        pending = []
        with connection:
            for table, column in (("conversations_fts", "conversation_id"),
                                  ("conversation_summaries", "conversation_id"),
                                  ("conversation_parents", "conversation_id"),
                                  ("conversation_parents", "parent_id")):
                if table not in names:
                    continue
                columns = {row[1] for row in connection.execute("PRAGMA table_info(%s)" % table)}
                if column in columns:
                    cursor = connection.execute(
                        "DELETE FROM %s WHERE %s=?" % (table, column), (uuid,))
                    if cursor.rowcount > 0:
                        pending.append("%s.%s[%s]: %d"
                                       % (SUMMARY_DB, table, column, cursor.rowcount))
        pruned.extend(pending)
    except (common.SessionError, sqlite3.Error) as error:
        residuals.append(common.residual(path, "摘要库清理失败：%s" % error))
    finally:
        if connection is not None:
            try:
                connection.close()
            except sqlite3.Error:
                pass


def protobuf_residual(root, uuid, residuals):
    for name in ("jetbox_summaries_proto.pb", "agyhub_summaries_proto.pb"):
        path = os.path.join(root, name)
        if not os.path.isfile(path) or os.path.islink(path):
            continue
        try:
            with open(path, "rb") as handle:
                if uuid.encode("utf-8") in handle.read(16 * 1024 * 1024):
                    residuals.append(common.residual(path, "protobuf 摘要仍含该 ID，需原生重建"))
        except OSError:
            residuals.append(common.residual(path, "protobuf 摘要无法读取，归属未知"))


def summary_residuals(root, uuid):
    """Rows or unreadable state that still tie the summary DB to this session."""
    path = _summary_path(root)
    if not os.path.lexists(path):
        return []
    try:
        common.ensure_regular_db_in_root(root, path)
        names = {row["name"] for row in common.sqlite_rows(
            path, [("SELECT name FROM sqlite_master WHERE type='table'", ())], root)[0]}
        queries = []
        for table, sql, params in (
                ("conversation_summaries",
                 "SELECT COUNT(*) AS n FROM conversation_summaries WHERE conversation_id=?",
                 (uuid,)),
                ("conversations_fts",
                 "SELECT COUNT(*) AS n FROM conversations_fts WHERE conversation_id=?",
                 (uuid,)),
                ("conversation_parents",
                 "SELECT COUNT(*) AS n FROM conversation_parents "
                 "WHERE conversation_id=? OR parent_id=?", (uuid, uuid))):
            if table in names:
                queries.append((sql, params))
        if not queries:
            return []
        rows = common.sqlite_rows(path, queries, root)
    except common.SessionError as error:
        return [common.residual(path, str(error))]
    if any(row and int(row[0]["n"]) for row in rows):
        return [common.residual(path, "摘要库仍含该会话记录")]
    return []


def history_count(root, uuid, invalid=None):
    """Count history rows for uuid; raises when the file cannot be trusted."""
    path = os.path.join(root, "history.jsonl")
    if not os.path.lexists(path):
        return 0
    if os.path.islink(path) or not os.path.isfile(path):
        raise common.SessionError("history.jsonl 不是普通文件")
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
                if record.get("conversationId") == uuid:
                    count += 1
    except OSError as error:
        raise common.SessionError("读取 history.jsonl 失败：%s" % error.strerror)
    return count
