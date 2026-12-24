"""Ferret management MCP. No project binding or running sibling MCP required."""

import json
from pathlib import Path
import socket
import subprocess
import sys
import time

if not __package__ or __package__.startswith("scripts."):
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from codex_switch import quota_probe, vault
from codex_mcp import board, herdr_board
from remote_mcp import server as transport

SOCKET = Path.home() / "Library/Application Support/Ferret/manage/control.sock"
QUOTA = Path(__file__).resolve().parents[1] / "quota/cli.py"
TEXT = {"type": "string", "minLength": 1, "maxLength": 4096}
MODES = ["read-only", "workspace-write"]


def tool(description, properties=None, required=(), write=False):
    return dict(description=description, inputSchema=dict(
        type="object", properties=properties or {}, required=list(required), additionalProperties=False
    ), annotations=dict(readOnlyHint=not write, destructiveHint=write, openWorldHint=True))


TOOLS = {
    "ferret_herdr_board": tool("Only for a managed Herdr agent. " + board.DESCRIPTION,
                               {"text": dict(TEXT, maxLength=board.LIMIT)}, write=True),
    "ferret_accounts": tool("List local Codex account IDs, labels and active state without credentials."),
    "ferret_quota": tool("Read Ferret quota cards (cached when valid), or probe each Codex account.",
                         {"scope": {"type": "string", "enum": ["cards", "codex"]},
                          "force": {"type": "boolean"}}),
    "ferret_workspaces": tool("List saved server names, hosts, mirror root and registered workspaces."),
    "ferret_switch_account": tool(
        "Start Ferret's Codex switch. May restart desktop and managed sessions. Poll ferret_job.",
        {"accountId": TEXT}, ["accountId"], write=True),
    "ferret_create_workspace": tool(
        "Create a local mirror for a saved host and absolute remote directory. Sync Agent settings. "
        "Default workspace-write. Neither mode allows remote commands. Poll ferret_job.",
        {"host": TEXT, "remotePath": TEXT, "sandbox": {"type": "string", "enum": MODES}},
        ["host", "remotePath"], write=True),
    "ferret_job": tool("Check a management job by ID, or the latest job since Ferret started.",
                       {"jobId": TEXT}),
}


def validate(name, args):
    if not isinstance(name, str) or name not in TOOLS or not isinstance(args, dict):
        raise ValueError("Unknown management tool or invalid arguments")
    schema = TOOLS[name]["inputSchema"]
    if args.keys() - schema["properties"].keys() or set(schema["required"]) - args.keys():
        raise ValueError("Unexpected or missing argument")
    for key, value in args.items():
        field = schema["properties"][key]
        if field["type"] == "boolean":
            if type(value) is not bool:
                raise ValueError("Expected boolean")
        elif (not isinstance(value, str) or not value.strip() or len(value) > field.get("maxLength", 4096)
              or any(ord(c) < 32 for c in value) or ("enum" in field and value not in field["enum"])):
            raise ValueError("Invalid " + key)
    if name == "ferret_create_workspace":
        path = args["remotePath"]
        if not path.startswith("/") or any(part in (".", "..") for part in path.split("/")):
            raise ValueError("Expected absolute remote directory without traversal")


def app_request(payload):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.settimeout(5)
        try:
            connection.connect(str(SOCKET))
        except OSError:
            return dict(ok=False, errorCode="start_or_update_ferret")
        # Never replay a mutation when the acknowledgement may have been lost.
        connection.sendall(json.dumps(payload).encode() + b"\n")
        deadline = time.monotonic() + 5
        data = bytearray()
        while b"\n" not in data:
            connection.settimeout(max(0.001, deadline - time.monotonic()))
            chunk = connection.recv(65536)
            if not chunk or time.monotonic() > deadline or len(data) + len(chunk) > 1024 * 1024:
                raise OSError()
            data.extend(chunk)
        reply = json.loads(data.partition(b"\n")[0])
        if not isinstance(reply, dict) or type(reply.get("ok")) is not bool:
            raise ValueError()
        return reply


def accounts(local):
    snapshot = quota_probe.check_quota(local_only=local)
    keys = ("id", "label", "isActive", "plan", "status", "errorCode", "windows")
    rows = [{k: row.get(k) for k in keys} for row in snapshot["accounts"]]
    return dict(ok=True, accounts=rows, sampledAt=snapshot["sampledAt"])


def run(name, args):
    if name == "ferret_herdr_board":
        try:
            return dict(ok=True, **herdr_board.access(mcp=True, **args))
        except (ValueError, KeyError, OSError, TypeError, vault.SwitchError) as exc:
            if str(exc) == board.TOO_LARGE:
                return dict(ok=False, errorCode="note_too_large", detail=board.TOO_LARGE)
            return dict(ok=False, errorCode="check_herdr_identity_or_board")
    if name == "ferret_accounts":
        return accounts(True)
    if name == "ferret_quota":
        if args.get("scope") == "codex":
            return accounts(False)
        command = [sys.executable, "-I", "-B", str(QUOTA), "read"]
        if args.get("force"):
            command.append("--force")
        result = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True,
                                timeout=45, check=True)
        snapshot = json.loads(result.stdout)
        return dict(ok=True, cards=snapshot["cards"], generatedAt=snapshot["generatedAt"])
    if name == "ferret_create_workspace":
        args = {"sandbox": "workspace-write", **args}
        args["remotePath"] = "/" + "/".join(filter(None, args["remotePath"].split("/")))
    return app_request(dict(command=name, **args))


class Server(transport.Server):
    name = "ferret-manage"

    def request_roots(self):
        # Management is local to this user, independent of client project roots.
        pass

    def list_tools(self):
        return [dict(name=name, **item) for name, item in TOOLS.items()]

    def execute_tool(self, params, roots):
        name, args = params.get("name"), params.get("arguments", {})
        validate(name, args)
        try:
            result = run(name, args)
        except vault.SwitchError as error:
            result = dict(ok=False, errorCode=error.code)
        except Exception:
            code = "check_job_before_retry" if TOOLS[name]["annotations"]["destructiveHint"] else "read_failed"
            result = dict(ok=False, errorCode=code)
        return dict(isError=not result["ok"], content=[
            dict(type="text", text=json.dumps(result, ensure_ascii=False, allow_nan=False))])


if __name__ == "__main__":
    transport.main(Server)
