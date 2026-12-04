"""Claude-compatible and Antigravity hooks for the Ferret remote mirror plugin."""

from itertools import islice
import json
import os
from pathlib import Path
import re
import shlex
import sys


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


def mirror_at(cwd):
    current = cwd.resolve()
    for directory in (current, *islice(current.parents, 12)):
        control = directory / ".ferret"
        meta = control / "meta.json"
        if control.is_symlink() or meta.is_symlink() or not meta.is_file():
            continue
        try:
            info = json.loads(meta.read_text(encoding="utf-8"))
            if (info["version"] == 1 and info["remotePath"].startswith("/")
                    and all(isinstance(info[key], str) and info[key]
                            for key in ("probeHost", "remotePath", "sandbox"))):
                return directory, info
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            continue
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
    if command.partition("\n")[0].strip() == "# ferret-local-ok":
        return True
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


def deny(reason):
    return {"permissionDecision": "deny", "permissionDecisionReason": reason}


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


def guard(event, cwd, mirror, info, payload):
    cache = mirror / "cache"
    if event in ("SessionStart", "UserPromptSubmit"):
        return {"additionalContext": session_message(mirror, info)}
    if event != "PreToolUse":
        return None
    tool = payload.get("tool_name")
    inputs = payload.get("tool_input")
    if not isinstance(inputs, dict):
        inputs = {}
    if tool == "Bash":
        command = inputs.get("command")
        if not isinstance(command, str) or not may_inspect(command, cwd, cache):
            return deny(f"请使用 remote_exec（workspace=\"{mirror}\"）运行远端命令。"
                        f"本地 Bash 可查看 {cache}，在其中清理缓存或创建子目录，"
                        "也可调用 T3 Code 的 acp-mcp-call 回退入口。")
    if tool in ("Write", "Edit") and isinstance(inputs.get("file_path"), str):
        target = cwd / inputs["file_path"]
        if protected_path(mirror, cache, target):
            remote = "remote_write" if tool == "Write" else "remote_edit"
            return deny(f"请使用 {remote}（workspace=\"{mirror}\"）修改远端文件。本地文件仅可写入 {cache}。")
    return None


def antigravity_guard(payload):
    roots = payload.get("workspacePaths")
    cwd = Path(payload.get("cwd") or (roots[0] if isinstance(roots, list) and roots else None)
               or os.getcwd()).resolve()
    event = payload.get("hookEventName")
    match = mirror_at(cwd)
    if event == "SessionStart" and match:
        return {"injectSteps": [{"systemMessage": {"systemMessage": session_message(*match)}}]}
    if event != "PreToolUse":
        return {}
    allow = {"decision": "allow"}
    tool_call = payload.get("toolCall")
    if match is None or not isinstance(tool_call, dict):
        return allow
    mirror, _ = match
    cache = mirror / "cache"
    tool = tool_call.get("name")
    args = tool_call.get("args")
    if not isinstance(args, dict):
        args = {}
    if tool == "run_command":
        command = args.get("CommandLine") or args.get("command")
        workdir = args.get("Cwd") or cwd
        if (not isinstance(workdir, (str, Path)) or not Path(workdir).is_absolute()
                or not isinstance(command, str) or not may_inspect(command, Path(workdir), cache)):
            reason = (f"请使用 ferret-remote MCP 的 remote_exec（workspace=\"{mirror}\"）运行远端命令。"
                      f"本地 run_command 可查看 {cache}，在其中清理缓存或创建子目录，"
                      "也可调用 T3 Code 的 acp-mcp-call 回退入口。")
            return {"decision": "deny", "reason": reason}
    if tool in ("write_file", "edit_file"):
        path = args.get("Path") or args.get("path") or args.get("file_path") or args.get("TargetFile")
        if isinstance(path, str) and protected_path(mirror, cache, cwd / path):
            remote = "remote_write" if tool == "write_file" else "remote_edit"
            reason = (f"请使用 ferret-remote MCP 的 {remote}（workspace=\"{mirror}\"）修改远端文件。"
                      f"本地文件仅可写入 {cache}。")
            return {"decision": "deny", "reason": reason}
    return allow


def main():
    try:
        payload = json.load(sys.stdin)
        if not isinstance(payload, dict):
            return
        if (sys.argv[1:] == ["--client", "antigravity"]
                or "hookEventName" in payload or "toolCall" in payload):
            print(json.dumps(antigravity_guard(payload), ensure_ascii=True))
            return
        cwd = Path(payload.get("cwd") or os.getcwd())
        event = payload.get("hook_event_name")
        match = mirror_at(cwd)
        if match is None:
            return
        result = guard(event, cwd.resolve(), *match, payload)
    except (OSError, RuntimeError, ValueError, TypeError):
        return
    if result:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": event, **result}}, ensure_ascii=True))


if __name__ == "__main__":
    main()
