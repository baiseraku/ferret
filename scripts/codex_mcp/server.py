"""Ferret MCP entry point for Codex. Use the existing stdio/roots transport."""
import json
import os
from pathlib import Path
import sys
import time
import uuid
from urllib.parse import unquote, urlparse

if not __package__:
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    __package__ = "codex_mcp"

from remote_mcp import server as transport
from . import board
from .client import Client
from .wait import wait_batch
from .desktop import ensure_running
from .mail import Mailbox
from .pool import Jobs, Project
from .teams import new_team, owner, roster


def text_field(limit, hint):
    return dict(type="string", minLength=1, maxLength=limit, description=hint)


def number(low, high):
    return dict(type="integer", minimum=low, maximum=high)


MODEL = dict(profile=dict(type="string", enum=["lean", "full"],
                          description="Default lean. Use full for external MCP, search, desktop or browser tools."),
             model=text_field(128, "Exact model from codex_models"),
             effort=text_field(32, "Supported reasoning effort for that model"))
ACCESS = dict(type="string", enum=["read-only", "workspace-write", "danger-full-access"],
              description="New helpers default to read-only. Require explicit authorization for broader access. Existing chats retain access unless explicitly changed.")
TEAM = text_field(96, "Persistent supervisor group. Reuse returned team across calls or reconnects.")
THREAD = dict(id=text_field(36, "Codex thread UUID created by this MCP"))
PROJECT = text_field(4096, "Absolute current project root. Required when there are multiple roots.")
TOOLS = {
    "codex_models": ("List available local Codex models and supported reasoning effort values.", {}, []),
    "codex_create": ("Create 1–8 idle chats independently of the desktop. Only supply prompt when explicitly starting a single task now.",
                     dict(**MODEL, team=TEAM, count=number(1, 8), prompt=text_field(64000, "Optional first task, count must be 1"),
                          name=text_field(96, "Short conversation label"),
                          access=ACCESS), []),
    "codex_release": ("Release idle helper before desktop handoff. Set show_desktop=true to open it.",
                      dict(**THREAD, show_desktop=dict(type="boolean")), ["id"]),
    "codex_list": ("List own helpers. Use scope=teams for compact recovery or project for all helpers.",
                   dict(team=TEAM, scope=dict(type="string", enum=["mine", "teams", "project"])), []),
    "codex_send": ("Start a task without requiring the desktop. Archived helpers are detached. Use one codex_wait for the batch. Do not poll.",
                   dict(**THREAD, **MODEL, access=ACCESS, show_desktop=dict(type="boolean", description=(
                       "Open in running Codex when done. Default false to allow reuse. "
                       "Set false for ongoing collaboration or true to reopen.")), prompt=text_field(64000, "Task and relevant context")), ["id", "prompt"]),
    "codex_wait": ("Wait for 1–8 assigned helpers together, returning results and pending IDs. "
                   "Do not loop or poll pending IDs. Default 45s, max 300s if client permits.",
                   dict(ids=dict(type="array", items=THREAD["id"], minItems=1, maxItems=8, uniqueItems=True),
                        wait_seconds=number(1, 300)), ["ids"]),
    "codex_status": ("On-demand single result, not for polling. Prefer codex_wait. Use last_task=true for the last explicitly assigned result before a wake.",
                     dict(**THREAD, last_task=dict(type="boolean"), wait_seconds=number(0, 30), offset=number(0, 10000000)), ["id"]),
    "codex_message": ("Message an idle helper for a bounded read-only wake. Set wake=false for silent delivery.",
                      dict(team=TEAM, to=text_field(36, "Helper UUID or user for the team dashboard"), text=text_field(4000, "Note"),
                           wake=dict(type="boolean", default=True)), ["to", "text"]),
    "codex_messages": ("Read only notes addressed to the supervisor by default. Explicit recipient UUID or all for troubleshooting.",
                       dict(team=TEAM, recipient=text_field(36, "Recipient"), after=number(0, 2147483647),
                            wait_seconds=number(0, 10)), []),
    "codex_board": (board.DESCRIPTION + " Use the same team as codex_create.",
                    dict(team=TEAM, text=text_field(board.LIMIT, "Optional short progress update")), []),
    "codex_cancel": ("Request cancellation of a running turn from this MCP instance.", THREAD, ["id"]),
}


