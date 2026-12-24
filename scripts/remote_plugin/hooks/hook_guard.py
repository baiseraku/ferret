"""Apply the Ferret remote mirror policy through each Agent's Hook protocol."""

import argparse
from itertools import chain
import json
import os
from pathlib import Path
import posixpath
import re
import stat
import sys

if __package__:
    from .hook_protocols import decode, encode, registered_protocols
else:
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from hook_protocols import decode, encode, registered_protocols


def contains(root, path):
    return root == path or root in path.parents


def read_metadata(control_fd, name):
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=control_fd)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, "rb") as file:
        if not stat.S_ISREG(os.fstat(file.fileno()).st_mode):
            raise ValueError("Mirror marker must be a regular file")
        raw = file.read(65537)
    if len(raw) > 65536:
        raise ValueError("Mirror marker exceeds 64 KiB")
    data = json.loads(raw)
    fields = ("id", "name", "serverName", "probeHost", "remotePath", "sandbox", "createdAt")
    if type(data["version"]) is not int or data["version"] != 1:
        raise ValueError("Unsupported mirror marker version")
    if any(not isinstance(data[key], str) or not data[key] for key in fields):
        raise ValueError("Incomplete mirror marker")
    host = data["probeHost"]
    remote_path = data["remotePath"]
    if (not re.fullmatch(r"[A-Za-z0-9_.@:\[\]%-]+", host) or host.count("@") > 1
            or host.startswith("-") or host.split("@")[-1].startswith("-")
            or any(ord(character) < 32 for character in remote_path)
            or remote_path != "/" + posixpath.normpath("/" + remote_path.lstrip("/")).lstrip("/")
            or data["sandbox"] not in ("read-only", "workspace-write", "full-access")):
        raise ValueError("Invalid mirror marker")
    return {"version": 1, **{key: data[key] for key in fields}}


def mirror_at(cwd):
    for directory in chain((cwd,), cwd.parents):
        try:
            fd = os.open(directory / ".ferret", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        except OSError:
            continue
        try:
            binding = read_metadata(fd, "binding.json")
            legacy = read_metadata(fd, "meta.json")
        except (OSError, ValueError, TypeError, KeyError, RecursionError):
            continue
        finally:
            os.close(fd)
        if binding and legacy and binding != legacy:
            continue
        if binding or legacy:
            return directory, binding or legacy
    return None


def in_cache(cache, path):
    return not cache.is_symlink() and contains(cache, path.resolve())


def session_message(mirror, info):
    return (
        f"[Ferret Remote] 当前目录是远端镜像（目标 {info['probeHost']}:{info['remotePath']}，"
        f"权限 {info['sandbox']}）。请使用 ferret-remote MCP 的 remote_* 工具操作远端"
        f"（workspace=\"{mirror}\"），仅 full-access 可用 remote_exec 执行命令或终止后台任务；"
        "在该模式下需要下载外部文件、数据或依赖时，直接在服务器上下载（通过 remote_exec / remote_job），不要先本地下载再上传；"
        f"本地缓存文件仅允许存放于 "
        f"{mirror / 'cache'}。普通回复用远端相对路径，提及文件无需下载。需要预览时按已启用的 ferret-preview 技能操作。"
        f"本机终端命令不拦截，但禁止直接向镜像根目录（{mirror / 'cache'} 以外）写入本地文件。"
    )


def protected_path(mirror, cache, target):
    lexical = Path(os.path.abspath(target))
    resolved = target.resolve()
    return ((contains(mirror, lexical) or contains(mirror, resolved))
            and (not contains(cache, lexical) or not in_cache(cache, target) or resolved == cache))


def patch_paths(patch):
    if not isinstance(patch, str):
        return ()
    lines = patch.strip().splitlines()
    if not lines or lines[0] != "*** Begin Patch" or lines[-1] != "*** End Patch":
        return ()
    prefixes = ("*** Add File: ", "*** Delete File: ", "*** Update File: ", "*** Move to: ")
    return tuple(line[len(prefix):] for line in lines[1:-1]
                 for prefix in prefixes if line.startswith(prefix))


def pre_tool_reason(request, cwd, mirror):
    cache = mirror / "cache"
    tool, inputs = request.tool, request.inputs
    antigravity = request.client == "antigravity"
    write, edit = {"antigravity": ("write_file", "edit_file"), "minimax": ("write", "edit")}.get(
        request.client, ("Write", "Edit"))
    if tool in (write, edit):
        path = inputs.get("file_path") or inputs.get("path")
        if antigravity:
            path = inputs.get("Path") or path or inputs.get("TargetFile")
        if isinstance(path, str) and protected_path(mirror, cache, cwd / path):
            remote = "remote_write" if tool == write else "remote_edit"
            return f"请使用 {remote}（workspace=\"{mirror}\"）修改远端文件。本地文件仅可写入 {cache}。"
    if request.client == "codex" and tool == "apply_patch":
        paths = patch_paths(inputs.get("command"))
        if not paths or any(not path.strip() or protected_path(mirror, cache, cwd / path)
                            for path in paths):
            return (f"请使用 remote_edit（workspace=\"{mirror}\"）修改远端文件。"
                    f"apply_patch 需提供有效补丁，本地文件仅可写入 {cache}。")
    return None


def evaluate(request):
    if request.cwd is None:
        return encode(request)
    try:
        cwd = request.cwd.resolve(strict=True)
        match = mirror_at(cwd) if cwd.is_dir() else None
    except (OSError, RuntimeError, ValueError, TypeError, KeyError):
        return encode(request)
    if match is None:
        return encode(request)
    mirror, info = match
    if request.event == "PreToolUse":
        return encode(request, reason=pre_tool_reason(request, cwd, mirror))
    if request.event == "SessionStart" or (request.event == "UserPromptSubmit" and request.client != "antigravity"):
        return encode(request, context=session_message(mirror, info))
    return encode(request)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--client", choices=registered_protocols())
    options = parser.parse_args()
    try:
        payload = json.load(sys.stdin)
        if not isinstance(payload, dict):
            return
        output = evaluate(decode(payload, options.client))
    except (OSError, RuntimeError, ValueError, TypeError):
        return
    if output is not None:
        print(json.dumps(output, ensure_ascii=True))


if __name__ == "__main__":
    main()
