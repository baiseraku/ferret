"""Antigravity CLI quota collection with bounded subprocess execution."""

import json
import os
import shutil
import signal
import subprocess
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from . import cache, procguard

_TIMEOUT = 25.0
_EPOCH_PLACEHOLDER_SECONDS = 86400
_SENSITIVE = ("API_KEY", "APIKEY", "_KEY", "TOKEN", "SECRET", "PASSWORD",
              "COOKIE", "CREDENTIAL", "OAUTH", "AUTH")
_AUTH_WORDS = ("login", "log in", "sign in", "signin", "unauthorized",
               "not logged", "credential", "authentication")


def sanitized_env(env: Dict[str, str], home: Optional[Path] = None) -> Dict[str, str]:
    clean = {}
    for key, value in env.items():
        upper = str(key).upper()
        if any(part in upper for part in _SENSITIVE):
            continue
        if isinstance(value, str):
            clean[key] = value
    if home is not None:
        clean.setdefault("HOME", str(home))
    return clean


def find_binary(home: Path, env: Dict[str, str]) -> Optional[str]:
    candidate = Path(home) / ".local" / "bin" / "agy"
    if candidate.is_file() and os.access(str(candidate), os.X_OK):
        return str(candidate)
    return shutil.which("agy", path=env.get("PATH", ""))


def _terminate(process: subprocess.Popen) -> None:
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except OSError:
        try:
            process.kill()
        except OSError:
            pass


def run_usage(binary: str, env: Dict[str, str], timeout: float = _TIMEOUT
              ) -> Tuple[Optional[int], bytes, bytes, bool]:
    process = procguard.spawn_managed(
        "agy", [binary, "usage", "--json"], stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
    try:
        out, err = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _terminate(process)
        try:
            out, err = process.communicate(timeout=2.0)
        except subprocess.TimeoutExpired:
            process.kill()
            try:
                out, err = process.communicate(timeout=2.0)
            except subprocess.TimeoutExpired:
                for stream in (process.stdout, process.stderr):
                    try:
                        stream.close()
                    except Exception:
                        pass
                out, err = b"", b""
        return None, out or b"", err or b"", True
    finally:
        procguard.unregister(process)
    return process.returncode, out or b"", err or b"", False


def _text(value: Any) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    if isinstance(value, str):
        return value
    return ""


def _group_identity(name: str, index: int) -> Tuple[str, str]:
    lowered = name.lower()
    if "gemini" in lowered:
        return "gemini", "Gemini"
    if "claude" in lowered or "gpt" in lowered:
        return "claude-gpt", "Claude/GPT"
    return "model-group-%d" % index, "模型组 %d" % index


def _bucket_window(value: Any, index: int) -> Tuple[str, str, Optional[int]]:
    text = value.lower() if isinstance(value, str) else ""
    compact = text.replace("-", "").replace("_", "").replace(" ", "")
    if "week" in compact:
        return "weekly", "周", 604800
    if compact in ("5h", "5hour", "fivehour") or "5hour" in compact:
        return "5h", "5 小时", 18000
    return "window-%d" % index, "窗口 %d" % index, None


def _reset(value: Any) -> Optional[str]:
    parsed = cache.parse_time(value)
    if parsed is None:
        return None
    try:
        if parsed.timestamp() <= _EPOCH_PLACEHOLDER_SECONDS:
            return None
    except (OverflowError, OSError, ValueError):
        return None
    return cache.rfc3339(parsed)


def parse_usage(payload: Any) -> dict:
    if not isinstance(payload, dict):
        raise ValueError("payload")
    command = payload.get("command")
    data = command.get("data") if isinstance(command, dict) else None
    groups = data.get("groups") if isinstance(data, dict) else None
    if not isinstance(groups, list) or not groups:
        raise ValueError("groups")
    parsed_groups = []
    used_ids = set()
    for group_index, group in enumerate(groups, 1):
        if not isinstance(group, dict):
            continue
        name = group.get("name") if isinstance(group.get("name"), str) else ""
        group_id, label = _group_identity(name, group_index)
        if group_id in used_ids:
            suffix = 2
            while "%s-%d" % (group_id, suffix) in used_ids:
                suffix += 1
            group_id = "%s-%d" % (group_id, suffix)
        buckets = group.get("buckets")
        if not isinstance(buckets, list):
            continue
        parsed_buckets = []
        used_windows = set()
        for bucket_index, bucket in enumerate(buckets, 1):
            if not isinstance(bucket, dict):
                continue
            percent = cache.fraction_percent(bucket.get("remaining_fraction"))
            if percent is None:
                continue
            window_id, window_label, duration = _bucket_window(bucket.get("window"), bucket_index)
            if window_id in used_windows:
                suffix = 2
                while "%s-%d" % (window_id, suffix) in used_windows:
                    suffix += 1
                window_id = "%s-%d" % (window_id, suffix)
            used_windows.add(window_id)
            parsed_buckets.append({
                "id": window_id, "label": window_label,
                "durationSeconds": duration, "remainingPercent": percent,
                "resetsAt": _reset(bucket.get("reset_time")),
            })
        if parsed_buckets:
            used_ids.add(group_id)
            parsed_groups.append({"id": group_id, "label": label, "buckets": parsed_buckets})
    if not parsed_groups:
        raise ValueError("no groups")
    return {"groups": parsed_groups}


def collect(home: Optional[Path] = None, env: Optional[Dict[str, str]] = None,
            runner: Optional[Any] = None, now: Optional[Any] = None) -> cache.Outcome:
    home = Path(home) if home is not None else Path.home()
    env = dict(os.environ if env is None else env)
    binary = find_binary(home, env)
    if not binary:
        return cache.Outcome(status="unavailable", error_code="missing_cli")
    safe_env = sanitized_env(env, home)
    run = runner or run_usage
    try:
        code, stdout, stderr, timed_out = run(binary, safe_env, _TIMEOUT)
    except (OSError, RuntimeError):
        return cache.Outcome(status="error", error_code="runner_failed")
    if timed_out or code is None:
        return cache.Outcome(status="error", error_code="timeout")
    if code != 0:
        diagnostic = (_text(stdout) + "\n" + _text(stderr))[:4000].lower()
        error = "auth_failed" if any(word in diagnostic for word in _AUTH_WORDS) else "upstream"
        return cache.Outcome(status="error", error_code=error)
    try:
        payload = json.loads(_text(stdout))
    except ValueError:
        return cache.Outcome(status="error", error_code="invalid_response")
    try:
        data = parse_usage(payload)
    except ValueError:
        return cache.Outcome(status="error", error_code="invalid_response")
    moment = now if now is not None else cache.utcnow()
    return cache.Outcome(status="fresh", source="agyUsage",
                         sampled_at=cache.rfc3339(moment), data=data)
