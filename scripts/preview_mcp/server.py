"""Newline-delimited JSON-RPC MCP entry point for Ferret file previews."""

import json
import os
from pathlib import Path
import subprocess
import sys
from urllib.parse import unquote, urlparse
import uuid

if not __package__:
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    __package__ = "preview_mcp"

from remote_mcp import server as transport

from . import ipc_client, resolver


def object_schema(properties, required=()):
    schema = {"type": "object", "properties": properties, "additionalProperties": False}
    if required:
        schema["required"] = list(required)
    return schema


GROUP_SCHEMA = {
    "type": "string",
    "minLength": 1,
    "maxLength": 64,
    "description": "Optional conversation or group label to isolate previews",
}
ALL_SESSIONS_SCHEMA = {
    "type": "boolean",
    "default": False,
    "description": "Operate across all conversations instead of only the current conversation",
}

ITEM = object_schema({
    "path": {"type": "string", "minLength": 1, "description": "File path, local or workspace-relative"},
    "source": {"type": "string", "enum": ["auto", "local", "cache", "remote"], "default": "auto"},
    "workspace": {"type": "string", "minLength": 1, "description": "Mirror path or Ferret workspace ID"},
    "title": {"type": "string"},
    "caption": {"type": "string",
                "description": "Figure caption or explanation shown in the collapsible floating Liquid Glass bar at the bottom of the preview"},
    "page": {"type": "integer", "minimum": 1, "description": "Initial PDF page, 1-based"},
    "refresh": {"type": "boolean", "default": False, "description": "Replace the cache with the latest remote copy"},
}, ("path",))

SHOW = object_schema({
    "items": {"type": "array", "minItems": 1, "maxItems": 24, "items": ITEM},
    "mode": {"type": "string", "enum": ["append", "replace"], "default": "append"},
    "focus": {"type": "boolean", "default": False},
    "group": GROUP_SCHEMA,
}, ("items",))

LIST = object_schema({
    "group": GROUP_SCHEMA,
    "allSessions": ALL_SESSIONS_SCHEMA,
})

CLOSE = object_schema({
    "clear": {"type": "boolean", "default": False},
    "group": GROUP_SCHEMA,
    "allSessions": ALL_SESSIONS_SCHEMA,
})

