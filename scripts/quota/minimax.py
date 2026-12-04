"""MiniMax Token Plan quota collection for the CN and global hosts."""

import hashlib
import math
import os
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Optional, Tuple
from urllib.parse import urlsplit

from . import cache, deepseek, http_client, minimax_auth, minimax_schema

URLS = {
    "cn": "https://www.minimax.cn/v1/token_plan/remains",
    "global": "https://www.minimax.io/v1/token_plan/remains",
}
OAUTH_URLS = {
    "cn": "https://www.minimaxi.com/v1/api/openplatform/coding_plan/remains",
    "global": "https://platform.minimax.io/v1/api/openplatform/coding_plan/remains",
}
HOSTS = {
    "www.minimax.cn": "cn", "api.minimax.cn": "cn",
    "www.minimaxi.com": "cn", "api.minimaxi.com": "cn",
    "www.minimax.io": "global", "api.minimax.io": "global",
}
KEY_NAMES = ("MINIMAX_CODING_API_KEY", "MINIMAX_TOKEN_PLAN_API_KEY")
FALLBACK_KEY = "MINIMAX_API_KEY"
PROFILE_RE = re.compile(r"^[0-9a-f]{16}$")
KEY_BODY_RE = re.compile(r"^[A-Za-z0-9_-]{4,}$")
PLACEHOLDERS = (
    "placeholder", "your_key", "your-key", "yourkey", "replace",
    "changeme", "change_me", "example", "dummy", "todo", "xxx",
)
MIN_MS = 946684800000  # 2000-01-01; rejects 1970 placeholders
MAX_MS = 253402300799000  # 9999-12-31 23:59:59
MAX_COUNT = 9007199254740991
MAX_DELAY_MS = 10 * 366 * 24 * 60 * 60 * 1000


class MinimaxError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass
class Credential:
    key: str = field(repr=False)
    region: str
    source: str
    profile: str
    auth_kind: str = "api_key"
    expires_at_ms: Optional[int] = None


def profile_digest(region: str, key: str, auth_kind: str = "api_key",
                   identity: str = "") -> str:
    material = "\0".join((auth_kind, region, key, identity)).encode("utf-8")
    return hashlib.sha256(material).hexdigest()[:16]


def meta_profile(meta: Any):
    node = meta.get("minimax") if isinstance(meta, dict) else None
    if not isinstance(node, dict):
        return None
    profile = node.get("profile") or node.get("fingerprint")
    digest = node.get("snapshotDigest")
    if not isinstance(profile, str) or PROFILE_RE.match(profile) is None:
        return None
    if not isinstance(digest, str) or PROFILE_RE.match(digest) is None:
        return None
    return profile, digest


