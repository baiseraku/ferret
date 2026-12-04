"""Pure validation for MiniMax quota card data; no I/O."""

import math
import re
from typing import Any, Optional

KINDS = ("text", "image", "speech", "video", "other")
LIMIT_STATES = ("limited", "exhausted", "unlimited", "unknown")
MAX_GROUPS = 32
MAX_COUNT = 9007199254740991
GROUP_RE = re.compile(r"^group-([1-9][0-9]?)$")
UTC_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


def _percent(value: Any) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        number = float(value)
    except (OverflowError, ValueError):
        return None
    if not math.isfinite(number) or not 0 <= number <= 100:
        return None
    return int(number) if number == int(number) else round(number, 2)


def _count(value: Any) -> Optional[int]:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    if value < 0 or value > MAX_COUNT:
        return None
    return value


def _duration(value: Any) -> Optional[int]:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        return None
    return value


def _time(value: Any) -> Optional[str]:
    if not isinstance(value, str) or UTC_RE.match(value) is None:
        return None
    # Import-free date check keeps this module safe to share with minimax.py.
    from datetime import datetime
    try:
        parsed = datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return None
    return value if parsed.strftime("%Y-%m-%dT%H:%M:%SZ") == value else None


def _window(value: Any, weekly: bool) -> Optional[dict]:
    if not isinstance(value, dict) or value.get("id") != ("weekly" if weekly else "interval"):
        return None
    duration = value.get("durationSeconds")
    if duration is not None and _duration(duration) is None:
        return None
    percent = value.get("remainingPercent")
    if percent is not None:
        percent = _percent(percent)
        if percent is None:
            return None
    remaining = value.get("remainingCount")
    total = value.get("totalCount")
    if remaining is not None or total is not None:
        remaining = _count(remaining)
        total = _count(total)
        if remaining is None or total is None or total <= 0 or remaining > total:
            return None
    reset = value.get("resetsAt")
    if reset is not None:
        reset = _time(reset)
        if reset is None:
            return None
    state = value.get("limitState")
    if state not in LIMIT_STATES:
        return None
    boost = value.get("boostPermille")
    if weekly:
        if boost is not None and (isinstance(boost, bool) or not isinstance(boost, int) or boost <= 0):
            return None
    elif boost is not None:
        return None
    return {"id": "weekly" if weekly else "interval",
            "durationSeconds": duration, "remainingPercent": percent,
            "remainingCount": remaining, "totalCount": total,
            "resetsAt": reset, "limitState": state,
            "boostPermille": boost}


def validate_data(data: Any) -> Optional[dict]:
    if not isinstance(data, dict):
        return None
    groups = data.get("groups")
    if not isinstance(groups, list) or not groups or len(groups) > MAX_GROUPS:
        return None
    clean = []
    seen_groups = set()
    for group in groups:
        if not isinstance(group, dict):
            return None
        group_id = group.get("id")
        if not isinstance(group_id, str) or GROUP_RE.match(group_id) is None:
            return None
        if group_id in seen_groups:
            return None
        seen_groups.add(group_id)
        kind = group.get("kind")
        if kind not in KINDS:
            return None
        available = group.get("available")
        if type(available) is not bool:
            return None
        raw_windows = group.get("windows")
        if not isinstance(raw_windows, list) or len(raw_windows) > 2:
            return None
        windows = []
        seen_windows = set()
        for window in raw_windows:
            if not isinstance(window, dict):
                return None
            weekly = window.get("id") == "weekly"
            parsed = _window(window, weekly)
            if parsed is None or parsed["id"] in seen_windows:
                return None
            seen_windows.add(parsed["id"])
            windows.append(parsed)
        if available and not windows:
            return None
        if not available and windows:
            return None
        clean.append({"id": group_id, "kind": kind,
                      "available": available, "windows": windows})
    return {"groups": clean}
