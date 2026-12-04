"""Tail-scan Codex rollout JSONL files for the latest quota snapshot."""

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from . import cache

MAX_FILES = 30
MAX_TAIL_BYTES = 6 * 1024 * 1024
BUDGET_SECONDS = 2.0


def _event_account(event: dict, payload: dict) -> Optional[str]:
    containers = (event, payload, payload.get("rate_limits") if isinstance(payload, dict) else None)
    for container in containers:
        if not isinstance(container, dict):
            continue
        for key in ("account_id", "accountId", "chatgpt_account_id"):
            value = container.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return None


def _unix_time(value: Any) -> Optional[str]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not value > 0:
        return None
    try:
        moment = datetime.fromtimestamp(float(value), timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None
    return cache.rfc3339(moment)


def _window(raw: Any, window_id: str, fallback: str) -> Optional[dict]:
    if not isinstance(raw, dict):
        return None
    remaining = cache.remaining_percent(raw.get("used_percent"))
    if remaining is None:
        return None
    minutes = raw.get("window_minutes")
    seconds = None
    if isinstance(minutes, int) and not isinstance(minutes, bool) and minutes > 0:
        seconds = minutes * 60
    return {
        "id": window_id,
        "label": cache.duration_label(seconds, fallback),
        "durationSeconds": seconds,
        "remainingPercent": remaining,
        "resetsAt": _unix_time(raw.get("resets_at")),
    }


def _event_windows(rate_limits: dict) -> list:
    windows = []
    for window_id, label in (("primary", "窗口 1"), ("secondary", "窗口 2")):
        parsed = _window(rate_limits.get(window_id), window_id, label)
        if parsed is not None:
            windows.append(parsed)
    return windows


def _reading_from_event(event: Any, account_id: Optional[str]) -> Optional[dict]:
    if not isinstance(event, dict) or event.get("type") != "event_msg":
        return None
    payload = event.get("payload")
    if not isinstance(payload, dict) or payload.get("type") != "token_count":
        return None
    rate_limits = payload.get("rate_limits")
    if not isinstance(rate_limits, dict) or not rate_limits:
        return None
    sampled = cache.parse_time(event.get("timestamp"))
    if sampled is None:
        return None
    found_account = _event_account(event, payload)
    if found_account is not None and account_id and found_account != account_id:
        return None
    windows = _event_windows(rate_limits)
    if not windows:
        return None
    verified = bool(found_account and account_id and found_account == account_id)
    return {
        "sampled_at": cache.rfc3339(sampled),
        "plan": cache.known_plan(rate_limits.get("plan_type")),
        "windows": windows,
        "verified": verified,
        "moment": sampled,
    }


def _files(root: Path, deadline: float) -> list:
    sessions = root / "sessions"
    if not sessions.is_dir():
        return []
    found = []
    try:
        for path in sessions.rglob("rollout-*.jsonl"):
            if time.monotonic() > deadline:
                break
            try:
                found.append((path.stat().st_mtime, path))
            except OSError:
                continue
    except OSError:
        return []
    found.sort(key=lambda item: item[0], reverse=True)
    return [path for _, path in found[:MAX_FILES]]


def latest_reading(root: Path, account_id: Optional[str],
                   budget_seconds: float = BUDGET_SECONDS) -> Optional[dict]:
    deadline = time.monotonic() + max(0.0, float(budget_seconds))
    best = None
    for path in _files(Path(root), deadline):
        if time.monotonic() > deadline:
            break
        try:
            with path.open("rb") as handle:
                handle.seek(0, 2)
                size = handle.tell()
                start = max(0, size - MAX_TAIL_BYTES)
                handle.seek(start)
                chunk = handle.read(MAX_TAIL_BYTES)
        except OSError:
            continue
        lines = chunk.splitlines()
        if start > 0 and lines:
            lines = lines[1:]
        for index, line in enumerate(lines):
            if index % 256 == 0 and time.monotonic() > deadline:
                break
            try:
                event = json.loads(line)
            except (ValueError, UnicodeDecodeError):
                continue
            reading = _reading_from_event(event, account_id)
            if reading is None:
                continue
            if best is None or reading["moment"] > best["moment"]:
                best = reading
    if best is None:
        return None
    best = dict(best)
    best.pop("moment", None)
    return best
