"""Render and refresh local agent instructions for a remote mirror."""

import hashlib
from pathlib import Path
import re
import stat

from . import binding, mirror_fs, remote_ops


BEGIN = "<!-- ferret-remote:begin -->"
END = "<!-- ferret-remote:end -->"
REMOTE_BEGIN = "<!-- ferret-remote:source-begin -->"
REMOTE_END = "<!-- ferret-remote:source-end -->"
DOC_NAMES = ("AGENTS.md", "CLAUDE.md")
MAX_DOC_BYTES = 256 * 1024


def _marker(marker):
    return re.compile(r"(?m)^" + re.escape(marker) + r"[ \t]*(?:\r?\n|$)")


class MarkerError(ValueError):
    pass


def _section(text, begin, end):
    starts = list(_marker(begin).finditer(text))
    ends = list(_marker(end).finditer(text))
    if not starts and not ends:
        return None
    if len(starts) != 1 or len(ends) != 1 or starts[0].end() > ends[0].start():
        raise MarkerError(f"Unbalanced or duplicate Ferret markers: {begin}")
    return starts[0].start(), ends[0].end()


def strip_managed_block(text):
    managed = _section(text, BEGIN, END)
    if managed:
        text = text[:managed[0]] + text[managed[1]:]
    _section(text, REMOTE_BEGIN, REMOTE_END)
    return _marker(REMOTE_END).sub("", _marker(REMOTE_BEGIN).sub("", text))


def managed_block(workspace):
    return (
        f"{BEGIN}\n"
        "# Ferret remote mirror\n\n"
        f"- Workspace ID \x60{workspace.id}\x60\n"
        f"- SSH probeHost \x60{workspace.probe_host}\x60\n"
        f"- Remote remotePath \x60{workspace.remote_path}\x60\n"
        f"- Sandbox \x60{workspace.sandbox}\x60\n"
        f"- Absolute mirror path \x60{workspace.mirror_dir}\x60\n"
        f"- Absolute cache path \x60{workspace.cache_dir}\x60\n\n"
        f"Pass \x60workspace=\"{workspace.mirror_dir}\"\x60 to the Ferret MCP tools.\n\n"
        "- Browse and read with \x60remote_list_dir\x60, \x60remote_stat\x60, \x60remote_read\x60 and \x60remote_search\x60.\n"
        "- Change files with \x60remote_write\x60, \x60remote_edit\x60 and \x60remote_fs_op\x60.\n"
        "- Only full-access allows commands. Run approved commands with \x60remote_exec\x60 and manage background runs with \x60remote_job\x60.\n"
        "- Only with full-access, download external data, packages, or files directly on the remote server via \x60remote_exec\x60 or \x60remote_job\x60, "
        "rather than downloading locally and uploading with \x60remote_cache_push\x60.\n"
        "- Transfer selected files with \x60remote_cache_pull\x60 and \x60remote_cache_push\x60. "
        "Confirm the binding with \x60remote_info\x60.\n"
        "- Cite remote files as plain workspace-relative paths. Do not pull files merely to mention them. "
        "Only transfer files for requested local use or follow the active ferret-preview skill for previews. "
        "Never emit unopenable remote paths as clickable links.\n\n"
        "Do not run local Bash to inspect or execute remote code or treat this mirror as the full remote repository. "
        f"Keep every local preview, temporary file and cached copy inside \x60{workspace.cache_dir}\x60.\n"
        f"{END}\n"
    )


def merge_document(existing, header, source):
    # Marker-shaped lines in upstream instructions cannot claim ownership of local sections.
    for marker in (BEGIN, END, REMOTE_BEGIN, REMOTE_END):
        source = _marker(marker).sub(lambda match: "\\" + match[0], source)
    merged = ""
    if source:
        terminated = source if source.endswith("\n") else source + "\n"
        merged = f"{REMOTE_BEGIN}\n{terminated}{REMOTE_END}\n"
    managed = _section(existing, BEGIN, END)
    enrolled = _section(existing, REMOTE_BEGIN, REMOTE_END)
    if managed and enrolled and managed[0] < enrolled[1] and enrolled[0] < managed[1]:
        raise ValueError("Overlapping Ferret document sections")
    if enrolled:
        if managed:
            replacements = [(managed, header), (enrolled, merged)]
            for (start, end), content in sorted(replacements, reverse=True):
                existing = existing[:start] + content + existing[end:]
            return existing
        return header + existing[:enrolled[0]] + merged + existing[enrolled[1]:]
    if managed:
        return existing[:managed[0]] + header + merged + existing[managed[1]:]
    return header + merged + existing


def sync_remote_skill(mirror):
    """Refresh only our own project skill. Preserve locally edited copies."""
    resources = Path(__file__).resolve().parents[1]
    source = resources / "skills/ferret-remote/SKILL.md"
    if resources.name == "scripts":
        source = resources.parent / "docs/skills/ferret-remote/SKILL.md"
    content = source.read_bytes()
    folder = mirror
    for part in (".agents", "skills", "ferret-remote"):
        folder = binding.real_child(folder, part, create=True)
    target = folder / "SKILL.md"
    stamp = binding.real_child(mirror, ".ferret") / "remote-skill.sha256"
    for file in (target, stamp):
        if file.is_symlink() or (file.exists() and not file.is_file()):
            raise ValueError(f"技能文件路径冲突：{file}")
    if target.exists():
        previous = target.read_bytes()
        if previous == content:
            return
        if not stamp.exists() or stamp.read_bytes() != hashlib.sha256(previous).hexdigest().encode():
            raise ValueError("镜像内已有自定义 ferret-remote 技能，已保留原文件。")
    mirror_fs.write_local(mirror, target, content, mode=0o644)
    mirror_fs.write_local(mirror, stamp, hashlib.sha256(content).hexdigest().encode())


def _local_docs(mirror):
    snapshot = {}
    for name in DOC_NAMES:
        path = mirror / name
        if path.is_symlink():
            raise ValueError(f"Mirror instruction file cannot be a symlink: {path}")
        snapshot[name] = (path.read_bytes().decode(), stat.S_IMODE(path.stat().st_mode)) if path.exists() else ("", None)
    return snapshot


def refresh_docs(workspace):
    mirror = workspace.mirror_dir
    control = binding.real_child(mirror, ".ferret")
    with binding.directory_lock(control):
        # Install locally even when SSH is unavailable.
        skill_error = None
        try:
            sync_remote_skill(mirror)
        except (OSError, ValueError) as error:
            skill_error = str(error)
        before = _local_docs(mirror)

    # SSH may be slow. Do not block cache operations while reading both files.
    sources = remote_ops.documents(workspace, DOC_NAMES, MAX_DOC_BYTES)
    header = managed_block(workspace)
    documents = [(mirror / name, merge_document(text, header, sources[name]).encode(), mode)
                 for name, (text, mode) in before.items()]
    with binding.directory_lock(control):
        if before != _local_docs(mirror):
            raise ValueError("镜像说明在刷新期间已修改，已保留本地内容，请重新刷新")
        legacy_tree = control / "remote-tree.txt"
        if legacy_tree.exists() and not legacy_tree.is_symlink() and legacy_tree.is_file():
            legacy_tree.unlink()
        for path, data, mode in documents:
            if mode is not None and data == before[path.name][0].encode():
                continue
            mirror_fs.write_local(mirror, path, data, mode=mode if mode is not None else 0o644)
    result = {"mirrorPath": str(mirror), "documents": list(DOC_NAMES)}
    if skill_error:
        result["docsError"] = skill_error
    return result