def _valid_key(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    text = value.strip()
    if len(text) < 10 or len(text) > 512 or not text.startswith("sk-cp-"):
        return False
    if any(char in text for char in "$%{}<> \t\r\n"):
        return False
    if KEY_BODY_RE.match(text[6:]) is None:
        return False
    lowered = text.lower()
    return not any(word in lowered for word in PLACEHOLDERS)


def _refs(home: Optional[Path]) -> Dict[str, str]:
    path = (Path(home) if home is not None else Path.home()) / ".dsh" / ".credentials.yaml"
    try:
        return deepseek.read_refs(path)
    except Exception:
        return {}


def _pick(env: Dict[str, str], refs: Dict[str, str], name: str):
    value = env.get(name)
    if isinstance(value, str) and value.strip():
        return value, "environment"
    value = refs.get(name)
    if isinstance(value, str) and value.strip():
        return value, "dsh"
    return None, None


def _host_region(value: Any) -> Optional[str]:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if "://" not in text:
        text = "https://" + text
    try:
        parsed = urlsplit(text)
    except ValueError:
        return None
    if parsed.scheme.lower() != "https" or parsed.username or parsed.password:
        return None
    if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
        return None
    try:
        port = parsed.port
    except ValueError:
        return None
    if port not in (None, 443):
        return None
    return HOSTS.get((parsed.hostname or "").lower())


def select_credential(home: Optional[Path] = None,
                      env: Optional[Dict[str, str]] = None,
                      now: Optional[Any] = None):
    env = dict(os.environ if env is None else env)
    refs = _refs(home)
    value, source = (None, None)
    for name in KEY_NAMES:
        candidate = env.get(name)
        if isinstance(candidate, str) and candidate.strip():
            value, source = candidate, "environment"
            break
    if value is None:
        for name in KEY_NAMES:
            candidate = refs.get(name)
            if isinstance(candidate, str) and candidate.strip():
                value, source = candidate, "dsh"
                break
    if value is None:
        value, source = _pick(env, refs, FALLBACK_KEY)
    if value is None:
        oauth, error = minimax_auth.select_credential(
            home, env, now_ms=now if now is not None else cache.utcnow())
        if error is not None:
            return None, error
        assert oauth is not None
        return Credential(
            oauth.access_token, oauth.region, "oauth",
            profile_digest(oauth.region, oauth.access_token, "oauth", oauth.identity),
            "oauth", oauth.expires_at_ms), None
    if not _valid_key(value):
        return None, "unsupported_auth"

    raw_region = env.get("MINIMAX_REGION")
    region = None
    if raw_region is not None:
        if not isinstance(raw_region, str):
            return None, "non_official_config"
        raw_region = raw_region.strip().lower()
        if raw_region:
            if raw_region not in URLS:
                return None, "non_official_config"
            region = raw_region
    raw_host = env.get("MINIMAX_API_HOST")
    host_region = None
    if raw_host is not None:
        if not isinstance(raw_host, str):
            return None, "non_official_config"
        if raw_host.strip():
            host_region = _host_region(raw_host)
            if host_region is None:
                return None, "non_official_config"
    if region is not None and host_region is not None and region != host_region:
        return None, "non_official_config"
    region = region or host_region
    if region is None:
        return None, "non_official_config"
    text = value.strip()
    return Credential(text, region, source or "environment",
                      profile_digest(region, text), "api_key"), None


def _now_ms(value: Any = None) -> int:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return int(value.timestamp() * 1000)
    if isinstance(value, bool) or value is None:
        return int(time.time() * 1000)
    if isinstance(value, (int, float)):
        return int(value)
    return int(time.time() * 1000)


def _finite(value: Any) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        number = float(value)
    except (OverflowError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _percent(value: Any) -> Optional[float]:
    number = _finite(value)
    if number is None or not 0 <= number <= 100:
        return None
    return int(number) if number == int(number) else round(number, 2)


def _count(value: Any) -> Optional[int]:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    if value < 0 or value > MAX_COUNT:
        return None
    return value


def _millis(value: Any) -> Optional[int]:
    number = _finite(value)
    if number is None or number != int(number):
        return None
    ms = int(number)
    return ms if MIN_MS <= ms <= MAX_MS else None


def _delay(value: Any) -> Optional[int]:
    number = _finite(value)
    if number is None or number < 0 or number != int(number) or number > MAX_DELAY_MS:
        return None
    return int(number)


def _status(value: Any) -> str:
    if type(value) is not int:
        return "unknown"
    return {1: "limited", 2: "exhausted", 3: "unlimited"}.get(value, "unknown")


def _kind(name: Any) -> str:
    text = name.lower() if isinstance(name, str) else ""
    if any(word in text for word in ("video", "hailuo", "t2v", "i2v")):
        return "video"
    if any(word in text for word in ("image", "vision", "vl-", "-vl")):
        return "image"
    if any(word in text for word in ("speech", "audio", "tts", "voice")):
        return "speech"
    if any(word in text for word in ("text", "chat", "language", "llm", "minimax-m", "abab")):
        return "text"
    return "other"


def _sample(value: Any) -> Optional[datetime]:
    if isinstance(value, datetime):
        moment = value
    elif isinstance(value, str):
        moment = cache.parse_time(value)
    else:
        moment = None
    if moment is None:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def _rfc(ms: int) -> Optional[str]:
    try:
        return cache.rfc3339(datetime.fromtimestamp(ms / 1000.0, timezone.utc))
    except (OverflowError, OSError, ValueError):
        return None


def _reset(raw: Any, end: Any, remain: Any, sample: Optional[datetime]) -> Optional[str]:
    absolute = _millis(raw)
    if absolute is not None:
        return _rfc(absolute)
    delay = _delay(end)
    if delay is not None and sample is not None:
        try:
            return cache.rfc3339(sample + timedelta(milliseconds=delay))
        except (OverflowError, ValueError):
            return None
    return None


def _duration(start: Any, end: Any, weekly: bool) -> Optional[int]:
    first, last = _millis(start), _millis(end)
    if first is not None and last is not None and last > first:
        seconds = (last - first) // 1000
        if seconds > 0:
            return seconds
    return 604800 if weekly else None


def _counts(percent: Optional[float], total: Any, usage: Any):
    total_n, usage_n = _count(total), _count(usage)
    if total_n is None or usage_n is None or total_n <= 0 or usage_n > total_n:
        return percent, None
    old = usage_n / total_n * 100.0
    new = (total_n - usage_n) / total_n * 100.0
    if percent is None:
        return round(old, 2), (usage_n, total_n)
    old_ok, new_ok = abs(old - percent) <= 1, abs(new - percent) <= 1
    if old_ok and new_ok:
        if usage_n == total_n - usage_n:
            return percent, (usage_n, total_n)
        return percent, None
    if old_ok:
        return percent, (usage_n, total_n)
    if new_ok:
        return percent, (total_n - usage_n, total_n)
    return percent, None


def _window(raw: dict, weekly: bool, sample: Optional[datetime], state: str) -> Optional[dict]:
    if weekly:
        percent = _percent(raw.get("current_weekly_remaining_percent"))
        reset = _reset(raw.get("weekly_end_time"), raw.get("weekly_remains_time"),
                       raw.get("weekly_remains_time"), sample)
        duration = _duration(raw.get("weekly_start_time"), raw.get("weekly_end_time"), True)
        boost = raw.get("weekly_boost_permille")
        if boost is not None and (isinstance(boost, bool) or not isinstance(boost, int) or boost <= 0):
            boost = None
        counts = _counts(percent, raw.get("current_weekly_total_count"),
                         raw.get("current_weekly_usage_count"))
        percent, pair = counts
    else:
        percent = _percent(raw.get("current_interval_remaining_percent"))
        reset = _reset(raw.get("end_time"), raw.get("remains_time"), raw.get("remains_time"), sample)
        duration = _duration(raw.get("start_time"), raw.get("end_time"), False)
        boost = None
        counts = _counts(percent, raw.get("current_interval_total_count"),
                         raw.get("current_interval_usage_count"))
        percent, pair = counts
    if state == "unlimited":
        percent, pair, reset = None, None, None
    elif state == "exhausted" and percent is None:
        percent = 0
    if not any((percent is not None, pair is not None, reset is not None,
                duration is not None, boost is not None, state != "unknown")):
        return None
    return {"id": "weekly" if weekly else "interval",
            "durationSeconds": duration, "remainingPercent": percent,
            "remainingCount": pair[0] if pair else None,
            "totalCount": pair[1] if pair else None,
            "resetsAt": reset, "limitState": state,
            "boostPermille": boost}


def _has_window(raw: dict, weekly: bool) -> bool:
    keys = (("current_weekly_remaining_percent", "weekly_start_time",
             "weekly_end_time", "weekly_remains_time", "current_weekly_total_count",
             "current_weekly_usage_count", "current_weekly_status",
             "weekly_boost_permille") if weekly else
            ("current_interval_remaining_percent", "start_time", "end_time",
             "remains_time", "current_interval_total_count",
             "current_interval_usage_count", "current_interval_status"))
    return any(key in raw for key in keys)


def parse_usage(payload: Any, sampled_at: Any) -> dict:
    if not isinstance(payload, dict):
        raise MinimaxError("invalid_response")
    base = payload.get("base_resp")
    if base is not None:
        if not isinstance(base, dict) or type(base.get("status_code")) is not int:
            raise MinimaxError("invalid_response")
        code = base["status_code"]
        if code == 1004:
            raise MinimaxError("auth_failed")
        if code != 0:
            raise MinimaxError("upstream")
    entries = payload.get("model_remains")
    if not isinstance(entries, list) or not entries:
        raise MinimaxError("invalid_response")
    sample = _sample(sampled_at)
    groups = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        status_interval = _status(entry.get("current_interval_status"))
        status_weekly = _status(entry.get("current_weekly_status"))
        total_interval = _count(entry.get("current_interval_total_count"))
        total_weekly = _count(entry.get("current_weekly_total_count"))
        if (status_interval == "unlimited" and status_weekly == "unlimited"
                and total_interval == 0 and total_weekly == 0):
            groups.append({"id": "group-%d" % (len(groups) + 1),
                           "kind": _kind(entry.get("model_name")),
                           "available": False, "windows": []})
            continue
        windows = []
        for weekly in (False, True):
            if not _has_window(entry, weekly):
                continue
            window = _window(entry, weekly, sample,
                             status_weekly if weekly else status_interval)
            if window is not None:
                windows.append(window)
        if windows:
            groups.append({"id": "group-%d" % (len(groups) + 1),
                           "kind": _kind(entry.get("model_name")),
                           "available": True, "windows": windows})
        if len(groups) > minimax_schema.MAX_GROUPS:
            raise MinimaxError("invalid_response")
    data = {"groups": groups}
    if minimax_schema.validate_data(data) is None:
        raise MinimaxError("invalid_response")
    return data


def collect(home: Optional[Path] = None, env: Optional[Dict[str, str]] = None,
            transport: Optional[http_client.Transport] = None,
            now: Optional[Any] = None,
            credential: Optional[Credential] = None,
            selection: Optional[Tuple[Optional[Credential], Optional[str]]] = None) -> cache.Outcome:
    env = dict(os.environ if env is None else env)
    if selection is not None:
        credential, error = selection
    elif credential is None:
        credential, error = select_credential(home, env, now=now)
    else:
        error = None
    if error is not None:
        status = "unavailable" if error in (
            "missing_credentials", "unsupported_auth", "non_official_config") else "error"
        return cache.Outcome(status=status, error_code=error)
    assert credential is not None
    if credential.expires_at_ms is not None and _now_ms(now) >= credential.expires_at_ms:
        return cache.Outcome(status="error", error_code="auth_failed")
    headers = {"Authorization": "Bearer " + credential.key, "Accept": "application/json"}
    url = (OAUTH_URLS if credential.auth_kind == "oauth" else URLS)[credential.region]
    try:
        payload = http_client.get_json(url, headers,
                                       transport=transport, tag="minimax")
    except http_client.HttpError as error:
        code = "auth_failed" if error.status == 403 else error.code
        if code not in cache.ERROR_CODES:
            code = "upstream"
        return cache.Outcome(status="error", error_code=code)
    except Exception:
        return cache.Outcome(status="error", error_code="runner_failed")
    moment = now if isinstance(now, datetime) else cache.utcnow()
    try:
        data = parse_usage(payload, moment)
    except MinimaxError as error:
        return cache.Outcome(status="error", error_code=error.code)
    return cache.Outcome(status="fresh", source="minimaxTokenPlan",
                        sampled_at=cache.rfc3339(moment), data=data)
