"""Normalize legacy collector and snapshot data at the adapter boundary."""

from typing import Any, Optional

from .cache import WINDOW_ID_RE, _finite, duration_label, known_plan, parse_time, rfc3339, subscription_time
from .model import amount, period_kind

def _window(value: Any, fallback: str) -> Optional[dict]:
    if not isinstance(value, dict):
        return None
    window_id = value.get("id")
    if not isinstance(window_id, str) or WINDOW_ID_RE.match(window_id) is None:
        return None
    duration = value.get("durationSeconds")
    if duration is not None and (isinstance(duration, bool) or not isinstance(duration, int) or duration <= 0):
        return None
    weight = _finite(value.get("remainingPercent"))
    if weight is None or not 0 <= weight <= 100:
        return None
    reset = value.get("resetsAt")
    parsed = parse_time(reset) if reset is not None else None
    if reset is not None and parsed is None:
        return None
    return {
        "id": window_id,
        "label": duration_label(duration, fallback),
        "durationSeconds": duration,
        "remainingPercent": int(weight) if float(weight) == int(weight) else round(float(weight), 2),
        "resetsAt": rfc3339(parsed) if parsed is not None else None,
    }


def _group_label(group_id: str, index: int) -> str:
    if group_id == "gemini" or group_id.startswith("gemini-"):
        return "Gemini"
    if group_id == "claude-gpt" or group_id.startswith("claude-gpt-"):
        return "Claude/GPT"
    return "模型组 %d" % index




def balance_v1(data):
    if not isinstance(data, dict):
        return None
    available = data.get("available")
    balances = data.get("balances")
    if not isinstance(available, bool) or not isinstance(balances, list):
        return None
    clean = []
    for item in balances:
        if not isinstance(item, dict):
            return None
        if item.get("currency") not in ("CNY", "USD"):
            return None
        values = [amount(item.get(name)) for name in ("total", "toppedUp", "granted")]
        if any(value is None for value in values):
            return None
        clean.append({
            "currency": item["currency"],
            "total": values[0], "toppedUp": values[1], "granted": values[2],
        })
    if available and not clean:
        return None
    return {"available": available, "balances": clean}


def codex_v1(data):
    if not isinstance(data, dict):
        return None
    plan = data.get("plan")
    if plan is not None and known_plan(plan) is None:
        return None
    windows = data.get("windows")
    if not isinstance(windows, list) or not windows:
        return None
    clean = []
    for index, window in enumerate(windows, 1):
        parsed = _window(window, "窗口 %d" % index)
        if parsed is None:
            return None
        clean.append(parsed)
    verified = data.get("sessionAccountVerified")
    if verified is not None and not isinstance(verified, bool):
        return None
    expires = data.get("subscriptionExpiresAt")
    renews = data.get("subscriptionRenewsAt")
    if expires is not None:
        expires = subscription_time(expires)
        if expires is None:
            return None
    if renews is not None:
        renews = subscription_time(renews)
        if renews is None:
            return None
    from_token = data.get("subscriptionFromToken")
    if from_token is not None and type(from_token) is not bool:
        return None
    return {"plan": known_plan(plan), "windows": clean,
            "sessionAccountVerified": verified,
            "subscriptionExpiresAt": expires,
            "subscriptionRenewsAt": renews,
            "subscriptionFromToken": from_token}


def grouped_v1(data):
    if not isinstance(data, dict):
        return None
    groups = data.get("groups")
    if not isinstance(groups, list) or not groups:
        return None
    clean_groups = []
    for index, group in enumerate(groups, 1):
        if not isinstance(group, dict):
            return None
        group_id = group.get("id")
        if not isinstance(group_id, str) or WINDOW_ID_RE.match(group_id) is None:
            return None
        buckets = group.get("buckets")
        if not isinstance(buckets, list) or not buckets:
            return None
        clean_buckets = []
        for bucket_index, bucket in enumerate(buckets, 1):
            parsed = _window(bucket, "窗口 %d" % bucket_index)
            if parsed is None:
                return None
            clean_buckets.append(parsed)
        clean_groups.append({"id": group_id, "label": _group_label(group_id, index),
                             "buckets": clean_buckets})
    return {"groups": clean_groups}


def windows_group(group_id, windows, label=None, layout="stack"):
    return {"id": group_id, "label": label, "layout": layout, "windows": [
        {**window, "kind": period_kind(window.get("durationSeconds"))} for window in windows
    ]}


def balance_payload(data):
    data = balance_v1(data)
    if data is None:
        return None
    return {"payload": {"accountAvailable": data["available"], "balances": [
        {"currency": balance["currency"], "total": balance["total"], "details": [
            {"label": "充值", "value": balance["toppedUp"]},
            {"label": "赠金", "value": balance["granted"]},
        ]} for balance in data["balances"]
    ]}}


def codex_payload(data):
    data = codex_v1(data)
    if data is None:
        return None
    notices = []
    if data["sessionAccountVerified"] is False:
        notices.append({"text": "账号未核验", "tone": "warning"})
    return {"plan": data["plan"], "payload": {
        "subscription": {"expiresAt": data["subscriptionExpiresAt"],
                         "renewsAt": data["subscriptionRenewsAt"],
                         "fromToken": data["subscriptionFromToken"]},
        "notices": notices,
        "windowGroups": [windows_group("default", data["windows"])],
    }}


def grouped_payload(data):
    data = grouped_v1(data)
    if data is None:
        return None
    return {"payload": {"windowGroups": [
        windows_group(group["id"], group["buckets"], group["label"], "columns")
        for group in data["groups"]
    ]}}


def minimax_payload(data):
    from .minimax_schema import validate_data

    data = validate_data(data)
    if data is None:
        return None
    labels = {"text": "文本", "image": "图像", "speech": "语音", "video": "视频", "other": "其他"}
    notices, windows = [], []
    weekly_rows = {}
    for group in data["groups"]:
        label = labels[group["kind"]]
        if not group["available"]:
            notices.append({"text": f"{label} · 当前套餐未包含", "tone": "muted"})
        for window in group["windows"]:
            if window["id"] != "weekly":
                continue
            fingerprint = tuple(window.values())
            if fingerprint in weekly_rows:
                weekly_rows[fingerprint]["label"] = "共享周额度 · 周"
                continue
            boost = window["boostPermille"]
            notes = [f"×{boost // 1000}.{boost % 1000:03d}".rstrip("0").rstrip(".") + " 周倍率"] if boost else []
            remaining = window["remainingPercent"]
            state = window["limitState"]
            row = {**window, "id": group["id"], "kind": "weekly", "label": f"{label} · 周",
                   "durationSeconds": window["durationSeconds"] or 604_800,
                   "remainingPercent": 0 if state == "exhausted" else remaining,
                   "countUnit": "额度单位", "showDuration": False, "notes": notes}
            weekly_rows[fingerprint] = row
            windows.append(row)
    return {"payload": {"notices": notices, "windowGroups": [
        {"id": "default", "layout": "stack", "windows": windows}
    ] if windows else []}}
