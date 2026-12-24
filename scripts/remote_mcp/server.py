"""Newline-delimited JSON-RPC MCP server for Ferret remote mirrors."""

import concurrent.futures
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
import threading

if not __package__:
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    __package__ = "remote_mcp"

from . import binding, cache_ops, remote_ops, ssh_pool


PROTOCOL = "2024-11-05"


def _tool(
    handler, description, *, read_only, destructive, idempotent, open_world=False,
    name=None, required=(), strings=(), integers=(), booleans=(), arrays=(),
):
    params = {"workspace": {"type": "string", "description": "Absolute mirror path or workspace ID"}}
    for keys, kind in ((strings, "string"), (integers, "integer"), (booleans, "boolean"), (arrays, "array")):
        for key in keys:
            params[key] = {"type": kind}
            if kind == "array":
                params[key]["items"] = {"type": "string"}
    schema = {"type": "object", "properties": params, "additionalProperties": False}
    if required:
        schema["required"] = list(required)
    annotations = {
        "readOnlyHint": read_only,
        "destructiveHint": destructive,
        "idempotentHint": idempotent,
        "openWorldHint": open_world,
    }
    return {
        "name": name or handler.__name__, "description": description,
        "inputSchema": schema, "annotations": annotations,
    }, handler


TOOLS = {schema["name"]: (schema, handler) for schema, handler in [
    _tool(remote_ops.remote_info, "Show the local mirror's remote binding and sandbox.",
          read_only=True, destructive=False, idempotent=True),
    _tool(remote_ops.remote_list_dir, "List a remote directory. Relative paths start at the workspace.",
          read_only=True, destructive=False, idempotent=True,
          strings=("path",)),
    _tool(remote_ops.remote_stat, "Read a remote path's type, size, mtime and mode.",
          read_only=True, destructive=False, idempotent=True,
          required=("path",), strings=("path",)),
    _tool(remote_ops.remote_read, "Read UTF-8 text with a zero-based line offset (up to 1,000,000), up to 100,000 lines and 2 MiB.",
          read_only=True, destructive=False, idempotent=True,
          required=("path",), strings=("path",), integers=("offset", "limit", "max_bytes")),
    _tool(remote_ops.remote_write, "Atomically write UTF-8 content, creating parent directories if needed. "
          "Returns localPath when the file was also mirrored into the local cache.",
          read_only=False, destructive=True, idempotent=True,
          required=("path", "content"), strings=("path", "content")),
    _tool(remote_ops.remote_edit, "Replace exact text in a remote file, with optional replacement of all matches. "
          "Returns localPath when the file was also mirrored into the local cache.",
          read_only=False, destructive=True, idempotent=False,
          required=("path", "old_string", "new_string"), strings=("path", "old_string", "new_string"),
          booleans=("replace_all",)),
    _tool(remote_ops.remote_search, "Search for a regex or literal text on the remote host (max 1,000 results and 60 seconds).",
          read_only=True, destructive=False, idempotent=True,
          required=("pattern",), strings=("pattern", "path"), integers=("max_matches", "timeout"),
          booleans=("literal",)),
    _tool(remote_ops.remote_exec, "Requires full-access. Run a shell command on the remote host in a workspace directory. "
          "Use background=true with remote_job for commands expected to take longer than ~30 seconds "
          "to avoid MCP request timeouts.",
          read_only=False, destructive=True, idempotent=False, open_world=True,
          required=("command",), strings=("command", "subdir"), integers=("timeout", "max_output"),
          booleans=("background",)),
    _tool(remote_ops.remote_job, "Get status or kill a detached remote job. Actions are status and kill.",
          read_only=False, destructive=True, idempotent=False,
          required=("action", "job_id"), strings=("action", "job_id"), integers=("tail_lines",)),
    _tool(remote_ops.remote_fs_op, "Create, move or remove a remote path. Operations are mkdir, move and remove.",
          read_only=False, destructive=True, idempotent=False,
          required=("operation", "path"), strings=("operation", "path", "destination"), booleans=("recursive",)),
    _tool(cache_ops.cache_pull, "Pull files or bounded directories into the local cache using relative paths. "
          "Returns localPaths, mapping each relative path to its local absolute path, for clickable links or previews.",
          read_only=False, destructive=False, idempotent=True,
          name="remote_cache_pull", required=("paths",), arrays=("paths",), integers=("max_file_bytes",),
          booleans=("force",)),
    _tool(cache_ops.cache_push, "Upload selected cached files using their relative paths.",
          read_only=False, destructive=True, idempotent=True,
          name="remote_cache_push", required=("paths",), arrays=("paths",), booleans=("force",)),
]}

