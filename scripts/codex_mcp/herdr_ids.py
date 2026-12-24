"""Herdr terminal ID inspection, active tracking, and collision-safe reset."""
import json
import os
from pathlib import Path
import re
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import time

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from codex_switch.sessions import _core_socket, _rpc

ALPHA = "0123456789bcdfghjkmnpqrstvwxyz"
ADDR_RE = re.compile(r"^t[1-9][0-9bcdfghjkmnpqrstvwxyz]*$")
DOC_TERM_RE = re.compile(r'"terminal"\s*:\s*"(t[1-9][0-9bcdfghjkmnpqrstvwxyz]*)"')
DEFAULT_MIN_RUNWAY = 256
SPINNER_RE = re.compile(r"^[⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏⠂⠐⠒⠔⠦⠶⠷⠿✳✻✽●○◐✢\s]+")


def encode_id(n):
    if not isinstance(n, int) or isinstance(n, bool) or n < 1:
        raise ValueError("编号必须为正整数")
    rem = n - 1
    length = 1
    while True:
        band = 9 * (30 ** (length - 1))
        if rem < band:
            break
        rem -= band
        length += 1
    digits = []
    for _ in range(length - 1):
        digits.append(ALPHA[rem % 30])
        rem //= 30
    return "t" + str(1 + rem) + "".join(reversed(digits))


def decode_id(addr):
    if not isinstance(addr, str) or not ADDR_RE.match(addr):
        return None
    text = addr[1:]
    offset = sum(9 * (30 ** i) for i in range(len(text) - 1))
    val = int(text[0]) - 1
    for ch in text[1:]:
        val = val * 30 + ALPHA.index(ch)
    return offset + val + 1


def choose_safe_next_id(occupied, min_runway=DEFAULT_MIN_RUNWAY):
    if not isinstance(min_runway, int) or isinstance(min_runway, bool) or min_runway < 1:
        raise ValueError("安全间隔必须为正整数")
    ids = sorted({int(x) for x in occupied if isinstance(x, int) and not isinstance(x, bool) and x >= 1})
    candidate = 1
    for occ in ids:
        if occ < candidate:
            continue
        if occ - candidate >= min_runway:
            return candidate, occ, occ - candidate
        candidate = occ + 1
    return candidate, None, None


def _upcoming_collision(current_next_id, occupied):
    if not isinstance(current_next_id, int) or current_next_id < 1:
        return None, None
    higher = [x for x in occupied if isinstance(x, int) and x >= current_next_id]
    if not higher:
        return None, None
    nearest = min(higher)
    return nearest, nearest - current_next_id


def state_dir():
    return _core_socket().parent


def _support():
    from codex_mcp import herdr
    return herdr.support()


def record_path():
    return _support() / "herdr-id-reset.json"


def backup_path():
    return _support() / "herdr-terminals-backup.json"