TOOLS = {
    "preview_show": ("Show local or remote files in Ferret, grouped automatically by conversation. "
                     "Appends by default and updates matching files within the current conversation.",
                     SHOW, {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": True}),
    "preview_list": ("List preview files and selection for the current conversation (or all sessions).",
                     LIST, {"readOnlyHint": True, "openWorldHint": False}),
    "preview_close": ("Hide the Ferret preview panel and optionally clear the current conversation's list.",
                      CLOSE, {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": False}),
}
TYPES = {"object": dict, "array": list, "string": str, "integer": int, "boolean": bool}

_CLIENT_ALIASES = (
    ("antigravity", "Antigravity"),
    ("codex", "Codex"),
    ("dsh", "DSH"),
    ("claude", "Claude"),
    ("zcode", "ZCode"),
    ("minimax", "MiniMax"),
    ("mcode", "MiniMax"),
)


def validate(value, schema, label):
    if type(value) is not TYPES[schema["type"]]:
        raise ValueError(f"{label} must be {schema['type']}")
    if "enum" in schema and value not in schema["enum"]:
        raise ValueError(f"{label} must be one of: {', '.join(schema['enum'])}")
    if type(value) is dict:
        properties = schema["properties"]
        for key in schema.get("required", ()):
            if key not in value:
                raise ValueError(f"Missing {label}.{key}")
        for key, element in value.items():
            if key not in properties:
                raise ValueError(f"Unexpected {label}.{key}")
            validate(element, properties[key], f"{label}.{key}")
    elif type(value) is list:
        if not schema["minItems"] <= len(value) <= schema["maxItems"]:
            raise ValueError(f"{label} must contain 1 to 24 files")
        for index, element in enumerate(value):
            validate(element, schema["items"], f"{label}[{index}]")
    elif type(value) is str:
        if len(value) < schema.get("minLength", 0):
            raise ValueError(f"{label} cannot be empty")
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            raise ValueError(f"{label} exceeds maximum length {schema['maxLength']}")
        try:
            value.encode("utf-8")
        except UnicodeError:
            raise ValueError(f"{label} must be valid UTF-8") from None
    elif type(value) is int and not schema.get("minimum", value) <= value <= sys.maxsize:
        raise ValueError(f"{label} is outside the supported integer range")


def default_session_id():
    for key, prefix in (
        ("FERRET_PREVIEW_SESSION", ""),
        ("CODEX_THREAD_ID", "codex-"),
        ("HERDR_TERMINAL_ID", "herdr-"),
    ):
        value = os.environ.get(key, "").strip()
        if value:
            return f"{prefix}{value}"[:80]
    return f"mcp-{os.getpid()}-{uuid.uuid4().hex[:8]}"


def format_client_name(name):
    if not isinstance(name, str):
        return None
    cleaned = name.strip()
    if not cleaned:
        return None
    lower = cleaned.lower()
    for token, display in _CLIENT_ALIASES:
        if token in lower:
            return display
    return cleaned[:24]


def _folder_label(path):
    if not path:
        return None
    try:
        resolved = Path(path).expanduser().resolve()
        home = Path.home().resolve()
    except OSError:
        resolved = Path(path)
        home = None
    if resolved == Path("/") or (home is not None and resolved == home):
        return None
    name = resolved.name.strip()
    return name[:32] if name else None


def _project_label(roots, cwd, items):
    for item in items:
        workspace = item.get("workspace")
        label = _folder_label(workspace) if isinstance(workspace, str) else None
        if label:
            return label
    for root in roots or ():
        uri = root.get("uri") if isinstance(root, dict) else None
        if isinstance(uri, str) and uri.startswith("file://"):
            parsed = urlparse(uri)
            label = _folder_label(unquote(parsed.path))
            if label:
                return label
    if cwd is None:
        try:
            cwd = os.getcwd()
        except OSError:
            cwd = None
    return _folder_label(cwd)


def resolve_session(arguments, session_id=None, client_name=None, roots=None, cwd=None, items=()):
    group = arguments.get("group")
    if isinstance(group, str) and group.strip():
        cleaned = group.strip()
        return f"group:{cleaned}", cleaned
    sid = (session_id or "").strip() or default_session_id()
    project = _project_label(roots, cwd, items)
    client = format_client_name(client_name)
    if project and client:
        label = f"{project} · {client}"
    else:
        label = project or client or "当前对话"
    return sid, label


def _error(code, error, local_paths):
    return {"ok": False, "error": {"code": code, "message": str(error)}, "localPaths": local_paths}


def _run(name, arguments, roots, cwd, session_id=None, client_name=None):
    local_paths = {}
    shown = []
    if name == "preview_show":
        for item in arguments["items"]:
            try:
                resolved = resolver.resolve_item(item, roots, cwd)
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
                return _error("FILE_UNAVAILABLE", error, local_paths)
            shown.append(resolved)
            local_paths[item["path"]] = resolved["localPath"]
    sid, label = resolve_session(arguments, session_id=session_id, client_name=client_name,
                                 roots=roots, cwd=cwd, items=shown)
    if name == "preview_show":
        payload = {
            "command": "show",
            "items": shown,
            "mode": arguments.get("mode", "append"),
            "focus": arguments.get("focus", False),
            "sessionId": sid,
            "sessionLabel": label,
        }
    elif name == "preview_close":
        payload = {
            "command": "close",
            "clear": arguments.get("clear", False),
            "sessionId": sid,
            "sessionLabel": label,
            "allSessions": arguments.get("allSessions", False),
        }
    else:
        payload = {
            "command": "list",
            "sessionId": sid,
            "sessionLabel": label,
            "allSessions": arguments.get("allSessions", False),
        }
    try:
        reply = ipc_client.request(payload)
    except ipc_client.IPCError as error:
        return _error("PREVIEW_IPC_UNAVAILABLE", error, local_paths)
    if name == "preview_show":
        reply["localPaths"] = local_paths
    return reply


def tool_result(params, roots=None, cwd=None, session_id=None, client_name=None):
    name = params.get("name")
    if not isinstance(name, str) or name not in TOOLS:
        raise ValueError("Unknown preview tool")
    arguments = params.get("arguments", {})
    validate(arguments, TOOLS[name][1], "arguments")
    if "group" in arguments and not arguments["group"].strip():
        raise ValueError("arguments.group cannot be blank")
    result = _run(name, arguments, roots, cwd, session_id=session_id, client_name=client_name)
    return {"isError": not result["ok"], "content": [{"type": "text", "text": json.dumps(result)}]}


class Server(transport.Server):
    name = "ferret-preview"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.session_id = default_session_id()
        self.client_name = None

    def receive(self, request):
        if isinstance(request, dict) and request.get("method") == "initialize":
            params = request.get("params")
            if isinstance(params, dict):
                info = params.get("clientInfo")
                if isinstance(info, dict) and isinstance(info.get("name"), str) and info["name"].strip():
                    self.client_name = info["name"].strip()
        return super().receive(request)

    def list_tools(self):
        return [{"name": name, "description": description, "inputSchema": schema, "annotations": annotations}
                for name, (description, schema, annotations) in TOOLS.items()]

    def execute_tool(self, params, roots):
        return tool_result(params, roots, self.cwd, session_id=self.session_id, client_name=self.client_name)

    def needs_roots(self, params):
        if params.get("name") != "preview_show":
            return False
        arguments = params.get("arguments")
        items = arguments.get("items") if isinstance(arguments, dict) else None
        return isinstance(items, list) and any(
            isinstance(item, dict) and isinstance(item.get("path"), str)
            and not item.get("workspace")
            and (item.get("source") == "remote" or not Path(item["path"]).is_absolute())
            for item in items
        )


def main():
    return transport.main(Server)


if __name__ == "__main__":
    main()
