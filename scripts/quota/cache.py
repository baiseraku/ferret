"""Snapshot v1 validation, cache timing/merge and atomic persistence."""

import hashlib
import json
import math
import os
import re
import tempfile
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Dict, Optional

from . import minimax_schema

SCHEMA_VERSION = 1
CARD_IDS = ("deepseek", "codex", "agy", "minimax")
TTL_SECONDS = {"deepseek": 900, "codex": 300, "agy": 300, "minimax": 300}
STATUSES = ("fresh", "stale", "error", "unavailable")
SOURCES = {
    "deepseek": ("deepseekOfficial",),
    "codex": ("codexUsage", "codexSession"),
    "agy": ("agyUsage",),
    "minimax": ("minimaxTokenPlan",),
}
CREDENTIAL_SOURCES = ("dsh", "environment", "localConfig", "magpie")
ERROR_CODES = (
    "missing_credentials", "unsupported_auth", "non_official_config",
    "missing_cli", "auth_failed", "timeout", "network", "rate_limited",
    "upstream", "invalid_response", "local_read", "runner_failed",
)
KNOWN_PLANS = ("free", "plus", "pro", "team", "business", "enterprise", "edu")
CACHE_DIR = ("Library", "Application Support", "Ferret")
CACHE_NAME = "quota-cache.json"
WINDOW_ID_RE = re.compile(r"^[a-z0-9_-]{1,32}$")
PROFILE_RE = re.compile(r"^[0-9a-f]{16}$")
UTC_SECONDS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