def project_path(roots, cwd, requested):
    paths = set()
    for root in roots:
        uri = urlparse(root.get("uri", ""))
        if uri.scheme == "file" and uri.netloc in ("", "localhost"):
            paths.add(Path(unquote(uri.path)).resolve())
    if not roots:
        local = Path(cwd or os.getcwd()).resolve()
        if local in (Path.home(), Path("/")):
            raise ValueError("客户端未提供工作目录，请从项目目录启动 Codex")
        paths.add(local)
    if requested:
        if not Path(requested).is_absolute():
            raise ValueError("project 必须是当前项目的绝对路径")
        path = Path(requested).resolve()
    elif len(paths) == 1:
        path = next(iter(paths))
    else:
        raise ValueError("请指定唯一的本机项目根目录 project")
    if path not in paths or path in (Path.home(), Path("/")) or not path.is_dir():
        raise ValueError("目录与当前工作区不匹配。请从项目目录启动客户端，或选择其声明的本机根目录。")
    return path


def arguments(name, args):
    if not isinstance(name, str) or name not in TOOLS or not isinstance(args, dict):
        raise ValueError("未知工具或参数格式不正确")
    _, fields, required = TOOLS[name]
    schema = dict(fields, project=PROJECT)
    if not set(required).issubset(args) or not set(args).issubset(schema):
        raise ValueError("请检查缺失或多余的参数")
    for k, v in args.items():
        spec = schema[k]
        if spec["type"] == "array":
            if (not isinstance(v, list) or not 1 <= len(v) <= 8
                    or any(not isinstance(tid, str) or str(uuid.UUID(tid)) != tid for tid in v)
                    or len(set(v)) != len(v)):
                raise ValueError("请传 1 至 8 个不同的 helper ID")
        elif spec["type"] == "boolean":
            if type(v) is not bool:
                raise ValueError(k + " 必须为布尔值")
        elif spec["type"] == "integer":
            if type(v) is not int or not spec["minimum"] <= v <= spec["maximum"]:
                raise ValueError(k + " 超出允许范围")
        elif not isinstance(v, str) or not v.strip() or len(v) > spec.get("maxLength", 128) or "\0" in v:
            raise ValueError(k + " 无效")
        elif "enum" in spec and v not in spec["enum"]:
            raise ValueError(k + " 不支持此选项")
    return args.copy()


