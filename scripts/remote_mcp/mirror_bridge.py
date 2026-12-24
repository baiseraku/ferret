"""Public CLI bridge (protocol v1) for Ferret remote mirrors.

External clients invoke:
    /usr/bin/python3 -I -B <path>/mirror_bridge.py <op>

Stdin: first line UTF-8 JSON header, optional newline + raw binary payload.
Stdout: single JSON line, except ``fetch`` which emits JSON header + newline + raw bytes.
"""
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import subprocess
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    __package__ = "remote_mcp"

from remote_mcp import binding, remote_ops
from preview_mcp.safety import check_sensitive, max_file_bytes

PROTOCOL = 1
MAX_TRANSFER_BYTES = 100 * 1024 * 1024


class BridgeError(Exception):
    def __init__(self, message, code="error"):
        super().__init__(message)
        self.code = code


def config_path():
    override = os.environ.get("FERRET_CONFIG_FILE")
    if override:
        return Path(override).expanduser()
    return Path.home() / "Library/Application Support/Ferret/config.json"


def identity(ws):
    key = [ws.id, ws.probe_host, ws.remote_path, ws.sandbox]
    return hashlib.sha256(json.dumps(key).encode()).hexdigest()


def registered(cwd):
    where = Path(cwd).resolve()
    cfg = config_path()
    if not cfg.is_file():
        return None
    records = json.loads(cfg.read_text(encoding="utf-8")).get("workspaces", [])
    for record in records:
        root = Path(record["localPath"]).expanduser().resolve()
        if root != where and root not in where.parents:
            continue
        ws = binding.load_binding(root)
        if any(ws.metadata()[k] != record[k] for k in ("probeHost", "remotePath", "id", "sandbox")):
            raise BridgeError("镜像绑定已变化，请在 Ferret 检查工作区", "binding")
        return ws
    return None


def relative_path(ws, path):
    p = PurePosixPath(path)
    root = PurePosixPath(ws.remote_path)
    if not p.is_absolute() or ".." in p.parts or not (p == root or root in p.parents):
        raise BridgeError("超出镜像范围", "sandbox")
    rel = p.relative_to(root)
    if any(part.startswith(".") for part in rel.parts):
        raise BridgeError("不访问隐藏路径", "sandbox")
    try:
        check_sensitive(p)
        binding.normalize_remote_path(path)
    except ValueError:
        raise BridgeError("此路径不允许访问", "sandbox") from None
    return str(rel)


def verify_workspace(header, *, require_id=True, require_binding=False):
    ws = registered(header["cwd"])
    if not ws:
        raise BridgeError("Ferret 镜像未登记或已解绑", "binding")
    if require_id and ws.id != header.get("id"):
        raise BridgeError("镜像已解绑，请重新打开工作区", "binding")
    key = identity(ws)
    expected = header.get("binding")
    if (require_binding or expected) and expected != key:
        raise BridgeError("镜像绑定已变化，请重新打开工作区", "binding")
    return ws, key


def cache_relative(ws, cwd):
    try:
        rel = str(Path(cwd).resolve().relative_to(ws.cache_dir))
        return rel or "."
    except ValueError:
        return "."


def op_detect(header):
    ws = registered(header["cwd"])
    if not ws:
        return {"ok": True, "protocol": PROTOCOL, "mirror": None}
    root = PurePosixPath(ws.remote_path)
    start = root
    try:
        rel = Path(header["cwd"]).resolve().relative_to(ws.cache_dir)
        relative_path(ws, str(root / rel))
        start = root / rel
    except (ValueError, BridgeError):
        pass
    return {
        "ok": True,
        "protocol": PROTOCOL,
        "mirror": {
            "id": ws.id,
            "name": ws.name,
            "root": str(root),
            "dir": str(start),
            "local": str(ws.mirror_dir),
            "binding": identity(ws),
            "writable": ws.sandbox in ("workspace-write", "full-access"),
            "sandbox": ws.sandbox,
            "relative": cache_relative(ws, header["cwd"]),
        },
    }


def op_list(header):
    ws, _ = verify_workspace(header)
    target = header["path"]
    relative_path(ws, target)
    binding.check_sandbox(ws.sandbox, "read", target, ws.remote_path)
    rows = remote_ops._request(
        ws.probe_host, remote_ops._HELPER, "list_dir",
        {"path": target, "root": ws.remote_path}, timeout=15,
    )
    entries = []
    for row in rows:
        name = row["name"]
        if row["type"] not in ("file", "directory") or "/" in name or name.startswith("."):
            continue
        try:
            relative_path(ws, str(PurePosixPath(target) / name))
        except BridgeError:
            continue
        entries.append(("d" if row["type"] == "directory" else "f") + name)
    return {"ok": True, "entries": sorted(entries)[:500], "total": len(entries)}