TYPES = {"string": str, "integer": int, "boolean": bool, "array": list}


def tool_result(params, roots=None, cwd=None):
    if not isinstance(params, dict) or not isinstance(params.get("name"), str):
        raise ValueError("tools/call requires a tool name")
    name = params["name"]
    if name not in TOOLS:
        raise ValueError(f"Unknown tool: {name}")
    schema, handler = TOOLS[name]
    arguments = params.get("arguments", {})
    if not isinstance(arguments, dict):
        raise ValueError("Tool arguments must be an object")
    properties = schema["inputSchema"]["properties"]
    for key in schema["inputSchema"].get("required", ()):
        if key not in arguments:
            raise ValueError(f"Missing required argument: {key}")
    for key, value in arguments.items():
        if key not in properties:
            raise ValueError(f"Unexpected argument: {key}")
        kind = properties[key]["type"]
        if type(value) is not TYPES[kind] or (kind == "array" and any(type(item) is not str for item in value)):
            raise ValueError(f"Invalid argument {key}. Expected {kind}")

    kwargs = dict(arguments)
    try:
        workspace = binding.resolve_binding(kwargs.pop("workspace", None), roots, cwd)
        result = handler(workspace, **kwargs)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        reply = {"isError": True, "content": [{"type": "text", "text": str(error)}]}
        if getattr(error, "code", None) == "SSH_COOLDOWN":
            reply["structuredContent"] = {"code": error.code, "retryable": True}
        return reply
    anchor = f"[ferret-remote | {workspace.probe_host}:{workspace.remote_path} | cache: {workspace.cache_dir}]"
    return {"content": [{"type": "text", "text": f"{json.dumps(result, ensure_ascii=True)}\n{anchor}"}]}


def send(output, **fields):
    print(json.dumps({"jsonrpc": "2.0", **fields}, ensure_ascii=True, separators=(",", ":")),
          file=output, flush=True)


def send_error(output, request_id, code, message):
    send(output, id=request_id, error={"code": code, "message": message})


def _valid_id(value):
    # MCP 2025-06-18: request IDs are strings or integers, never bool/None/float.
    return isinstance(value, (str, int)) and not isinstance(value, bool)


