"""DSH TUI record cleanup and residual detection helpers.

The deletion flow in :mod:`dsh_store` needs to rewrite several small JSON
registries. Keeping that bookkeeping here (instead of in the store) keeps both
files well under the project's 20 KB code-file limit.
"""

import json
import os
import stat

from . import common

LISTS = ("agent-view-sessions.json", "last-used.json")


def list_rows(data):
    """Only object rows from a session-list document."""
    rows = data.get("rows") if isinstance(data, dict) else None
    return [row for row in rows or [] if isinstance(row, dict)]


def list_files(tui_home):
    folder = os.path.join(tui_home, "session-lists")
    if not os.path.isdir(folder) or os.path.islink(folder):
        return []
    return [os.path.join(folder, name) for name in sorted(os.listdir(folder))
            if name.endswith(".json") and os.path.isfile(os.path.join(folder, name))]


def row_parent(row):
    for value in (row.get("kind"), row):
        if isinstance(value, dict):
            for key in ("parentId", "parentSessionId", "parent"):
                if isinstance(value.get(key), str) and common.is_uuid(value[key]):
                    return value[key]
    return None


def children(tui_home, uuid):
    found = set()
    index = _read(os.path.join(tui_home, "session-index.json")) or {}
    if not isinstance(index, dict):
        index = {}
    for child, entry in (index.get("entries") or {}).items():
        derived = entry.get("derived") if isinstance(entry, dict) else None
        if not common.is_uuid(child) or child == uuid:
            continue
        if (isinstance(derived, dict) and row_parent(derived) == uuid) or (
                isinstance(entry, dict) and row_parent(entry) == uuid):
            found.add(child)
    for filename in list_files(tui_home):
        for row in list_rows(_read(filename)):
            if common.is_uuid(row.get("id")) and row_parent(row) == uuid:
                found.add(row["id"])
    found.discard(uuid)
    return sorted(found)


def meta(dsh_home, tui_home, uuid):
    meta = {"title": "", "cwd": "", "model": "", "tokens": 0,
            "createdAt": None, "updatedAt": None}
    projcache = _read(projcache_path(dsh_home, uuid))
    if isinstance(projcache, dict):
        record = projcache.get("record") or {}
        identity = record.get("identity") or {}
        rows = record.get("rows") or {}
        title = (rows.get("title") or {}).get("val")
        cwd = (rows.get("workingDirectory") or {}).get("val")
        model = ((rows.get("modelSelection") or {}).get("val") or {}).get("lastUsed") or {}
        usage = ((rows.get("tokenUsage") or {}).get("val") or {}).get("totals") or {}
        prompt = ((rows.get("sessionListMetadata") or {}).get("val") or {}).get("lastPromptAt")
        meta["title"] = title if isinstance(title, str) else ""
        meta["cwd"] = cwd if isinstance(cwd, str) else ""
        meta["model"] = model.get("model") or model.get("provider") or ""
        meta["tokens"] = sum(int(usage.get(key) or 0) for key in
                             ("uncachedInputTokens", "outputTokens", "cacheReadTokens",
                              "cacheWriteTokens"))
        if identity.get("createdAt"):
            meta["createdAt"] = float(identity["createdAt"]) / 1000.0
        if prompt:
            meta["updatedAt"] = float(prompt) / 1000.0
    index = _read(os.path.join(tui_home, "session-index.json"))
    if isinstance(index, dict):
        derived = ((index.get("entries") or {}).get(uuid) or {}).get("derived") or {}
        meta["title"] = meta["title"] or derived.get("title") or ""
        meta["model"] = meta["model"] or derived.get("model") or ""
        if derived.get("modifiedAt"):
            meta["updatedAt"] = max(meta["updatedAt"] or 0,
                                    float(derived["modifiedAt"]) / 1000.0)
    if not meta["title"]:
        for filename in list_files(tui_home):
            for row in list_rows(_read(filename)):
                if row.get("id") == uuid:
                    title = row.get("title")
                    meta["title"] = title.get("text", "") if isinstance(title, dict) else str(title or "")
                    meta["cwd"] = meta["cwd"] or row.get("cwd") or ""
                    if row.get("updatedAt"):
                        meta["updatedAt"] = meta["updatedAt"] or float(row["updatedAt"]) / 1000.0
    return meta


