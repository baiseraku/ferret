"""The quota v2 wire format and its field allowlist."""

import math
import re

ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
TEXT = re.compile(r"[A-Za-z0-9\u3400-\u9fff ＋（）·×+()./%：:,_-]{1,120}")
TOKEN = re.compile(r"(?:\b(?:sk[-_]|eyJ|Bearer\b)|[A-Za-z0-9_-]{25}|://)", re.I)
AMOUNT = re.compile(r"[0-9]{1,38}(?:\.[0-9]{1,38})?")
CURRENCY = re.compile(r"[A-Z]{3}")
KINDS = ("5h", "daily", "weekly", "monthly", "custom")
LIMITS = ("limited", "exhausted", "unlimited", "unknown")
MAX_COUNT = 9_007_199_254_740_991


def identifier(raw):
    return raw if isinstance(raw, str) and ID.fullmatch(raw) and not TOKEN.search(raw) else None


def display_text(raw):
    return raw if isinstance(raw, str) and TEXT.fullmatch(raw) and raw.strip() and not TOKEN.search(raw) else None


def amount(raw):
    return raw if isinstance(raw, str) and len(raw) <= 38 and AMOUNT.fullmatch(raw) else None


def period_kind(duration):
    return {18_000: "5h", 86_400: "daily", 604_800: "weekly",
            2_592_000: "monthly"}.get(duration, "custom")


def _items(raw, convert, *, key=None):
    if not isinstance(raw, list) or len(raw) > 64:
        raise ValueError("invalid array")
    items = [convert(item) for item in raw]
    if key and len({item[key] for item in items}) != len(items):
        raise ValueError("duplicate identifier")
    return items


def _object(raw):
    if not isinstance(raw, dict):
        raise ValueError("invalid object")
    return raw


def _required(raw, convert):
    value = convert(raw)
    if value is None:
        raise ValueError("invalid field")
    return value


def _balance(raw):
    raw = _object(raw)

    def detail(item):
        item = _object(item)
        return {"label": _required(item.get("label"), display_text),
                "value": _required(item.get("value"), amount)}

    currency = _required(raw.get("currency"),
                         lambda value: value if isinstance(value, str) and CURRENCY.fullmatch(value) else None)
    return {"currency": currency, "total": _required(raw.get("total"), amount),
            "details": _items(raw.get("details", []), detail)}


def _notice(raw):
    raw = _object(raw)
    tone = raw.get("tone", "normal")
    if tone not in ("muted", "warning", "normal"):
        raise ValueError("invalid notice tone")
    return {"text": _required(raw.get("text"), display_text), "tone": tone}


def _window(raw):
    from .cache import subscription_time

    raw = _object(raw)
    duration = raw.get("durationSeconds")
    if duration is not None and (type(duration) is not int or not 0 < duration <= MAX_COUNT):
        raise ValueError("invalid duration")
    percent = raw.get("remainingPercent")
    if percent is not None and (type(percent) not in (float, int)
                                or not 0 <= percent <= 100 or not math.isfinite(percent)):
        raise ValueError("invalid percent")
    counts = (raw.get("remainingCount"), raw.get("totalCount"))
    if counts != (None, None) and (any(type(value) is not int for value in counts)
                                  or not 0 <= counts[0] <= counts[1] <= MAX_COUNT or counts[1] == 0):
        raise ValueError("invalid counts")
    kind = raw.get("kind", period_kind(duration))
    state = raw.get("limitState", "limited")
    if kind not in KINDS or state not in LIMITS:
        raise ValueError("invalid window kind or limit state")
    reset = raw.get("resetsAt")
    if reset is not None:
        reset = _required(reset, subscription_time)
    return {
        "id": _required(raw.get("id"), identifier), "kind": kind,
        "label": display_text(raw.get("label")), "durationSeconds": duration,
        "remainingPercent": percent, "resetsAt": reset, "limitState": state,
        "remainingCount": counts[0], "totalCount": counts[1],
        "countUnit": display_text(raw.get("countUnit")),
        "statusText": display_text(raw.get("statusText")),
        "notes": _items(raw.get("notes", []), lambda note: _required(note, display_text)),
        "showDuration": raw.get("showDuration") is not False,
    }


def _group(raw):
    raw = _object(raw)
    layout = raw.get("layout", "stack")
    if layout not in ("columns", "stack"):
        raise ValueError("invalid layout")
    return {"id": _required(raw.get("id"), identifier), "label": display_text(raw.get("label")),
            "layout": layout, "windows": _items(raw.get("windows", []), _window, key="id")}


def _subscription(raw):
    from .cache import subscription_time

    raw = _object(raw)
    result = {}
    for field in ("expiresAt", "renewsAt"):
        value = raw.get(field)
        if value is not None:
            result[field] = _required(value, subscription_time)
    flag = raw.get("fromToken")
    if flag is not None and type(flag) is not bool:
        raise ValueError("invalid subscription flag")
    if result:
        result["fromToken"] = flag
    return result or None


def validate_payload(raw):
    try:
        raw = _object(raw)
        available = raw.get("accountAvailable")
        if available is not None and type(available) is not bool:
            return None
        return {
            "accountAvailable": available,
            "balances": _items(raw.get("balances", []), _balance),
            "subscription": _subscription(raw["subscription"]) if raw.get("subscription") is not None else None,
            "notices": _items(raw.get("notices", []), _notice),
            "windowGroups": _items(raw.get("windowGroups", []), _group, key="id"),
        }
    except ValueError:
        return None


def error_text(code):
    return {
        "missing_credentials": "未配置凭据", "unsupported_auth": "登录方式不受支持",
        "non_official_config": "需要官方配置", "missing_cli": "未找到所需工具",
        "auth_failed": "凭据验证失败", "timeout": "读取超时", "network": "网络暂不可用",
        "rate_limited": "查询过于频繁", "upstream": "暂时无法读取额度",
        "invalid_response": "暂时无法读取额度",
    }.get(code, "读取额度失败")
