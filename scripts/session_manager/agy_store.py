import json
import os
import urllib.parse
from datetime import datetime

from . import agy_cleanup, agy_support, common
from .agy_cleanup import db_path as _db_path
from .agy_support import (cascade_id as _cascade_id, parents as _parents,
                          prune_summaries as _prune_summaries,
                          records as _records, summary_rows as _summary_rows)

CLI = "agy-cli"
DESKTOP = "agy-desktop"
DEFAULT_ROOTS = {CLI: "~/.gemini/antigravity-cli", DESKTOP: "~/.gemini/antigravity"}
SIDECARS = ("", "-wal", "-shm", "-journal")
AGY_BINARIES = ("/Users/seraku/.local/bin/agy", "/opt/homebrew/bin/agy", "/usr/local/bin/agy")


def default_root(source):
    return os.path.expanduser(DEFAULT_ROOTS[source])


def source_for_root(root):
    absolute = os.path.realpath(root)
    for source in (CLI, DESKTOP):
        if absolute == os.path.realpath(default_root(source)):
            return source
    return DESKTOP if os.path.basename(os.path.abspath(root)) == "antigravity" else CLI


def is_default_root(source, root):
    return os.path.realpath(root) == os.path.realpath(default_root(source))


def _conversation_ids(root):
    folder = os.path.join(root, "conversations")
    if not os.path.isdir(folder) or os.path.islink(folder):
        return []
    output = []
    for name in sorted(os.listdir(folder)):
        if not name.endswith(".db") or not common.is_uuid(name[:-3]):
            continue
        if agy_cleanup.conversation_state(root, name[:-3]) == "present":
            output.append(name[:-3])
    return output


def _brain_ids(root):
    folder = os.path.join(root, "brain")
    if not os.path.isdir(folder) or os.path.islink(folder):
        return []
    return [name for name in sorted(os.listdir(folder))
            if common.is_uuid(name) and os.path.isdir(os.path.join(folder, name))
            and not os.path.islink(os.path.join(folder, name))]