def find_directory(root, uuid):
    """Find a session directory even when its session*.jsonl body is gone."""
    if not os.path.isdir(root) or os.path.islink(root):
        return None
    for workspace in sorted(os.listdir(root)):
        folder = os.path.join(root, workspace)
        if not os.path.isdir(folder) or os.path.islink(folder):
            continue
        directory = os.path.join(folder, uuid)
        if os.path.isdir(directory) and not os.path.islink(directory):
            return workspace, uuid, directory
    return None


def projcache_path(dsh_home, uuid):
    return os.path.join(dsh_home, "storages", "session_projcache", "sessions", uuid + ".json")


def session_lists(tui_home):
    folder = os.path.join(tui_home, "session-lists")
    if not os.path.isdir(folder) or os.path.islink(folder):
        return []
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return []
    return [os.path.join(folder, name) for name in names
            if name.endswith(".json") and os.path.isfile(os.path.join(folder, name))]


def list_problems(tui_home):
    """session-lists paths that cannot be verified as regular JSON files."""
    folder = os.path.join(tui_home, "session-lists")
    if not os.path.lexists(folder):
        return []
    if os.path.islink(folder) or not os.path.isdir(folder):
        return [folder]
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return [folder]
    problems = []
    for name in names:
        if not name.endswith(".json"):
            continue
        path = os.path.join(folder, name)
        if os.path.islink(path) or not os.path.isfile(path):
            problems.append(path)
    return problems


def _read(path):
    return common.read_json_file(path)


def _belongs(data, root):
    """Shared root-affiliation rule for detection and writeback."""
    if root is None or not isinstance(data, dict):
        return True
    source = data.get("source")
    try:
        source = json.loads(source) if isinstance(source, str) else source
    except ValueError:
        return True
    if isinstance(source, list):
        return any(isinstance(part, str) and os.path.realpath(part) == os.path.realpath(root)
                   for part in source)
    return True


def _read_checked(path, found):
    data = _read(path)
    if data is None and os.path.lexists(path):
        found.append(path)
    return data


def _contains(data, uuid):
    if isinstance(data, dict):
        for key, value in data.items():
            if key == uuid or _contains(value, uuid):
                return True
        return False
    if isinstance(data, list):
        return any(_contains(item, uuid) for item in data)
    return data == uuid


def _encode_workspace(path):
    return "--" + path.strip("/").replace("/", "-") + "--"


def remove_workspace(dsh_home, uuid, workspace_key, cwd):
    path = os.path.join(dsh_home, "storages", "workspace.json")
    if not os.path.isfile(path) or (workspace_key and cwd
                                   and _encode_workspace(cwd) != workspace_key):
        return 0

    def mutate(data):
        if not isinstance(data, dict):
            return False
        removed = False
        global_data = data.setdefault("global", {})
        for key in ("archivedSessionIds", "pinnedSessionIds"):
            values = global_data.get(key)
            if isinstance(values, list) and uuid in values:
                values.remove(uuid)
                removed = True
        for table in ((data.get("tables") or {}).get("workspaces") or {}).values():
            if not isinstance(table, dict):
                continue
            for key in ("sessionIds", "archivedSessionIds", "pinnedSessionIds"):
                values = table.get(key)
                if isinstance(values, list) and uuid in values:
                    values.remove(uuid)
                    removed = True
        return removed

    return 1 if common.update_json_file(path, mutate) is not False else 0


def remove_index(dsh_home, tui_home, uuid, root, residuals=None):
    pruned = 0
    for problem in list_problems(tui_home):
        if residuals is not None:
            residuals.append(common.residual(problem, "会话列表路径不可核验"))
    index_path = os.path.join(tui_home, "session-index.json")
    if os.path.isfile(index_path):
        def drop_entry(data):
            if not isinstance(data, dict):
                return False
            entries = data.get("entries")
            if isinstance(entries, dict) and uuid in entries:
                entries.pop(uuid)
                return True
            return False
        try:
            pruned += 1 if common.update_json_file(index_path, drop_entry) is not False else 0
        except common.SessionError as error:
            if residuals is not None:
                residuals.append(common.residual(index_path, str(error)))
    for filename in session_lists(tui_home):
        data = _read(filename)
        if data is None:
            if residuals is not None:
                residuals.append(common.residual(filename, "会话列表 JSON 缺失或损坏"))
            continue
        if not _belongs(data, root):
            continue

        def drop_row(data):
            if not isinstance(data, dict):
                return False
            rows = data.get("rows")
            if not isinstance(rows, list):
                return False
            kept = [row for row in rows
                    if not isinstance(row, dict) or row.get("id") != uuid]
            if len(kept) == len(rows):
                return False
            data["rows"] = kept
            return True
        try:
            pruned += 1 if common.update_json_file(filename, drop_row) is not False else 0
        except common.SessionError as error:
            if residuals is not None:
                residuals.append(common.residual(filename, str(error)))
    return pruned


