"""AGY deletion primitives: inventory, guarded removal, and residual audit.

The store owns discovery and native-CLI orchestration; this module owns the
file-level cleanup so that "whose inode was confirmed" survives all the way to
`remove_file` / `remove_tree`, and so retries can prove zero residues.
"""

import os
import stat

from . import common
from .agy_support import history_count, protobuf_residual, summary_residuals

SIDECARS = ("", "-wal", "-shm", "-journal")
FOLDERS = ("conversations", "conversations_precompact")


def db_path(root, uuid):
    return os.path.join(root, "conversations", uuid + ".db")


def conversation_state(root, uuid):
    """Return 'present', 'missing' or 'unverifiable' for conversations/<uuid>.db."""
    folder = os.path.join(root, "conversations")
    try:
        folder_info = os.lstat(folder)
    except FileNotFoundError:
        return "unverifiable"
    except OSError:
        return "unverifiable"
    if stat.S_ISLNK(folder_info.st_mode) or not stat.S_ISDIR(folder_info.st_mode):
        return "unverifiable"
    try:
        info = os.lstat(db_path(root, uuid))
    except FileNotFoundError:
        return "missing"
    except OSError:
        return "unverifiable"
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
        return "unverifiable"
    return "present"


def present_paths(root, uuid):
    paths = []
    for folder in FOLDERS:
        for suffix in SIDECARS:
            path = os.path.join(root, folder, uuid + ".db" + suffix)
            if os.path.lexists(path):
                paths.append(path)
    for folder, name in (("annotations", uuid + ".pbtxt"),
                         ("presence", uuid + ".lock"),
                         ("brain", uuid)):
        path = os.path.join(root, folder, name)
        if os.path.lexists(path):
            paths.append(path)
    return paths


def _kind(parts):
    if parts[0] == "brain":
        return "brain-artifacts"
    if parts[0] == "annotations":
        return "annotation"
    if parts[0] == "presence":
        return "presence-lock"
    return "session-db" if parts[-1].endswith(".db") else "wal"


def files(root, uuid, residuals=None):
    """Inventory every present artifact; unreadable paths become residuals."""
    output = []
    for path in present_paths(root, uuid):
        parts = os.path.relpath(path, root).split(os.sep)
        try:
            output.append(common.entry(root, parts, _kind(parts)))
        except common.SessionError as error:
            if residuals is not None:
                residuals.append(common.residual(path, str(error)))
    return output


def remove_files(root, uuid, identity, include_artifacts, residuals):
    removed, freed = [], 0
    for item in files(root, uuid, residuals):
        if item["kind"] == "brain-artifacts" and not include_artifacts:
            continue
        path = item["path"]
        if not os.path.lexists(path):
            continue
        expected = identity.get(path)
        try:
            parts = os.path.relpath(path, root).split(os.sep)
            if item["kind"] == "brain-artifacts":
                size, paths = common.remove_tree(root, parts, expected)
                removed.extend(paths)
                freed += size
            else:
                freed += common.remove_file(root, parts, expected)
                removed.append(path)
        except common.SessionError as error:
            residuals.append(common.residual(path, str(error)))
    return removed, freed


def cleanup_history(root, uuid, pruned, residuals):
    path = os.path.join(root, "history.jsonl")
    if os.path.islink(path):
        residuals.append(common.residual(path, "history.jsonl 是软链接，拒绝写回"))
        return
    if not os.path.isfile(path):
        return
    try:
        if not history_count(root, uuid):
            return
    except common.SessionError as error:
        residuals.append(common.residual(path, str(error)))
        return
    holders = common.open_holders([path])
    if holders.get("error"):
        residuals.append(common.residual(
            path, "history.jsonl 占用检查失败，未写回：%s" % holders["error"]))
        return
    if holders.get("processes"):
        residuals.append(common.residual(
            path, "history.jsonl 正被 %s 持有，未写回" % common.holder_note(holders)))
        return
    try:
        count = common.filter_jsonl(
            path, lambda record: record.get("conversationId") == uuid)
        if count:
            pruned.append("history.jsonl[conversationId]: %d" % count)
    except common.SessionError as error:
        residuals.append(common.residual(path, str(error)))


def audit(root, uuid, include_artifacts):
    """Every still-present or unverifiable residue after a cleanup attempt."""
    problems = []
    brain = os.path.join(root, "brain", uuid)
    for path in present_paths(root, uuid):
        if path == brain and not include_artifacts:
            continue
        problems.append(common.residual(path, "清理后仍存在残留"))
    problems.extend(summary_residuals(root, uuid))
    history = os.path.join(root, "history.jsonl")
    try:
        if history_count(root, uuid):
            problems.append(common.residual(history, "history.jsonl 仍含该会话记录"))
    except common.SessionError as error:
        problems.append(common.residual(history, str(error)))
    protobuf_residual(root, uuid, problems)
    return problems
