"""DSH / dsh-tui session discovery and writer-guarded cleanup."""

import errno
import fcntl
import os
import re

from . import common, dsh_cleanup
from .dsh_cleanup import children as _children, meta as _meta
from .dsh_cleanup import projcache_path as _projcache

SOURCE = "dsh"
DEFAULT_HOME = "~/.dsh"
DEFAULT_TUI_HOME = "~/.dsh-tui"
SESSION_FILE_RE = re.compile(r"\Asession(\.v\d+)?\.jsonl(\.zstd)?\Z")


def homes(dsh_home=None, tui_home=None):
    home = os.path.abspath(os.path.expanduser(
        dsh_home or os.environ.get("DSH_HOME") or DEFAULT_HOME))
    tui = os.path.abspath(os.path.expanduser(
        tui_home or os.environ.get("DSH_TUI_HOME") or DEFAULT_TUI_HOME))
    return home, tui


def sessions_root(dsh_home, tui_home):
    explicit = os.environ.get("DSH_TUI_SESSION_ROOT")
    if explicit:
        return os.path.abspath(os.path.expanduser(explicit))
    primary = os.path.join(dsh_home, "sessions")
    return primary if os.path.isdir(primary) else os.path.join(tui_home, "sessions")


def _session_file(path):
    if not os.path.isdir(path) or os.path.islink(path):
        return None
    for name in sorted(os.listdir(path)):
        if SESSION_FILE_RE.match(name) and os.path.isfile(os.path.join(path, name)):
            return name
    return None


def _discover(root):
    if not os.path.isdir(root) or os.path.islink(root):
        return []
    output = []
    for workspace in sorted(os.listdir(root)):
        folder = os.path.join(root, workspace)
        if not os.path.isdir(folder) or os.path.islink(folder):
            continue
        for uuid in sorted(os.listdir(folder)):
            directory = os.path.join(folder, uuid)
            if common.is_uuid(uuid) and _session_file(directory):
                output.append((workspace, uuid, directory))
    return output


def _find(root, uuid):
    for entry in _discover(root):
        if entry[1] == uuid:
            return entry
    return None


def _json(path):
    return common.read_json_file(path)


def _shared_files(dsh_home, tui_home, uuid):
    return [
        os.path.join(dsh_home, "storages", "workspace.json"),
        _projcache(dsh_home, uuid),
        os.path.join(tui_home, "session-index.json"),
        os.path.join(tui_home, "session-mounts.json"),
        os.path.join(tui_home, "inject", "servers.json"),
        os.path.join(tui_home, "inject", uuid + ".sock"),
        os.path.join(tui_home, "agent-view-sessions.json"),
        os.path.join(tui_home, "last-used.json"),
        os.path.join(tui_home, "resume.txt"),
    ] + dsh_cleanup.session_lists(tui_home)


def _mount_owners(tui_home):
    data = _json(os.path.join(tui_home, "session-mounts.json")) or {}
    return [owner for owner in data.get("owners") or [] if isinstance(owner, dict)]


def _inject_servers(tui_home):
    data = _json(os.path.join(tui_home, "inject", "servers.json")) or []
    return [entry for entry in data if isinstance(entry, dict)] if isinstance(data, list) else []