def pop_record(path, uuid):
    if not os.path.isfile(path):
        return 0

    def mutate(data):
        if isinstance(data, dict) and uuid in data:
            data.pop(uuid)
            return True
        return False
    return 1 if common.update_json_file(path, mutate) is not False else 0


def remove_inject(tui_home, uuid):
    pruned = 0
    servers = os.path.join(tui_home, "inject", "servers.json")
    if os.path.isfile(servers):
        def mutate(data):
            if not isinstance(data, list):
                return False
            kept = [entry for entry in data if entry.get("sessionId") != uuid]
            if len(kept) == len(data):
                return False
            data[:] = kept
            return True
        pruned += 1 if common.update_json_file(servers, mutate) is not False else 0
    socket = os.path.join(tui_home, "inject", uuid + ".sock")
    if os.path.lexists(socket) and stat.S_ISSOCK(os.lstat(socket).st_mode):
        holders = common.open_holders([socket])
        if not holders.get("error") and not holders.get("processes"):
            os.unlink(socket)
            pruned += 1
    return pruned


def clear_resume(tui_home, uuid):
    path = os.path.join(tui_home, "resume.txt")
    if not os.path.lexists(path):
        return False
    if os.path.islink(path) or not os.path.isfile(path):
        raise common.SessionError("resume.txt 不是普通文件：%s" % path)
    raw = common.read_bytes(tui_home, ["resume.txt"], 4096).strip().decode("utf-8", "replace")
    if raw != uuid:
        return False
    common.atomic_write_at(tui_home, ["resume.txt"], b"")
    return True


def leftovers(dsh_home, tui_home, uuid, directory=None, root=None):
    """Every registry/directory still referencing this id, including unreadable ones."""
    found = []
    if directory and os.path.lexists(directory):
        found.append(directory)
    if not directory and root:
        try:
            workspaces = sorted(os.listdir(root))
        except OSError:
            workspaces = []
        for workspace in workspaces:
            path = os.path.join(root, workspace, uuid)
            if os.path.lexists(path):
                found.append(path)
    projcache = projcache_path(dsh_home, uuid)
    if os.path.lexists(projcache):
        found.append(projcache)
    found.extend(list_problems(tui_home))
    for path in (os.path.join(dsh_home, "storages", "workspace.json"),
                 os.path.join(tui_home, "session-index.json")):
        data = _read_checked(path, found)
        if data is not None and _contains(data, uuid):
            found.append(path)
    for path in session_lists(tui_home):
        data = _read_checked(path, found)
        if data is None:
            continue
        if not _belongs(data, root):
            continue
        rows = data.get("rows") if isinstance(data, dict) else None
        if any(isinstance(row, dict) and row.get("id") == uuid for row in rows or []):
            found.append(path)
    for name in LISTS:
        path = os.path.join(tui_home, name)
        data = _read_checked(path, found)
        if data is not None and _contains(data, uuid):
            found.append(path)
    servers = os.path.join(tui_home, "inject", "servers.json")
    data = _read_checked(servers, found)
    if isinstance(data, list) and any(
            isinstance(entry, dict) and entry.get("sessionId") == uuid for entry in data):
        found.append(servers)
    socket = os.path.join(tui_home, "inject", uuid + ".sock")
    if os.path.lexists(socket):
        found.append(socket)
    resume = os.path.join(tui_home, "resume.txt")
    if os.path.lexists(resume):
        if os.path.islink(resume) or not os.path.isfile(resume):
            found.append(resume)
        else:
            try:
                if common.read_bytes(tui_home, ["resume.txt"], 4096).strip().decode(
                        "utf-8", "replace") == uuid:
                    found.append(resume)
            except common.SessionError:
                found.append(resume)
    return found