def _epoch(value):
    if not value:
        return None
    if isinstance(value, (int, float)):
        return float(value) / 1000.0 if value > 10 ** 12 else float(value)
    try:
        return datetime.fromisoformat(str(value).strip().replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _cwd(summary):
    try:
        uris = json.loads(summary.get("workspace_uris") or "[]")
    except ValueError:
        return ""
    for uri in uris if isinstance(uris, list) else []:
        if isinstance(uri, str) and uri.startswith("file://"):
            return urllib.parse.unquote(uri[7:])
    return ""


def _active_paths(root, uuid):
    paths = [os.path.join(root, "presence", uuid + ".lock"),
             os.path.join(root, "annotations", uuid + ".pbtxt"),
             os.path.join(root, "brain", uuid)]
    for folder in ("conversations", "conversations_precompact"):
        paths += [os.path.join(root, folder, uuid + ".db" + suffix) for suffix in SIDECARS]
    return [path for path in paths if os.path.lexists(path)]


def _active(root, uuid, children):
    for session in [uuid] + list(children):
        holders = common.open_holders(_active_paths(root, session))
        if holders.get("error"):
            return True, "占用检查失败：%s" % holders["error"]
        if holders.get("processes"):
            label = "" if session == uuid else "子会话 %s " % session
            return True, "%s正在被 %s 持有" % (label, common.holder_note(holders))
    return False, ""


def _item(root, source, uuid, summary, files, active, reason, kind="conversation", extra=None):
    database = _db_path(root, uuid)
    try:
        modified = os.stat(database).st_mtime
    except OSError:
        modified = os.stat(os.path.join(root, "brain", uuid)).st_mtime
    updated = _epoch(summary.get("last_modified_time")) or modified
    title = summary.get("title") or summary.get("preview")
    if not title:
        title = "孤立产物目录" if kind == "orphan_brain" else "(无标题会话)"
    item = {
        "source": source, "id": uuid, "kind": kind, "title": title.strip()[:240],
        "cwd": _cwd(summary), "model": "", "createdAt": modified, "updatedAt": updated,
        "bytes": sum(entry["bytes"] for entry in files), "isActive": active,
        "activeReason": reason, "archived": False,
        "path": database if os.path.lexists(database) else os.path.join(root, "brain", uuid),
        "tokensUsed": 0, "fileCount": len(files),
    }
    item.update(extra or {})
    return item


def list_sessions(root, source=None):
    root = os.path.abspath(os.path.expanduser(root))
    source = source or source_for_root(root)
    notes, items = [], []
    conversations = _conversation_ids(root)
    summaries = _summary_rows(root)
    children_by_id = _parents(root)
    for uuid in conversations:
        cascade = _cascade_id(root, uuid)
        if cascade != uuid:
            notes.append("跳过归属不匹配的会话 %s：cascade_id=%s"
                         % (uuid, cascade or "未读取"))
            continue
        children = children_by_id.get(uuid, [])
        active, reason = _active(root, uuid, children)
        items.append(_item(root, source, uuid, summaries.get(uuid) or {},
                           agy_cleanup.files(root, uuid), active, reason))
    for uuid in _brain_ids(root):
        if uuid in conversations:
            continue
        if agy_cleanup.conversation_state(root, uuid) == "unverifiable":
            notes.append("跳过无法验证正文路径的产物 %s" % uuid)
            continue
        active, reason = _active(root, uuid, [])
        other = DESKTOP if source == CLI else CLI
        note = ("同 ID 的正文会话位于 %s 根，本项仅为孤立产物" % other
                if os.path.isfile(_db_path(default_root(other), uuid)) else "")
        items.append(_item(root, source, uuid, {}, agy_cleanup.files(root, uuid), active, reason,
                           "orphan_brain", {"crossRootNote": note}))
    items.sort(key=lambda item: item["updatedAt"] or 0, reverse=True)
    return items, notes


def _preview(root, uuid):
    lines = []
    for name in ("transcript.jsonl", "transcript_full.jsonl"):
        parts = ["brain", uuid, ".system_generated", "logs", name]
        if not os.path.lexists(os.path.join(root, *parts)):
            continue
        try:
            lines.extend(common.preview_lines(root, parts, limit=10))
        except common.SessionError:
            continue
        if len(lines) >= 10:
            break
    return lines[:14]


def _probe(root, source, uuid):
    if source != CLI or not is_default_root(CLI, root):
        return {"available": False, "note": "非默认 CLI 根，不调用原生 dry-run"}
    binary = common.find_binary(AGY_BINARIES + (common.which("agy"),))
    if not binary:
        return {"available": False, "note": "未找到 agy 原生 CLI"}
    result = common.run_command([binary, "conversations", "clean", "--dry-run", uuid], timeout=60)
    output = (result.get("stdout") or "") + (result.get("stderr") or "")
    matched = sorted({token for token in output.replace('"', " ").replace(",", " ").split()
                      if common.is_uuid(token)})
    return {"available": True, "binary": binary, "ok": result["ok"],
            "matched": matched, "note": output.strip()[:800]}


def _scope_changed(expected, matched):
    expected = {value for value in expected or [] if isinstance(value, str)}
    return sorted(expected) != sorted(set(matched or []))


def _residual_records(root, uuid):
    records = []
    history = os.path.join(root, "history.jsonl")
    try:
        count = agy_support.history_count(root, uuid)
    except common.SessionError as error:
        count = 1
        records.append({"database": history, "table": "residual", "count": 1,
                        "description": str(error)})
    if count:
        records.append({"database": history, "table": "conversationId", "count": count,
                        "description": "输入历史行"})
    for problem in agy_support.summary_residuals(root, uuid):
        records.append({"database": problem["path"], "table": "residual", "count": 1,
                        "description": problem["reason"]})
    protobuf = []
    agy_support.protobuf_residual(root, uuid, protobuf)
    for problem in protobuf:
        records.append({"database": problem["path"], "table": "residual", "count": 1,
                        "description": problem["reason"]})
    return records


def inspect_session(root, uuid, allow_missing=False, identity=None):
    root = os.path.abspath(os.path.expanduser(root))
    uuid = common.require_uuid(uuid)
    expected_identity = identity
    source = source_for_root(root)
    state = agy_cleanup.conversation_state(root, uuid)
    if state == "unverifiable":
        raise common.SessionError("会话正文路径无法安全验证：%s" % uuid)
    conversation = state == "present"
    orphan = uuid in _brain_ids(root) and not conversation
    if conversation:
        cascade = _cascade_id(root, uuid)
        if cascade != uuid:
            raise common.SessionError("会话归属无法校验：cascade_id=%s" % (cascade or "未读取"))
    problems = []
    files = agy_cleanup.files(root, uuid, problems)
    records = _records(root, uuid) if conversation else _residual_records(root, uuid)
    for problem in problems:
        records.append({"database": problem["path"], "table": "residual", "count": 1,
                        "description": problem["reason"]})
    if not conversation and not orphan and not files and not records:
        raise common.SessionError("未找到 %s 会话或可复核残留：%s" % (source, uuid))
    if not conversation and not allow_missing and not orphan:
        raise common.SessionError("未找到 %s 会话：%s" % (source, uuid))
    summaries = _summary_rows(root)
    children = _parents(root).get(uuid, [])
    active, reason = _active(root, uuid, children if conversation else [])
    brain = os.path.join(root, "brain", uuid)
    non_brain = [path for path in agy_cleanup.present_paths(root, uuid) if path != brain]
    if conversation:
        kind = "conversation"
    elif orphan and not non_brain and not _residual_records(root, uuid):
        kind = "orphan_brain"
    else:
        kind = "residual"
    if kind in ("conversation", "orphan_brain"):
        item = _item(root, source, uuid, summaries.get(uuid) or {}, files,
                     active, reason, kind)
    else:
        item = {
            "source": source, "id": uuid, "kind": "residual",
            "title": "残留：%s" % uuid[:8], "cwd": "", "model": "",
            "createdAt": None, "updatedAt": None,
            "bytes": sum(entry["bytes"] for entry in files), "isActive": active,
            "activeReason": reason, "archived": False, "path": root,
            "tokensUsed": 0, "fileCount": len(files), "workspaceKey": None,
            "childCount": len(children),
        }
    native = _probe(root, source, uuid) if conversation else {
        "available": False, "note": "无正文，仅补清残留"}
    return {
        "source": source, "id": uuid, "item": item, "files": files,
        "records": records,
        "preview": _preview(root, uuid) if conversation else [],
        "preserved": [
            {"path": os.path.join(root, "implicit"), "reason": "归属未验证的隐式状态"},
            {"path": os.path.join(root, "cache"), "reason": "全局缓存"},
            {"path": "brain/<uuid>/ 用户产物", "reason": "需勾选关联产物才清理"},
        ],
        "native": native,
        "canDelete": not active,
        "blockedReason": reason if active else "",
        "totalBytes": sum(entry["bytes"] for entry in files),
        "children": children,
        "identityChanges": common.identity_changes(files, expected_identity),
    }


def delete_session(root, uuid, identity=None, include_artifacts=False, allow_direct_for_test=False,
                   expected_native_matched=None):
    root = os.path.abspath(os.path.expanduser(root))
    uuid = common.require_uuid(uuid)
    source = source_for_root(root)
    if allow_direct_for_test and is_default_root(source, root):
        raise common.SessionError("--allow-direct-for-test 只能用于非默认 AGY 根")
    identity = identity or {}
    common.verify_identity(identity)
    state = agy_cleanup.conversation_state(root, uuid)
    brain = os.path.join(root, "brain", uuid)
    if state == "unverifiable":
        return common.result_item(source, uuid, "failed",
                                  error="会话正文路径无法安全验证（软链接或非普通文件），拒绝删除",
                                  preserved=["brain/%s/ 保留" % uuid])
    conversation = state == "present"
    orphan = uuid in _brain_ids(root) and not conversation
    if conversation:
        cascade = _cascade_id(root, uuid)
        if cascade != uuid:
            return common.result_item(source, uuid, "failed",
                                      error="会话归属无法校验（cascade_id=%s），拒绝删除"
                                            % (cascade or "未读取"),
                                      preserved=["brain/%s/ 保留" % uuid])
    residuals = []
    files = agy_cleanup.files(root, uuid, residuals)
    for item in files:
        expected = identity.get(item["path"])
        if expected and item.get("identity") and expected != item["identity"]:
            raise common.SessionError("目标身份在预览后变化，拒绝删除：%s" % item["path"])
    children = _parents(root).get(uuid, []) if conversation else []
    active, reason = _active(root, uuid, children)
    if active:
        return common.result_item(source, uuid, "blocked", error="会话活跃：%s" % reason,
                                  preserved=["未改动任何文件"])
    if orphan and not include_artifacts:
        others = [path for path in agy_cleanup.present_paths(root, uuid) if path != brain]
        try:
            history = bool(agy_support.history_count(root, uuid))
        except common.SessionError:
            history = True
        protobuf = []
        agy_support.protobuf_residual(root, uuid, protobuf)
        summaries = agy_support.summary_residuals(root, uuid)
        if not others and not history and not protobuf and not summaries:
            return common.result_item(source, uuid, "blocked",
                                      error="孤立产物目录需勾选「同时清理关联产物」后才可清理")
    if conversation:
        summaries = os.path.join(root, "conversation_summaries.db")
        if os.path.lexists(summaries):
            try:
                common.ensure_regular_db_in_root(root, summaries)
            except common.SessionError as error:
                return common.result_item(source, uuid, "failed", error=str(error),
                                          preserved=["未执行原生删除"])
        binary = common.find_binary(AGY_BINARIES + (common.which("agy"),))
        if source == CLI and is_default_root(CLI, root) and not allow_direct_for_test:
            if not binary:
                return common.result_item(source, uuid, "failed",
                                          error="未找到 agy 原生 CLI，拒绝回退为手删")
            if expected_native_matched is not None:
                probe = _probe(root, source, uuid)
                if not probe.get("available") or probe.get("ok") is not True:
                    return common.result_item(
                        source, uuid, "blocked",
                        error="原生预检不可用或失败，范围无法核对，请重新确认")
                if _scope_changed(expected_native_matched, probe.get("matched") or []):
                    return common.result_item(
                        source, uuid, "blocked",
                        error="原生清理范围已变化，请重新确认")
            native = common.run_command([binary, "conversations", "clean", "--yes", uuid], timeout=120)
            if not native["ok"]:
                message = (native.get("stdout") or native.get("stderr")
                           or native.get("error") or "").strip()
                blocked = any(word in message.lower() for word in ("active", "busy", "in use", "skip"))
                return common.result_item(source, uuid, "blocked" if blocked else "failed",
                                          error="原生清理未完成：%s" % message[:500])
            if os.path.lexists(_db_path(root, uuid)):
                return common.result_item(source, uuid, "failed",
                                          error="原生清理后正文数据库仍存在，拒绝手删")
        elif source == CLI and not allow_direct_for_test:
            return common.result_item(source, uuid, "failed",
                                      error="非默认 CLI 根需要显式 --allow-direct-for-test")
    before = {item["path"]: item["bytes"] for item in files}
    removed, freed = agy_cleanup.remove_files(
        root, uuid, identity, include_artifacts, residuals)
    pruned = []
    _prune_summaries(root, uuid, pruned, residuals)
    agy_cleanup.cleanup_history(root, uuid, pruned, residuals)
    for path, size in before.items():
        if not os.path.lexists(path) and path not in removed:
            freed += size
            removed.append(path)
    for problem in agy_cleanup.audit(root, uuid, include_artifacts):
        residuals.append(problem)
    preserved = ["implicit/、cache/ 与全局设置保留"]
    if not include_artifacts and os.path.lexists(brain):
        preserved.append("brain/%s/ 用户产物未勾选，已保留" % uuid)
    if not conversation and not files and not residuals:
        preserved.append("会话记录已不存在，无需清理")
    return common.result_item(source, uuid, "deleted" if not residuals else "partial",
                              removed=removed, pruned=pruned, residuals=residuals,
                              preserved=preserved, freed=freed)