def _flock_busy(lock):
    if not os.path.isfile(lock) or os.path.islink(lock):
        return False, ""
    try:
        fd = os.open(lock, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    except OSError as error:
        return True, "无法打开 session.lock：%s" % error.strerror
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(fd, fcntl.LOCK_UN)
            return False, ""
        except OSError as error:
            if error.errno in (errno.EAGAIN, errno.EACCES, errno.EWOULDBLOCK):
                return True, "session.lock 正被写者持有"
            return True, "session.lock 检查失败：%s" % error.strerror
    finally:
        os.close(fd)


def _writer_signals(tui_home, targets):
    checked = [path for path in targets
               if os.path.lexists(path) and not os.path.islink(path)]
    holders = common.open_holders(checked)
    if holders.get("error"):
        return True, "占用检查失败：%s" % holders["error"]
    if holders.get("processes"):
        return True, "存储根存在活跃 DSH 写者：%s" % common.holder_note(holders)
    for owner in _mount_owners(tui_home):
        if common.pid_alive(owner.get("pid")):
            return True, "检测到 DSH 正在运行（PID %s），请先关闭相关会话" % owner.get("pid")
    for entry in _inject_servers(tui_home):
        if common.pid_alive(entry.get("pid")):
            return True, "检测到 DSH inject 服务正在运行（PID %s）" % entry.get("pid")
    return False, ""


def _activity(dsh_home, tui_home, root, uuid, directory, children):
    for session in [uuid] + list(children):
        match = _find(root, session)
        if not match:
            continue
        busy, note = _flock_busy(os.path.join(match[2], "session.lock"))
        if busy:
            return True, ("" if session == uuid else "子会话 %s：" % session) + note
    busy, note = _flock_busy(os.path.join(directory, "session.lock"))
    if busy:
        return True, note
    targets = [os.path.join(directory, "session.lock")] + _shared_files(dsh_home, tui_home, uuid)
    try:
        for name in os.listdir(directory):
            targets.append(os.path.join(directory, name))
    except OSError as error:
        return True, "会话目录无法读取：%s" % error.strerror
    return _writer_signals(tui_home, targets)


def _residual_activity(dsh_home, tui_home, uuid, children):
    root = sessions_root(dsh_home, tui_home)
    for session in [uuid] + list(children):
        match = _find(root, session)
        if not match:
            continue
        busy, note = _flock_busy(os.path.join(match[2], "session.lock"))
        if busy:
            return True, ("" if session == uuid else "子会话 %s：" % session) + note
    return _writer_signals(tui_home, _shared_files(dsh_home, tui_home, uuid))


def _files(dsh_home, directory, uuid):
    output = []
    if directory:
        workspace = os.path.basename(os.path.dirname(directory))
        try:
            output.append(common.entry(os.path.dirname(os.path.dirname(directory)),
                                       [workspace, uuid], "session-directory"))
        except common.SessionError:
            pass
    projcache = _projcache(dsh_home, uuid)
    if os.path.lexists(projcache):
        try:
            output.append(common.entry(
                dsh_home, ["storages", "session_projcache", "sessions", uuid + ".json"],
                "projcache"))
        except common.SessionError:
            pass
    return output


def _item(uuid, workspace, directory, meta, files, active, reason, children):
    try:
        modified = os.stat(directory).st_mtime
    except OSError:
        modified = 0
    return {
        "source": SOURCE, "id": uuid, "kind": "conversation",
        "title": (meta.get("title") or "(无标题会话)").strip()[:240],
        "cwd": meta.get("cwd") or "", "model": meta.get("model") or "",
        "createdAt": meta.get("createdAt") or modified,
        "updatedAt": meta.get("updatedAt") or modified,
        "bytes": sum(entry["bytes"] for entry in files), "isActive": active,
        "activeReason": reason, "archived": False, "path": directory,
        "tokensUsed": int(meta.get("tokens") or 0), "fileCount": len(files),
        "workspaceKey": workspace, "childCount": len(children),
    }


def list_sessions(dsh_home=None, tui_home=None):
    home, tui = homes(dsh_home, tui_home)
    root = sessions_root(home, tui)
    if not os.path.isdir(root) or os.path.islink(root):
        return [], ["未找到 DSH 会话根：%s" % root]
    items = []
    for workspace, uuid, directory in _discover(root):
        meta, children = _meta(home, tui, uuid), _children(tui, uuid)
        active, reason = _activity(home, tui, root, uuid, directory, children)
        items.append(_item(uuid, workspace, directory, meta,
                           _files(home, directory, uuid), active, reason, children))
    items.sort(key=lambda item: item["updatedAt"] or 0, reverse=True)
    return items, []


def inspect_session(dsh_home, tui_home, uuid, allow_missing=False, identity=None):
    expected_identity = identity
    home, tui = homes(dsh_home, tui_home)
    root = sessions_root(home, tui)
    uuid = common.require_uuid(uuid)
    match = _find(root, uuid) or (dsh_cleanup.find_directory(root, uuid) if allow_missing else None)
    workspace = match[0] if match else None
    directory = match[2] if match else None
    remains = dsh_cleanup.leftovers(home, tui, uuid, directory, root)
    if not match and not remains:
        raise common.SessionError("未找到 DSH 会话或可复核残留：%s" % uuid)
    meta, children = _meta(home, tui, uuid), _children(tui, uuid)
    files = _files(home, directory, uuid)
    if directory:
        active, reason = _activity(home, tui, root, uuid, directory, children)
    else:
        active, reason = _residual_activity(home, tui, uuid, children)
    kind = "conversation" if _find(root, uuid) else "residual"
    records = []
    for path, description in (
            (_projcache(home, uuid), "会话投影缓存"),
            (os.path.join(tui, "session-index.json"), "TUI 会话索引")):
        if os.path.isfile(path):
            records.append({"database": path, "table": "entries[uuid]", "count": 1,
                            "description": description})
    if kind != "conversation":
        for path in remains:
            if path != directory:
                records.append({"database": path, "table": "residual", "count": 1,
                                "description": "残留引用或无法核验"})
    if directory:
        item = _item(uuid, workspace, directory, meta, files, active, reason, children)
        item["kind"] = kind
    else:
        item = {
            "source": SOURCE, "id": uuid, "kind": "residual",
            "title": "残留：%s" % uuid[:8], "cwd": meta.get("cwd") or "",
            "model": "", "createdAt": None, "updatedAt": None,
            "bytes": sum(entry["bytes"] for entry in files),
            "isActive": active, "activeReason": reason,
            "archived": False, "path": files[0]["path"] if files else root,
            "tokensUsed": 0, "fileCount": len(files),
            "workspaceKey": None, "childCount": len(children),
        }
    return {
        "source": SOURCE, "id": uuid, "item": item,
        "files": files, "records": records, "preview": [],
        "preserved": [
            {"path": os.path.join(home, "attachments", "v1", "objects"), "reason": "共享附件库"},
            {"path": os.path.join(home, "profiles"), "reason": "运行时与配置"},
            {"path": os.path.join(home, "storages", "session_projcache.json"), "reason": "公共投影容器"},
        ],
        "native": {"available": False, "note": "DSH 无版本匹配的原生删除接口，停写后受控清理"},
        "canDelete": not active, "blockedReason": reason if active else "",
        "totalBytes": sum(entry["bytes"] for entry in files), "children": children,
        "identityChanges": common.identity_changes(files, expected_identity),
    }


def delete_session(dsh_home, tui_home, uuid, identity=None):
    home, tui = homes(dsh_home, tui_home)
    root = sessions_root(home, tui)
    uuid = common.require_uuid(uuid)
    identity = identity or {}
    common.verify_identity(identity)
    match = _find(root, uuid) or dsh_cleanup.find_directory(root, uuid)
    directory = match[2] if match else None
    workspace = match[0] if match else None
    files = _files(home, directory, uuid)
    projcache_entry = next((entry for entry in files if entry["kind"] == "projcache"), None)
    for item in files:
        expected = identity.get(item["path"])
        if expected and item["identity"] and expected != item["identity"]:
            raise common.SessionError("目标身份在预览后变化，拒绝删除：%s" % item["path"])
    children = _children(tui, uuid)
    remains = dsh_cleanup.leftovers(home, tui, uuid, directory, root)
    if directory:
        active, reason = _activity(home, tui, root, uuid, directory, children)
    else:
        active, reason = _residual_activity(home, tui, uuid, children)
    if active:
        return common.result_item(SOURCE, uuid, "blocked", error=reason,
                                  preserved=["未改动任何文件"])
    if not directory and not remains:
        return common.result_item(SOURCE, uuid, "deleted",
                                  preserved=["会话目录已不存在，无需清理"])
    meta = _meta(home, tui, uuid)
    before = {entry["path"]: entry["bytes"] for entry in files}
    residuals, removed, freed = [], [], 0
    if directory:
        try:
            size, paths = common.remove_tree(root, [workspace, uuid],
                                             identity.get(directory))
            freed += size
            removed.extend(paths)
        except common.PartialTreeError as error:
            removed.extend(error.removed)
            freed += error.freed
            residuals.append(common.residual(directory, str(error)))
            for path in dsh_cleanup.leftovers(home, tui, uuid, directory, root):
                residuals.append(common.residual(path, "删除中断后仍存在"))
            return common.result_item(
                SOURCE, uuid, "partial", removed=removed, freed=freed,
                residuals=residuals, error=str(error),
                preserved=["删除中断，未改写索引，可重试继续清理"])
        except common.SessionError as error:
            residuals.append(common.residual(directory, str(error)))
            for path in dsh_cleanup.leftovers(home, tui, uuid, directory, root):
                residuals.append(common.residual(path, "删除中断后仍存在"))
            return common.result_item(
                SOURCE, uuid, "partial", removed=removed, residuals=residuals,
                error=str(error), preserved=["删除中断，未改写索引，可重试继续清理"])
    projcache = _projcache(home, uuid)
    if os.path.lexists(projcache):
        expected_cache = identity.get(projcache) or (
            projcache_entry["identity"] if projcache_entry else None)
        try:
            freed += common.remove_file(
                home, ["storages", "session_projcache", "sessions", uuid + ".json"],
                expected_cache)
            removed.append(projcache)
        except common.SessionError as error:
            residuals.append(common.residual(projcache, str(error)))
    pruned = []
    steps = [
        ("storages/workspace.json[uuid]",
         lambda: dsh_cleanup.remove_workspace(home, uuid, workspace, meta.get("cwd"))),
        ("session-index/session-lists",
         lambda: dsh_cleanup.remove_index(home, tui, uuid, root, residuals)),
        ("inject[servers/socket]", lambda: dsh_cleanup.remove_inject(tui, uuid)),
        ("agent-view-sessions.json",
         lambda: dsh_cleanup.pop_record(os.path.join(tui, "agent-view-sessions.json"), uuid)),
        ("last-used.json", lambda: dsh_cleanup.pop_record(os.path.join(tui, "last-used.json"), uuid)),
    ]
    for label, step in steps:
        try:
            result = step()
            if result:
                pruned.append("%s: %s" % (label, result if isinstance(result, int) else 1))
        except common.SessionError as error:
            residuals.append(common.residual(label, str(error)))
    try:
        if dsh_cleanup.clear_resume(tui, uuid):
            pruned.append("resume.txt")
    except common.SessionError as error:
        residuals.append(common.residual(os.path.join(tui, "resume.txt"), str(error)))
    for path, size in before.items():
        if not os.path.lexists(path) and path not in removed:
            freed += size
            removed.append(path)
    for path in dsh_cleanup.leftovers(home, tui, uuid, directory, root):
        residuals.append(common.residual(path, "清理后仍存在残留"))
    return common.result_item(
        SOURCE, uuid, "deleted" if not residuals else "partial",
        removed=removed, pruned=pruned, residuals=residuals, freed=freed,
        preserved=["~/.dsh/attachments/v1/objects 内容寻址共享附件保留",
                   "profiles/、runtime/ 与历史备份不在清理范围"])
