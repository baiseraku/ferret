"""Render local agent instructions and refresh the remote tree preview."""

from pathlib import Path
import json
import re
import shlex
import stat

from . import binding, mirror_fs, remote_ops


BEGIN = "<!-- ferret-remote:begin -->"
END = "<!-- ferret-remote:end -->"
REMOTE_BEGIN = "<!-- ferret-remote:source-begin -->"
REMOTE_END = "<!-- ferret-remote:source-end -->"
DOC_NAMES = ("AGENTS.md", "CLAUDE.md")
MAX_DOC_BYTES = 256 * 1024


def hook_guard_script_path():
    relative = Path("remote_plugin/hooks/hook_guard.py")
    installed = Path("/Applications/Ferret.app/Contents/Resources") / relative
    if installed.is_file():
        return installed
    return Path(__file__).resolve().parents[1] / relative


def write_antigravity_hooks(workspace):
    mirror = workspace.mirror_dir
    hooks_path = binding.real_child(mirror, ".agents", create=True) / "hooks.json"
    if hooks_path.is_symlink():
        raise ValueError(f"Mirror hook file cannot be a symlink: {hooks_path}")
    hooks = json.loads(hooks_path.read_text(encoding="utf-8")) if hooks_path.exists() else {}
    if not isinstance(hooks, dict):
        raise ValueError(f"Expected a JSON object in {hooks_path}")
    command = {
        "type": "command",
        "command": f"/usr/bin/python3 {shlex.quote(str(hook_guard_script_path()))} --client antigravity",
        "timeout": 10,
    }
    hooks["ferret-remote-guard"] = {
        "SessionStart": [command],
        "PreToolUse": [{"matcher": "run_command|write_file|edit_file", "hooks": [command]}],
    }
    mirror_fs.write_json(mirror, hooks_path, hooks)


def _marker(marker):
    return re.compile(r"(?m)^" + re.escape(marker) + r"[ \t]*(?:\r?\n|$)")


def _section(text, begin, end):
    starts = list(_marker(begin).finditer(text))
    ends = list(_marker(end).finditer(text))
    if not starts and not ends:
        return None
    if len(starts) != 1 or len(ends) != 1 or starts[0].end() > ends[0].start():
        raise ValueError(f"Unbalanced or duplicate Ferret markers: {begin}")
    return starts[0].start(), ends[0].end()


def strip_managed_block(text):
    managed = _section(text, BEGIN, END)
    if managed:
        text = text[:managed[0]] + text[managed[1]:]
    _section(text, REMOTE_BEGIN, REMOTE_END)
    return _marker(REMOTE_END).sub("", _marker(REMOTE_BEGIN).sub("", text))


def managed_block(workspace, tree):
    preview = tree.splitlines()[:20]
    if preview:
        tree_section = "\n\nRemote tree preview\n\n" + "\n".join("    " + line for line in preview)
    else:
        tree_section = ""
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
        "- Run commands with \x60remote_exec\x60 and manage background runs with \x60remote_job\x60.\n"
        "- Transfer selected files with \x60remote_cache_pull\x60 and \x60remote_cache_push\x60. "
        "Confirm the binding with \x60remote_info\x60.\n"
        "- When referencing or showing remote documents (\x60.md\x60, \x60.html\x60, \x60.pdf\x60, code, tables) "
        f"or images (\x60.png\x60, \x60.jpg\x60, \x60.svg\x60) in a reply, first pull them into \x60{workspace.cache_dir}\x60 "
        "with \x60remote_cache_pull\x60, whose \x60localPaths\x60 maps each relative path to its local absolute path, "
        "or use the \x60localPath\x60 returned by \x60remote_write\x60 or \x60remote_edit\x60. Then link or embed that "
        f"local absolute path under \x60{workspace.cache_dir}\x60, e.g. \x60![alt](<localPath>)\x60 for images and "
        "\x60[name](<localPath>)\x60 for documents or PDFs. Never emit unopenable remote paths like "
        f"\x60{workspace.remote_path}/...\x60 as clickable links.\n\n"
        "Do not run local Bash to inspect or execute remote code or treat this mirror as the full remote repository. "
        f"Keep every local preview, temporary file and cached copy inside \x60{workspace.cache_dir}\x60."
        f"{tree_section}\n{END}\n"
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


def refresh_docs(workspace):
    mirror = workspace.mirror_dir
    control = binding.real_child(mirror, ".ferret")
    with binding.directory_lock(control):
        write_antigravity_hooks(workspace)
        tree = remote_ops.shallow_tree(workspace)["text"]
        documents = []
        header = managed_block(workspace, tree)
        for name in DOC_NAMES:
            path = mirror / name
            if path.is_symlink():
                raise ValueError(f"Mirror instruction file cannot be a symlink: {path}")
            existing = path.read_bytes().decode("utf-8") if path.exists() else ""
            mode = stat.S_IMODE(path.stat().st_mode) if path.exists() else 0o644
            info = remote_ops.doc_stat(workspace, name)
            if info and info["type"] == "file":
                source = remote_ops.read_doc(workspace, name, MAX_DOC_BYTES)
            else:
                source = ""
            documents.append((path, merge_document(existing, header, source).encode(), mode))
        mirror_fs.write_local(mirror, control / "remote-tree.txt", tree.encode())
        for path, data, mode in documents:
            mirror_fs.write_local(mirror, path, data, mode=mode)
    return {"mirrorPath": str(mirror), "documents": list(DOC_NAMES)}