@dataclass
class Outcome:
    """Collector result before cache merge. ``credential_mtime`` is internal."""

    status: str
    source: Optional[str] = None
    credential_source: Optional[str] = None
    sampled_at: Optional[str] = None
    error_code: Optional[str] = None
    data: Optional[dict] = None
    credential_mtime: Optional[float] = None


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def rfc3339(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_time(value: Any) -> Optional[datetime]:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    try:
        return parsed.astimezone(timezone.utc)
    except (ValueError, OverflowError, OSError):
        return None


def default_cache_path(home: Optional[Path] = None) -> Path:
    base = Path(home) if home is not None else Path.home()
    return base.joinpath(*CACHE_DIR, CACHE_NAME)


def subscription_time(value: Any) -> Optional[str]:
    if not isinstance(value, str) or UTC_SECONDS_RE.match(value) is None:
        return None
    parsed = parse_time(value)
    return value if parsed is not None and rfc3339(parsed) == value else None


def known_plan(value: Any) -> Optional[str]:
    if not isinstance(value, str):
        return None
    plan = value.strip().lower()
    return plan if plan in KNOWN_PLANS else None


def duration_label(seconds: Any, fallback: str) -> str:
    if isinstance(seconds, bool) or not isinstance(seconds, int) or seconds <= 0:
        return fallback
    if seconds == 18000:
        return "5 小时"
    if seconds == 604800:
        return "周"
    if seconds % 86400 == 0:
        return "%d 天" % (seconds // 86400)
    if seconds % 3600 == 0:
        return "%d 小时" % (seconds // 3600)
    if seconds % 60 == 0:
        return "%d 分钟" % (seconds // 60)
    return "%d 秒" % seconds


def _finite(value: Any) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        number = float(value)
    except (OverflowError, ValueError):
        return None
    return number if math.isfinite(number) else None


def remaining_percent(used_percent: Any) -> Optional[float]:
    used = _finite(used_percent)
    if used is None:
        return None
    value = round(min(100.0, max(0.0, 100.0 - used)), 2)
    return int(value) if value == int(value) else value


def fraction_percent(fraction: Any) -> Optional[float]:
    value = _finite(fraction)
    if value is None:
        return None
    percent = round(min(1.0, max(0.0, value)) * 100.0, 2)
    return int(percent) if percent == int(percent) else percent


def empty_card(card_id: str) -> dict:
    return {
        "id": card_id,
        "status": "unavailable",
        "source": None,
        "credentialSource": None,
        "sampledAt": None,
        "checkedAt": None,
        "errorCode": None,
        "data": None,
    }


def _amount(value: Any) -> Optional[str]:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        if isinstance(value, float) and not math.isfinite(value):
            return None
        text = str(value)
    elif isinstance(value, str):
        text = value.strip()
    else:
        return None
    if not text or len(text) > 64:
        return None
    try:
        amount = Decimal(text)
    except (InvalidOperation, ValueError):
        return None
    if not amount.is_finite():
        return None
    return str(amount)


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


def _validate_data(card_id: str, data: Any) -> Optional[dict]:
    if not isinstance(data, dict):
        return None
    if card_id == "deepseek":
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
            values = [_amount(item.get(name)) for name in ("total", "toppedUp", "granted")]
            if any(value is None for value in values):
                return None
            clean.append({
                "currency": item["currency"],
                "total": values[0], "toppedUp": values[1], "granted": values[2],
            })
        if available and not clean:
            return None
        return {"available": available, "balances": clean}
    if card_id == "codex":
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
    if card_id == "minimax":
        return minimax_schema.validate_data(data)
    if card_id == "agy":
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
    return None


def validate_card(card: Any) -> Optional[dict]:
    if not isinstance(card, dict):
        return None
    card_id = card.get("id")
    if card_id not in CARD_IDS:
        return None
    status = card.get("status")
    if status not in STATUSES:
        return None
    source = card.get("source")
    if source is not None and source not in SOURCES[card_id]:
        return None
    credential = card.get("credentialSource")
    if credential is not None and (card_id != "deepseek" or credential not in CREDENTIAL_SOURCES):
        return None
    error = card.get("errorCode")
    if error is not None and error not in ERROR_CODES:
        return None
    sampled = parse_time(card.get("sampledAt"))
    if card.get("sampledAt") is not None and sampled is None:
        return None
    checked = parse_time(card.get("checkedAt"))
    if card.get("checkedAt") is not None and checked is None:
        return None
    raw_data = card.get("data")
    if status in ("fresh", "stale"):
        if raw_data is None or source is None:
            return None
    if status in ("error", "unavailable") and raw_data is not None:
        return None
    data = _validate_data(card_id, raw_data) if raw_data is not None else None
    if raw_data is not None and data is None:
        return None
    if data is not None and sampled is None:
        return None
    return {
        "id": card_id,
        "status": status,
        "source": source,
        "credentialSource": credential,
        "sampledAt": rfc3339(sampled) if sampled is not None else None,
        "checkedAt": rfc3339(checked) if checked is not None else None,
        "errorCode": error,
        "data": data,
    }


def validate_snapshot(snapshot: Any) -> Optional[dict]:
    if not isinstance(snapshot, dict):
        return None
    version = snapshot.get("schemaVersion")
    if type(version) is not int or version != SCHEMA_VERSION:
        return None
    generated = parse_time(snapshot.get("generatedAt"))
    if generated is None:
        return None
    cards = snapshot.get("cards")
    if not isinstance(cards, list):
        return None
    valid: Dict[str, dict] = {}
    for card in cards:
        clean = validate_card(card)
        if clean is not None and clean["id"] not in valid:
            valid[clean["id"]] = clean
    return {
        "schemaVersion": SCHEMA_VERSION,
        "generatedAt": rfc3339(generated),
        "cards": [valid.get(card_id) or empty_card(card_id) for card_id in CARD_IDS],
    }


def load_snapshot_bytes(raw: bytes) -> Optional[dict]:
    try:
        parsed = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        return None
    return validate_snapshot(parsed)


def load_snapshot(path: Any) -> Optional[dict]:
    try:
        raw = Path(path).expanduser().read_bytes()
    except OSError:
        return None
    return load_snapshot_bytes(raw)


def meta_path(path: Any) -> Path:
    target = Path(path).expanduser()
    return target.with_name(target.stem + ".meta.json")


def load_meta(path: Any) -> Optional[dict]:
    try:
        data = json.loads(meta_path(path).read_bytes())
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    codex = data.get("codex")
    if not isinstance(codex, dict):
        return None
    profile = codex.get("fingerprint")
    digest = codex.get("snapshotDigest")
    if not isinstance(profile, str) or PROFILE_RE.match(profile) is None:
        return None
    if not isinstance(digest, str) or PROFILE_RE.match(digest) is None:
        return None
    return data


def digest_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:16]


def snapshot_digest(path: Any) -> Optional[str]:
    try:
        return digest_bytes(Path(path).expanduser().read_bytes())
    except OSError:
        return None


def write_meta(path: Any, meta: dict) -> None:
    data = (json.dumps(meta, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
    write_bytes(meta_path(path), data)


def serialize(snapshot: dict) -> bytes:
    text = json.dumps(snapshot, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return (text + "\n").encode("utf-8")


def write_bytes(path: Any, data: bytes) -> None:
    target = Path(path).expanduser()
    parent = target.parent
    parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=".quota-", suffix=".tmp", dir=str(parent))
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "wb") as handle:
            descriptor = -1
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, str(target))
    finally:
        if descriptor >= 0:
            os.close(descriptor)
        try:
            os.unlink(temporary)
        except OSError:
            pass


def write_snapshot(path: Any, snapshot: dict) -> bytes:
    data = serialize(snapshot)
    write_bytes(path, data)
    return data


def _anchor(card: dict) -> Optional[datetime]:
    key = "sampledAt" if card.get("status") == "fresh" else "checkedAt"
    return parse_time(card.get(key))


def is_cache_valid(card: Any, now: datetime, force: bool = False) -> bool:
    if force or not isinstance(card, dict):
        return False
    card_id = card.get("id")
    ttl = TTL_SECONDS.get(card_id)
    if ttl is None or card.get("status") not in STATUSES:
        return False
    anchor = _anchor(card)
    if anchor is None:
        return False
    return now < anchor + timedelta(seconds=ttl)


def _same_credential(card: dict, outcome: Outcome) -> bool:
    if card["id"] != "deepseek":
        return True
    old = card.get("credentialSource")
    new = outcome.credential_source
    if new is None:
        return True
    if old is None:
        return False
    return old == new


def _profile_unchanged(card: dict, outcome: Outcome) -> bool:
    if outcome.credential_mtime is None:
        return True
    sampled = parse_time(card.get("sampledAt"))
    if sampled is None:
        return False
    changed = datetime.fromtimestamp(outcome.credential_mtime, timezone.utc)
    return changed <= sampled


def merge_outcome(card_id: str, cached: Optional[dict], outcome: Outcome,
                  now: datetime) -> dict:
    checked = rfc3339(now)
    if outcome.status == "fresh" and outcome.data is not None:
        return {
            "id": card_id,
            "status": "fresh",
            "source": outcome.source,
            "credentialSource": outcome.credential_source if card_id == "deepseek" else None,
            "sampledAt": outcome.sampled_at or checked,
            "checkedAt": checked,
            "errorCode": None,
            "data": outcome.data,
        }
    if outcome.status == "stale" and outcome.data is not None:
        return {
            "id": card_id,
            "status": "stale",
            "source": outcome.source,
            "credentialSource": outcome.credential_source if card_id == "deepseek" else None,
            "sampledAt": outcome.sampled_at or checked,
            "checkedAt": checked,
            "errorCode": outcome.error_code,
            "data": outcome.data,
        }
    if (outcome.status == "error" and cached is not None
            and cached.get("data") is not None and cached.get("status") in ("fresh", "stale")
            and _same_credential(cached, outcome) and _profile_unchanged(cached, outcome)):
        return {
            "id": card_id,
            "status": "stale",
            "source": cached.get("source"),
            "credentialSource": cached.get("credentialSource"),
            "sampledAt": cached.get("sampledAt"),
            "checkedAt": checked,
            "errorCode": outcome.error_code or cached.get("errorCode"),
            "data": cached.get("data"),
        }
    return {
        "id": card_id,
        "status": outcome.status if outcome.status in ("error", "unavailable") else "error",
        "source": None,
        "credentialSource": outcome.credential_source if card_id == "deepseek" else None,
        "sampledAt": None,
        "checkedAt": checked,
        "errorCode": outcome.error_code or ("invalid_response" if outcome.status == "fresh" else None),
        "data": None,
    }