class Server(transport.Server):
    name = "ferret-helpers"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.retired_client = os.getenv("FERRET_AGENT") in ("agy", "antigravity")
        self.jobs = Jobs()
        self.connection_team = new_team()

    def receive(self, request):
        if isinstance(request, dict) and request.get("method") == "initialize":
            params = request.get("params")
            info = params.get("clientInfo") if isinstance(params, dict) else None
            name = str(info.get("name", "")).lower() if isinstance(info, dict) else ""
            if "antigravity" in name or name == "agy" or name.startswith("agy-"):
                self.retired_client = True
        return super().receive(request)

    def list_tools(self):
        if self.retired_client:
            return []
        return [dict(name=k, description=desc, inputSchema=dict(type="object",
                     properties=dict(fields, project=PROJECT), required=required, additionalProperties=False))
                for k, (desc, fields, required) in TOOLS.items()]

    def needs_roots(self, params):
        return True

    def execute_tool(self, params, roots):
        if self.retired_client:
            raise ValueError("桌面子代理仅支持 Codex 主会话")
        if os.getenv("FERRET_HELPER_CHILD") == "1":
            raise ValueError("子代理不能继续派发任务")
        name = params.get("name")
        args = arguments(name, params.get("arguments", {}))
        root = project_path(roots, self.cwd, args.pop("project", None))
        supervisor = owner(params, self.connection_team)
        if name in ("codex_create", "codex_list", "codex_messages", "codex_message", "codex_board"):
            team = args.setdefault("team", supervisor)
            if team == "new":
                if name != "codex_create":
                    raise ValueError("仅创建时可使用 new")
                args["team"] = new_team()
            if name == "codex_create" and team == "legacy":
                raise ValueError("legacy 仅用于查看旧成员")
        try:
            result = self.call(name, args, Project(root, supervisor))
            failed = False
        except (ValueError, OSError, KeyError, TypeError) as exc:
            result = dict(error=str(exc) if type(exc) is ValueError else "无法访问 Codex，请检查 CLI、登录及目录权限。")
            failed = True
        return dict(isError=failed, content=[dict(type="text", text=json.dumps(result, ensure_ascii=False))])

    def call(self, name, args, project):
        self.jobs.archives.track(project)
        if name == "codex_models":
            with Client(project.root) as client:
                return dict(models=client.models(), project=str(project.root))
        if name == "codex_create":
            prompt = args.pop("prompt", None)
            if prompt and args.get("count", 1) != 1:
                raise ValueError("附带任务时只能创建一个 helper")
            result = project.create(jobs=self.jobs, **args)
            result["team"] = args["team"]
            result["desktopApp"] = ensure_running()
            if prompt:
                try:
                    result["created"][0] = self.jobs.send(project, result["created"][0]["id"], prompt)
                except (ValueError, OSError):
                    result["warning"] = "已创建会话，启动未确认。请先查询状态，不要重复创建。"
            return result
        if name == "codex_release":
            return self.jobs.release(project, **args)
        if name == "codex_list":
            return roster(project, args["team"], args.get("scope", "mine"))
        if name == "codex_board":
            return board.desktop(project, args["team"], text=args.get("text"))
        if name == "codex_send":
            result = self.jobs.send(project, **args)
            result["desktopApp"] = ensure_running()
            return result
        if name == "codex_message":
            team = args.pop("team", self.connection_team)
            if args["to"] == "user":
                return Mailbox(project).dashboard_note(team, "agy", args["text"], reply=True)
            if project.load(args["to"]).get("team", "legacy") != team:
                raise ValueError("收件人不在当前协作组")
            return self.jobs.mailbox(project).send("agy", **args)
        if name == "codex_messages":
            recipient = args.pop("recipient", "agy")
            team = args.pop("team")
            senders = None
            if recipient == "agy":
                senders = [r["id"] for r in project.list() if r.get("team", "legacy") == team]
            if senders is not None:
                senders.append("user:" + team)
            return Mailbox(project).inbox(None if recipient == "all" else recipient, senders=senders, **args)
        if name == "codex_wait":
            return wait_batch(self.jobs, project, **args)
        if name == "codex_cancel":
            return self.jobs.cancel(project, **args)
        end = time.monotonic() + args.get("wait_seconds", 0)
        while True:
            row = project.status(args["id"])
            if row["state"] not in ("starting", "running") or time.monotonic() >= end:
                break
            self.jobs.wait(args["id"], max(0, end - time.monotonic()))
        if row["state"] in ("starting", "running") and not args.get("last_task"):
            return dict(id=row["id"], state=row["state"])
        previous = row.pop("lastTask", None)
        row.pop("supervisor", None)
        if args.get("last_task") and row.get("wakeSeq"):
            if not previous:
                raise ValueError("没有可读取的上次派发结果")
            row.update(previous, state="completed", wakeSeq=None)
        offset = args.get("offset", 0)
        answer = row.get("answer", "")
        row["answer"] = answer[offset:offset+16000]
        if len(answer) > offset + 16000:
            row["nextOffset"] = offset + 16000
        return row

    def close(self, **kwargs):
        self.jobs.close()
        return super().close(**kwargs)


if __name__ == "__main__":
    transport.main(Server)