def op_fetch(header):
    ws, _ = verify_workspace(header)
    target = header["path"]
    rel = relative_path(ws, target)
    binding.check_sandbox(ws.sandbox, "read", target, ws.remote_path)
    info = remote_ops.stat_many(ws, [rel], regular_only=True)[rel]
    if not info or info["type"] != "file":
        raise BridgeError("远端文件已移除或不是普通文件", "not_found")
    if header.get("previewLimit"):
        limit = max_file_bytes(PurePosixPath(rel))
        msg = "远程预览上限为 %d MB" % (limit // 1048576)
    else:
        requested = header.get("limit", MAX_TRANSFER_BYTES)
        if not isinstance(requested, int) or requested <= 0:
            raise BridgeError("无效的文件大小限制", "limit")
        limit = min(requested, MAX_TRANSFER_BYTES)
        msg = "文件超过 Ferret 传输上限 %d MiB" % (limit // 1048576)
    if info["size"] > limit:
        raise BridgeError(msg, "limit")
    data = remote_ops.fetch_blob(ws, rel, limit, expected=info, regular_only=True)
    meta = {
        "ok": True,
        "version": "%d-%d" % (info["mtimeNs"], info["size"]),
        "size": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
    }
    return meta, data


def op_upload(header, payload):
    ws, _ = verify_workspace(header, require_binding=True)
    target = header["path"]
    rel = relative_path(ws, target)
    if ws.sandbox not in ("workspace-write", "full-access"):
        raise BridgeError("镜像不可写", "sandbox")
    binding.check_sandbox(ws.sandbox, "write", target, ws.remote_path)
    limit = min(int(header.get("limit", MAX_TRANSFER_BYTES)), MAX_TRANSFER_BYTES)
    if len(payload) > limit:
        raise BridgeError("文件超过 Ferret 传输上限 %d MiB" % (limit // 1048576), "limit")
    source_path = header.get("sourcePath")
    if source_path:
        check_sensitive(Path(source_path).resolve(strict=True))
    binding.append_audit(ws.mirror_dir, "studio_upload", {"path": rel})
    output = remote_ops.ssh_pool.run_remote_python(
        ws.probe_host, header["program"], "studio_upload", header["args"],
        stdin_bytes=payload, timeout=120, retryable=False,
    )
    if isinstance(output, bytes):
        output = output.decode("utf-8")
    return {"ok": True, "output": output}


def op_save(header, modified):
    ws, _ = verify_workspace(header, require_binding=True)
    target = header["path"]
    rel = relative_path(ws, target)
    if ws.sandbox == "read-only":
        raise BridgeError("镜像不可写", "sandbox")
    binding.check_sandbox(ws.sandbox, "write", target, ws.remote_path)
    orig_size = header["originalSize"]
    orig_sha = header["originalSha256"]
    limit = int(header.get("limit", 1048576))
    info = remote_ops.stat_many(ws, [rel], regular_only=True)[rel]
    if not info or info["type"] != "file" or info["size"] != orig_size:
        raise BridgeError("远端文件已变化，未覆盖", "conflict")
    actual = remote_ops.fetch_blob(ws, rel, limit, expected=info, regular_only=True)
    if hashlib.sha256(actual).hexdigest() != orig_sha:
        raise BridgeError("远端文件已变化，未覆盖", "conflict")
    binding.append_audit(ws.mirror_dir, "studio_save", {"path": rel})
    output = remote_ops.ssh_pool.run_remote_python(
        ws.probe_host, header["program"], "studio_save", header["args"],
        stdin_bytes=modified, timeout=120, retryable=False,
    )
    if isinstance(output, bytes):
        output = output.decode("utf-8")
    return {"ok": True, "output": output}


def op_exec(header):
    require_binding = bool(header.get("requireBinding") or header.get("binding"))
    ws, key = verify_workspace(
        header, require_id=bool(header.get("id")), require_binding=require_binding
    )
    if ws.sandbox != "full-access":
        raise BridgeError("此镜像没有远端命令权限，Git 需要 Ferret full-access", "sandbox")
    timeout = int(header.get("timeout", 20))
    max_output = int(header.get("maxOutput", 2_000_000))
    result = remote_ops.remote_exec(ws, header["command"], timeout=timeout, max_output=max_output)
    return {
        "ok": True,
        "result": result,
        "mirror": {
            "local": str(Path(header["cwd"]).resolve()),
            "binding": key,
            "root": ws.remote_path,
            "relative": cache_relative(ws, header["cwd"]),
        },
    }


def dispatch(op, header, payload):
    if op == "detect":
        return op_detect(header), None
    if op == "list":
        return op_list(header), None
    if op == "fetch":
        return op_fetch(header)
    if op == "upload":
        return op_upload(header, payload), None
    if op == "save":
        return op_save(header, payload), None
    if op == "exec":
        return op_exec(header), None
    raise BridgeError("不支持的镜像桥接操作", "error")


def main(argv=None):
    os.umask(0o077)
    args = list(sys.argv[1:] if argv is None else argv)
    op = args[0] if args else ""
    try:
        raw = sys.stdin.buffer.read()
        head_bytes, sep, payload = raw.partition(b"\n")
        header = json.loads(head_bytes.decode("utf-8")) if head_bytes.strip() else {}
        if not isinstance(header, dict):
            raise BridgeError("请求头无效", "error")
        if not sep:
            payload = b""
        result, binary = dispatch(op, header, payload)
        if binary is not None:
            sys.stdout.buffer.write(json.dumps(result, ensure_ascii=False).encode("utf-8") + b"\n" + binary)
            sys.stdout.buffer.flush()
            return 0
    except BridgeError as exc:
        result = {"ok": False, "code": exc.code, "error": str(exc)}
    except PermissionError:
        result = {"ok": False, "code": "permission", "error": "远程访问被拒绝，请检查权限"}
    except (TimeoutError, subprocess.TimeoutExpired):
        result = {"ok": False, "code": "timeout", "error": "远程操作超时，请检查连接后重试"}
    except ValueError as exc:
        result = {"ok": False, "code": "sandbox", "error": str(exc) or "此路径不允许访问"}
    except FileNotFoundError:
        result = {"ok": False, "code": "not_found", "error": "文件不存在或已移除"}
    except Exception:
        msg = "远端保存未确认，请检查连接和写入权限" if op == "save" else "远程操作失败，请检查 Ferret 绑定和 SSH 连接"
        result = {"ok": False, "code": "error", "error": msg}
    sys.stdout.buffer.write((json.dumps(result, ensure_ascii=False) + "\n").encode("utf-8"))
    sys.stdout.buffer.flush()
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