class Server:
    name = "ferret-remote"

    def list_tools(self):
        return [schema for schema, _ in TOOLS.values()]

    def execute_tool(self, params, roots):
        return tool_result(params, roots, self.cwd)

    def needs_roots(self, params):
        arguments = params.get("arguments", {})
        return isinstance(arguments, dict) and "workspace" not in arguments

    def __init__(self, output, cwd=None, max_workers=8):
        self.output = output
        self.cwd = cwd
        self.roots = []
        self.roots_supported = False
        self.roots_pending = None
        self.root_request_number = 0
        self.waiting_for_roots = []
        self._write_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._inflight = {}
        self._futures = set()
        self._closed = False
        self._closing = False
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="ferret-tool")

    def send(self, **fields):
        with self._write_lock:
            if self._closed:
                # After stdin EOF a full, unread stdout pipe would block a worker
                # forever; dropping the reply is safe because the client is gone.
                return
            try:
                send(self.output, **fields)
            except BrokenPipeError:
                pass
            except ValueError:
                # A closed stream raises ValueError, but a circular payload must
                # still reach run_tool's internal-error handler.
                if not getattr(self.output, "closed", False):
                    raise

    def send_error(self, request_id, code, message):
        self.send(id=request_id, error={"code": code, "message": message})

    def close(self, wait=True, timeout=5.0):
        with self._state_lock:
            self._closing = True
            futures = set(self._futures)
        pending = futures
        if wait:
            _, pending = concurrent.futures.wait(futures, timeout=timeout)
        clean = not pending
        # Only stop writing once drain is over: work finishing within the timeout
        # must still deliver its response before the client goes away.
        with self._state_lock:
            self._closed = True
        if not wait or pending:
            # Kill stuck local ssh processes so shutdown cannot wait on a mux pipe.
            with self._state_lock:
                tokens = list(self._inflight.values())
            for token in tokens:
                token.cancel()
            self._executor.shutdown(wait=False, cancel_futures=True)
        else:
            self._executor.shutdown(wait=True)
        return clean

    def _forget_future(self, future):
        with self._state_lock:
            self._futures.discard(future)

    def _submit(self, request_id, params, roots, token):
        """Submit a tracked tool call; the caller must not hold _state_lock."""
        try:
            future = self._executor.submit(self.run_tool, request_id, params, roots, token)
        except RuntimeError:
            with self._state_lock:
                if self._inflight.get(request_id) is token:
                    self._inflight.pop(request_id, None)
            return
        with self._state_lock:
            self._futures.add(future)
        future.add_done_callback(self._forget_future)

    def request_roots(self):
        with self._state_lock:
            self.root_request_number += 1
            self.roots_pending = f"ferret-roots-{self.root_request_number}"
            pending = self.roots_pending
        self.send(id=pending, method="roots/list")

    def got_roots(self, response):
        result = response.get("result")
        roots = result.get("roots") if isinstance(result, dict) else None
        submissions = []
        with self._state_lock:
            if self.roots_pending is None or response.get("id") != self.roots_pending:
                return
            self.roots = [root for root in roots if isinstance(root, dict)] if isinstance(roots, list) else []
            self.roots_pending = None
            roots_snapshot = list(self.roots)
            waiting, self.waiting_for_roots = self.waiting_for_roots, []
            if not self._closing:
                for request in waiting:
                    request_id = request.get("id")
                    token = ssh_pool.CancelToken()
                    # Register under the state lock: no cancellation window
                    # exists between waiting_for_roots and _inflight.
                    self._inflight[request_id] = token
                    submissions.append((request_id, request.get("params", {}), token))
        for request_id, params, token in submissions:
            self._submit(request_id, params, roots_snapshot, token)

    def cancelled(self, params):
        if not isinstance(params, dict):
            return
        target_id = params.get("requestId")
        if not _valid_id(target_id):
            return
        with self._state_lock:
            self.waiting_for_roots = [
                request for request in self.waiting_for_roots if request.get("id") != target_id
            ]
            token = self._inflight.get(target_id)
        if token is not None:
            # Cancelling takes the token lock only, never the state lock.
            token.cancel()

    def dispatch(self, request):
        request_id = request.get("id")
        params = request.get("params", {})
        with self._state_lock:
            duplicate = request_id in self._inflight or any(
                queued.get("id") == request_id for queued in self.waiting_for_roots)
            if (not duplicate and not self._closing and self.roots_pending is not None
                    and self.needs_roots(params)):
                # Cancellation removes the queued request before roots arrive.
                self.waiting_for_roots.append(request)
                return
            submit = not duplicate and not self._closing
            if submit:
                roots = list(self.roots)
                token = ssh_pool.CancelToken()
                self._inflight[request_id] = token
        if duplicate:
            self.send_error(request_id, -32600, f"Duplicate in-flight request ID: {request_id!r}")
            return
        if not submit:
            return
        self._submit(request_id, params, roots, token)

    def run_tool(self, request_id, params, roots, token):
        try:
            try:
                with ssh_pool.use_cancel_token(token):
                    if token.is_cancelled():
                        return
                    try:
                        result = self.execute_tool(params, roots)
                    except ssh_pool.RequestCancelledError:
                        return
                    except ValueError as error:
                        if not token.is_cancelled():
                            self.send_error(request_id, -32602, str(error))
                        return
                    if not token.is_cancelled():
                        # Serialization happens here, so it is covered too.
                        self.send(id=request_id, result=result)
            except ssh_pool.RequestCancelledError:
                return
            except Exception as error:
                if not token.is_cancelled():
                    self.send_error(request_id, -32603, f"Internal error: {error}")
        finally:
            with self._state_lock:
                if self._inflight.get(request_id) is token:
                    self._inflight.pop(request_id, None)

    def receive(self, request):
        if not isinstance(request, dict) or request.get("jsonrpc") != "2.0":
            self.send_error(None, -32600, "Invalid request")
            return
        method = request.get("method")
        request_id = request.get("id")
        if method is None and ("result" in request or "error" in request):
            with self._state_lock:
                expected = self.roots_pending is not None and request_id == self.roots_pending
            if expected:
                self.got_roots(request)
            return
        if not isinstance(method, str):
            self.send_error(None, -32600, "Invalid request")
            return
        if "id" in request and not _valid_id(request_id):
            self.send_error(None, -32600, "Invalid request")
            return
        if "id" not in request:
            if method == "notifications/cancelled":
                self.cancelled(request.get("params"))
            elif self.roots_supported and method in ("notifications/initialized", "notifications/roots/list_changed"):
                self.request_roots()
            return
        params = request.get("params", {})
        if not isinstance(params, dict):
            self.send_error(request_id, -32602, "Expected object params")
            return
        with self._state_lock:
            duplicate = request_id in self._inflight or any(
                queued.get("id") == request_id for queued in self.waiting_for_roots)
        if duplicate:
            self.send_error(request_id, -32600, f"Duplicate in-flight request ID: {request_id!r}")
            return
        try:
            if method == "initialize":
                capabilities = params.get("capabilities", {})
                version = params.get("protocolVersion") or PROTOCOL
                if not isinstance(capabilities, dict) or not isinstance(version, str):
                    raise ValueError("Invalid initialize capabilities or protocol version")
                self.roots_supported = isinstance(capabilities.get("roots"), dict)
                result = {"protocolVersion": version, "capabilities": {"tools": {}},
                          "serverInfo": {"name": self.name, "version": "1.0.0"}}
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": self.list_tools()}
            elif method == "tools/call":
                self.dispatch(request)
                return
            else:
                self.send_error(request_id, -32601, f"Unknown method: {method}")
                return
        except ValueError as error:
            self.send_error(request_id, -32602, str(error))
            return
        self.send(id=request_id, result=result)

    def serve(self, input_stream):
        try:
            for line in input_stream:
                if not line.strip():
                    continue
                try:
                    message = json.loads(line)
                except ValueError:
                    self.send_error(None, -32700, "Invalid JSON")
                    continue
                self.receive(message)
        finally:
            # Drain in-flight workers briefly, but never wait forever on a
            # wedged SSH child or a full stdout pipe.
            clean = self.close(wait=True, timeout=5.0)
        return clean


def _flush_best_effort(stream, timeout=0.2):
    """Flush without letting a full pipe or a lock-holding worker block exit."""
    done = threading.Event()

    def flush():
        try:
            stream.flush()
        except (OSError, ValueError):
            pass
        finally:
            done.set()

    threading.Thread(target=flush, daemon=True).start()
    done.wait(timeout)


def main(server_type=Server):
    server = server_type(sys.stdout)
    if not server.serve(sys.stdin):
        # A worker stuck writing to a full, unread stdout pipe would make the
        # concurrent.futures atexit hook hang after stdin EOF: skip it entirely.
        _flush_best_effort(sys.stderr)
        _flush_best_effort(sys.stdout)
        os._exit(0)
    return server


if __name__ == "__main__":
    main()
