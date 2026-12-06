"""Apply the Ferret remote mirror policy through each Agent's Hook protocol."""

import argparse
from itertools import chain
import json
import os
from pathlib import Path
import posixpath
import re
import shlex
import stat
import sys

if __package__:
    from .hook_protocols import absolute_path, decode, encode, registered_protocols
else:
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from hook_protocols import absolute_path, decode, encode, registered_protocols


SIMPLE_FLAGS = {"ls": "alAh1", "cat": "nb", "head": "", "tail": "", "wc": "lwmc", "stat": ""}
CACHE_MUTATION_FLAGS = {"rm": "rfRdv", "mkdir": "pv"}
SHELL_SYNTAX = re.compile(r"[;&|<>$*?~\x60!()\[\]{}\\\r\n]")
T3_NODE = ("$T3_ACP_MCP_NODE", "${T3_ACP_MCP_NODE}",
           '"$T3_ACP_MCP_NODE"', '"${T3_ACP_MCP_NODE}"')
T3_ENTRYPOINT = ("$T3_ACP_MCP_ENTRYPOINT", "${T3_ACP_MCP_ENTRYPOINT}",
                 '"$T3_ACP_MCP_ENTRYPOINT"', '"${T3_ACP_MCP_ENTRYPOINT}"',
                 '${T3_ACP_MCP_ENTRYPOINT:+"$T3_ACP_MCP_ENTRYPOINT"}',
                 "${T3_ACP_MCP_ENTRYPOINT:+$T3_ACP_MCP_ENTRYPOINT}")
T3_PATH_CHAR = r"""[^ \t\x00-\x1f\x7f'"#;&|<>$*?~^\x60!()\[\]{}\\]"""
T3_QUOTED_PATH = rf"(?:{T3_PATH_CHAR}| )+"
# A leading = expands to a command path in zsh when unquoted.
T3_PATH = rf"(?!=){T3_PATH_CHAR}+|'{T3_QUOTED_PATH}'|\"{T3_QUOTED_PATH}\""
# Accept escaped apostrophes and the double-quoted apostrophe splice from shlex.quote.
T3_JSON = r"""(?:'[^']*'|\\'|"'")+|"(?:[^"\\$\x60!\r\n]|\\[^$\x60!\r\n])*"|\{\}"""
T3_COMMAND = re.compile(
    r"[ \t]*(?:ELECTRON_RUN_AS_NODE=1[ \t]+)?"
    rf"(?P<node>{'|'.join(map(re.escape, T3_NODE))}|{T3_PATH})[ \t]+"
    rf"(?:(?P<entrypoint>{'|'.join(map(re.escape, T3_ENTRYPOINT))}|{T3_PATH})[ \t]+)?"
    rf"acp-mcp-call[ \t]+[A-Za-z][A-Za-z0-9_.-]*[ \t]+(?P<json>{T3_JSON})[ \t]*"
)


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


def cache_mutation_target(cache, cwd, arg):
    if arg in ("", "-", ".", "..") or arg.startswith("="):
        return False
    target = cwd / arg
    lexical = Path(os.path.abspath(target))
    if lexical == cache or not contains(cache, lexical) or cache.is_symlink():
        return False
    try:
        # Walk before normalizing '..' so it cannot hide a symlink component.
        current = Path(target.anchor)
        for part in target.parts[1:]:
            current = current.parent if part == ".." else current / part
            if current.is_symlink():
                return False
        resolved = target.resolve()
        return resolved != cache and contains(cache, resolved)
    except (OSError, ValueError, RuntimeError):
        return False


def is_t3_acp_mcp_call(command):
    # Match shell source first so shlex only decodes words whose quoting is safe.
    match = T3_COMMAND.fullmatch(command)
    if match is None or "\0" in command:
        return False
    for token, expansions, variable in (
        (match["node"], T3_NODE, "T3_ACP_MCP_NODE"),
        (match["entrypoint"], T3_ENTRYPOINT, "T3_ACP_MCP_ENTRYPOINT"),
    ):
        if token is not None and token not in expansions:
            expected = os.environ.get(variable)
            if not expected or shlex.split(token) != [expected]:
                return False
    try:
        return isinstance(json.loads(shlex.split(match["json"])[0]), dict)
    except (ValueError, RecursionError):
        return False


def may_inspect(command, cwd, cache):
    if is_t3_acp_mcp_call(command):
        return True
    if SHELL_SYNTAX.search(command) or "\0" in command:
        return False
    try:
        tokens = shlex.split(command)
    except ValueError:
        return False
    if not tokens:
        return False
    program, *args = tokens
    if program == "pwd":
        return not args and in_cache(cache, cwd)
    mutates_cache = program in CACHE_MUTATION_FLAGS
    flags = CACHE_MUTATION_FLAGS.get(program) if mutates_cache else SIMPLE_FLAGS.get(program)
    if flags is None or (mutates_cache and any(char in command for char in "^#")):
        return False
    operands = []
    options = True
    args = iter(args)
    for arg in args:
        if options and arg == "--":
            options = False
        elif options and arg.startswith("-"):
            if arg == "-n" and program in ("head", "tail"):
                if not re.fullmatch(r"[0-9]+", next(args, "")):
                    return False
            elif len(arg) < 2 or any(flag not in flags for flag in arg[1:]):
                return False
        else:
            operands.append(arg)
    if not operands:
        return program == "ls" and in_cache(cache, cwd)
    if mutates_cache:
        return all(cache_mutation_target(cache, cwd, arg) for arg in operands)
    return all(arg != "-" and in_cache(cache, cwd / arg)
               and ((cwd / arg).is_file() or (cwd / arg).is_dir()) for arg in operands)


def session_message(mirror, info):
    return (
        f"[Ferret Remote] 当前目录是远端镜像（目标 {info['probeHost']}:{info['remotePath']}，"
        f"权限 {info['sandbox']}）。请使用 ferret-remote MCP 的 remote_* 工具操作远端"
        f"（workspace=\"{mirror}\"）；本地缓存文件仅允许存放于 {mirror / 'cache'}。"
        "回复中引用或展示远端文档、图片或 PDF 时，先用 remote_cache_pull 拉到 "
        f"{mirror / 'cache'}（返回 localPaths 映射），或使用 remote_write / remote_edit "
        "返回的 localPath，再做可点击链接或内嵌图片。"
        f"本地终端可查看 {mirror / 'cache'}，在其中清理缓存或创建子目录，"
        "也可调用 T3 Code 的 acp-mcp-call 回退入口。"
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
    shell = {"antigravity": "run_command", "minimax": "bash"}.get(request.client, "Bash")
    if tool == shell:
        command = inputs.get("CommandLine") if antigravity else None
        command = command or inputs.get("command")
        workdir = inputs.get("Cwd" if antigravity else "workdir")
        workdir = cwd if workdir in (None, "") else absolute_path(workdir)
        if workdir is None or not isinstance(command, str) or not may_inspect(command, workdir, cache):
            return (f"请使用 remote_exec（workspace=\"{mirror}\"）运行远端命令。"
                    f"本地 {shell} 可查看 {cache}，在其中清理缓存或创建子目录，"
                    "也可调用 T3 Code 的 acp-mcp-call 回退入口。")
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