def _read_safe_text(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
        raise ValueError("状态文件路径不安全: " + path.name)
    if info.st_uid != os.getuid():
        raise ValueError("状态文件归属异常: " + path.name)
    return path.read_text(encoding="utf-8")


def _atomic_write_text(path, content, mode=0o600):
    if path.exists() or path.is_symlink():
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
            raise ValueError("目标文件路径不安全: " + path.name)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp-", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(str(tmp_path), str(path))
    except Exception:
        try:
            tmp_path.unlink()
        except OSError:
            pass
        raise


def _read_terminals_file(path):
    raw = _read_safe_text(path)
    if raw is None:
        return None, None
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("terminals.json 格式无效")
    next_id = data.get("next_id")
    if not isinstance(next_id, int) or isinstance(next_id, bool) or next_id < 1:
        raise ValueError("terminals.json 缺少有效的 next_id")
    if not isinstance(data.get("terminals"), dict):
        raise ValueError("terminals.json 缺少有效的 terminals")
    return raw, data


def _read_doc_addresses(path):
    try:
        raw = _read_safe_text(path)
    except (OSError, ValueError):
        return set()
    if not raw:
        return set()
    ids = set()
    for match in DOC_TERM_RE.findall(raw):
        decoded = decode_id(match)
        if decoded is not None:
            ids.add(decoded)
    return ids


def _read_record():
    try:
        raw = _read_safe_text(record_path())
        if not raw:
            return {"active": [], "lastReset": None}
        data = json.loads(raw)
        if not isinstance(data, dict):
            return {"active": [], "lastReset": None}
        active = data.get("active") if isinstance(data.get("active"), list) else []
        last_reset = data.get("lastReset") if isinstance(data.get("lastReset"), dict) else None
        return {"active": active, "lastReset": last_reset}
    except (OSError, ValueError):
        return {"active": [], "lastReset": None}


def _write_record(active, last_reset):
    payload = json.dumps({"active": active, "lastReset": last_reset}, ensure_ascii=False, indent=2) + "\n"
    _atomic_write_text(record_path(), payload, mode=0o600)


def _probe_core():
    # Passive socket RPC only. Never invoke hc because it may auto-start Core.
    try:
        _rpc("server.status", {}, timeout=2)
        listing = _rpc("terminal.list", dict(all=False, labels={}), timeout=3)
    except (FileNotFoundError, ConnectionRefusedError, TimeoutError, OSError, ValueError):
        return False, []
    rows = listing.get("terminals") if isinstance(listing, dict) else []
    return True, [row for row in rows if isinstance(row, dict)]


def _extract_status(row):
    value = row.get("status")
    if isinstance(value, dict):
        return str(value.get("state") or "unknown")
    if isinstance(value, str) and value:
        return value
    return "unknown"


def _extract_title(row, fallback_addr):
    raw_status = row.get("status")
    status_title = raw_status.get("title") if isinstance(raw_status, dict) else None
    for candidate in (row.get("name"), status_title, row.get("title")):
        if isinstance(candidate, str):
            clean = SPINNER_RE.sub("", candidate).strip()
            if clean and clean != fallback_addr:
                return clean[:120]
    cwd = row.get("cwd")
    if isinstance(cwd, str) and cwd.strip():
        tail = Path(cwd).name or cwd
        return tail[:120]
    return fallback_addr


def _entry_from_row(tid, row, now, fallback_state="live"):
    addr = encode_id(tid)
    created = row.get("created_ms")
    return {
        "id": tid,
        "address": addr,
        "title": _extract_title(row, addr),
        "cwd": str(row.get("cwd") or ""),
        "state": str(row.get("state") or fallback_state),
        "status": _extract_status(row),
        "keep": bool(row.get("keep")),
        "createdMs": created if isinstance(created, int) and not isinstance(created, bool) else None,
        "lastSeenAt": now,
    }


def _reconcile_active(saved_active, live_rows, terminals_map, doc_ids, now):
    live_ids = set()
    by_id = {}
    term_ids = set()
    for key, row in terminals_map.items():
        if isinstance(key, str) and key.isdigit():
            tid = int(key)
            if tid >= 1:
                term_ids.add(tid)
        if isinstance(row, dict):
            decoded = decode_id(row.get("address"))
            if decoded is not None:
                term_ids.add(decoded)

    # Retain saved active entries only while still backed by Core or docs.
    for item in saved_active:
        if not isinstance(item, dict):
            continue
        tid = item.get("id")
        if not isinstance(tid, int) or isinstance(tid, bool) or tid < 1:
            tid = decode_id(item.get("address"))
        if tid is None:
            continue
        if tid in term_ids or tid in doc_ids:
            by_id[tid] = {
                "id": tid,
                "address": encode_id(tid),
                "title": str(item.get("title") or encode_id(tid))[:120],
                "cwd": str(item.get("cwd") or ""),
                "state": str(item.get("state") or "live"),
                "status": str(item.get("status") or "unknown"),
                "keep": bool(item.get("keep")),
                "createdMs": item.get("createdMs") if isinstance(item.get("createdMs"), int) else None,
                "lastSeenAt": item.get("lastSeenAt") if isinstance(item.get("lastSeenAt"), (int, float)) else now,
            }

    for key, row in terminals_map.items():
        if not isinstance(row, dict) or not (isinstance(key, str) and key.isdigit()):
            continue
        tid = int(key)
        if tid < 1:
            continue
        if row.get("state") == "live" or tid in doc_ids:
            by_id[tid] = _entry_from_row(tid, row, now, fallback_state=str(row.get("state") or "live"))

    # Live RPC rows carry the freshest status and title.
    for row in live_rows:
        tid = decode_id(row.get("address"))
        if tid is None:
            continue
        live_ids.add(tid)
        by_id[tid] = _entry_from_row(tid, row, now, fallback_state="live")

    # Drop evicted entries that disappeared from live RPC, terminals.json, and docs.
    for tid in list(by_id.keys()):
        if tid not in live_ids and tid not in term_ids and tid not in doc_ids:
            by_id.pop(tid, None)

    active = [by_id[tid] for tid in sorted(by_id.keys())]
    occupied = term_ids | live_ids | set(by_id.keys())
    return active, occupied


def _build_status(data, core_online, live_rows, doc_ids, record, min_runway, save_record):
    root = state_dir()
    now = time.time()
    if data is None:
        return {
            "available": False,
            "coreOnline": core_online,
            "currentNextId": None,
            "currentAddress": None,
            "suggestedNextId": None,
            "suggestedAddress": None,
            "nextOccupiedId": None,
            "nextOccupiedAddress": None,
            "safeRunway": None,
            "upcomingCollisionId": None,
            "upcomingCollisionAddress": None,
            "upcomingCollisionDistance": None,
            "activeCount": 0,
            "workingCount": 0,
            "unkeptCount": 0,
            "occupiedCount": 0,
            "active": [],
            "lastReset": record.get("lastReset"),
            "canReset": False,
            "statePath": str(root / "terminals.json"),
        }

    active, occupied = _reconcile_active(
        record.get("active", []), live_rows, data["terminals"], doc_ids, now
    )
    if save_record:
        _write_record(active, record.get("lastReset"))

    current_id = data["next_id"]
    suggested_id, next_occ, runway = choose_safe_next_id(occupied, min_runway=min_runway)
    upcoming_id, upcoming_dist = _upcoming_collision(current_id, occupied)
    live_active = [item for item in active if item["state"] == "live"]
    working_count = sum(1 for item in live_active if item["status"] in ("working", "blocked"))
    unkept_count = sum(1 for item in live_active if not item["keep"])
    return {
        "available": True,
        "coreOnline": core_online,
        "currentNextId": current_id,
        "currentAddress": encode_id(current_id),
        "suggestedNextId": suggested_id,
        "suggestedAddress": encode_id(suggested_id),
        "nextOccupiedId": next_occ,
        "nextOccupiedAddress": encode_id(next_occ) if next_occ is not None else None,
        "safeRunway": runway,
        "upcomingCollisionId": upcoming_id,
        "upcomingCollisionAddress": encode_id(upcoming_id) if upcoming_id is not None else None,
        "upcomingCollisionDistance": upcoming_dist,
        "activeCount": len(active),
        "workingCount": working_count,
        "unkeptCount": unkept_count,
        "occupiedCount": len(occupied),
        "active": active,
        "lastReset": record.get("lastReset"),
        "canReset": suggested_id != current_id,
        "statePath": str(root / "terminals.json"),
    }


def status(save_record=True, min_runway=DEFAULT_MIN_RUNWAY):
    root = state_dir()
    core_online, live_rows = _probe_core()
    _, data = _read_terminals_file(root / "terminals.json")
    doc_ids = _read_doc_addresses(root / "docs.json")
    record = _read_record()
    return _build_status(data, core_online, live_rows, doc_ids, record, min_runway, save_record)


def _socket_alive(sock_path):
    if not sock_path.exists():
        return False
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
            conn.settimeout(0.2)
            conn.connect(str(sock_path))
        return True
    except OSError:
        return False


def _wait_core_stopped(sock_path, timeout=4.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not _socket_alive(sock_path):
            return True
        time.sleep(0.1)
    return not _socket_alive(sock_path)


def _find_core_binary(explicit=None):
    if explicit:
        path = Path(explicit)
        if path.is_file() and os.access(str(path), os.X_OK):
            return str(path)
        raise ValueError("指定的 herdr-core 不可执行: " + str(explicit))
    home = Path.home()
    candidates = [
        home / ".local/share/herdr-core/current/Contents/MacOS/herdr-core",
        home / ".local/bin/herdr-core",
    ]
    for path in candidates:
        if path.is_file() and os.access(str(path), os.X_OK):
            return str(path)
    found = shutil.which("herdr-core")
    if found:
        return found
    return None


def _start_core(core_bin=None):
    binary = _find_core_binary(core_bin)
    if not binary:
        return False, "未找到 herdr-core 可执行文件"
    env = dict(os.environ)
    env.pop("NO_COLOR", None)
    env.setdefault("PATH", "/usr/bin:/bin:/usr/sbin:/sbin")
    try:
        proc = subprocess.run(
            [binary, "--json", "server", "start"],
            env=env,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        return False, detail or "herdr-core server start 失败"
    return True, None


def _wait_core_online(timeout=2.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            _rpc("server.status", {}, timeout=1)
            return True
        except (OSError, ValueError):
            time.sleep(0.1)
    return False


def reset(confirm_stop=False, min_runway=DEFAULT_MIN_RUNWAY, restart_if_was_online=True, core_bin=None):
    if not isinstance(min_runway, int) or isinstance(min_runway, bool) or min_runway < 1:
        raise ValueError("安全间隔必须为正整数")
    root = state_dir()
    terminals_file = root / "terminals.json"
    sock_path = _core_socket()
    record = _read_record()
    was_online, live_rows = _probe_core()
    raw, data = _read_terminals_file(terminals_file)
    if data is None:
        raise ValueError("未找到 Herdr 状态文件")
    if was_online and not confirm_stop:
        raise ValueError("CONFIRM_REQUIRED:Herdr Core 当前在线，重置需要先停止并重启 Core")

    doc_ids = _read_doc_addresses(root / "docs.json")
    pre_active, pre_occupied = _reconcile_active(
        record.get("active", []), live_rows, data["terminals"], doc_ids, time.time()
    )
    previous_id = data["next_id"]

    if was_online:
        _rpc("server.stop", {}, timeout=10)
        if not _wait_core_stopped(sock_path, timeout=4.0):
            raise ValueError("Herdr Core 未在 4 秒内停止，已取消重置")
        # Re-read after stop so any final Core flush is preserved before rewriting.
        raw, data = _read_terminals_file(terminals_file)
        if data is None:
            raise ValueError("停止 Core 后未找到 terminals.json")
        previous_id = data["next_id"]
        doc_ids = _read_doc_addresses(root / "docs.json")
        live_rows = []

    post_active, post_occupied = _reconcile_active(
        pre_active, live_rows, data["terminals"], doc_ids, time.time()
    )
    occupied = pre_occupied | post_occupied
    target_id, _, runway = choose_safe_next_id(occupied, min_runway=min_runway)

    bpath = backup_path()
    _atomic_write_text(bpath, raw, mode=0o600)

    data["next_id"] = target_id
    updated_raw = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    _atomic_write_text(terminals_file, updated_raw, mode=0o600)

    last_reset = {
        "at": time.time(),
        "previousNextId": previous_id,
        "previousAddress": encode_id(previous_id),
        "newNextId": target_id,
        "newAddress": encode_id(target_id),
        "skippedCount": len(occupied),
        "safeRunway": runway,
    }
    _write_record(post_active, last_reset)

    restarted = False
    start_error = None
    if was_online and restart_if_was_online:
        if _wait_core_online(timeout=0.4):
            restarted = True
        else:
            restarted, start_error = _start_core(core_bin=core_bin)
            if restarted:
                _wait_core_online(timeout=2.0)

    _, check_data = _read_terminals_file(terminals_file)
    actual_next_id = check_data["next_id"] if check_data else target_id
    raced = actual_next_id != target_id

    if raced:
        message = (
            "检测到 Herdr Core 竞态写回，当前仍为 "
            + encode_id(actual_next_id)
            + "，请稍后重试"
        )
    elif start_error:
        message = (
            "编号已重置为 " + encode_id(target_id) + "，但自动重启 Core 失败：" + start_error
        )
    else:
        message = "已将下一个编号重置为 " + encode_id(target_id) + "（自动跳过 " + str(len(occupied)) + " 个已占用编号）"

    now_online, now_rows = _probe_core()
    result = _build_status(
        check_data,
        now_online,
        now_rows,
        _read_doc_addresses(root / "docs.json"),
        {"active": post_active, "lastReset": last_reset},
        min_runway,
        False,
    )
    result["reset"] = {
        "previousNextId": previous_id,
        "previousAddress": encode_id(previous_id),
        "newNextId": target_id,
        "newAddress": encode_id(target_id),
        "restarted": restarted,
        "raced": raced,
        "backupPath": str(bpath),
        "message": message,
    }
    return result


def handle(args):
    if not isinstance(args, dict):
        raise ValueError("无效的 Herdr 编号请求")
    action = args.get("action") or "status"
    min_runway = args.get("minRunway", DEFAULT_MIN_RUNWAY)
    if action == "status":
        return status(save_record=True, min_runway=min_runway)
    if action == "reset":
        return reset(confirm_stop=bool(args.get("confirmStop")), min_runway=min_runway)
    raise ValueError("不支持的 Herdr 编号操作")
