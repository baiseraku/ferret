"""Quota snapshot validation, cache timing and atomic persistence."""

import hashlib
import json
import math
import os
import re
import tempfile
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Optional

from . import model

SCHEMA_VERSION = 2
STATUSES = ("fresh", "stale", "error", "unavailable")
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
    payload: Optional[dict] = None
    plan: Optional[str] = None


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
    if seconds % 2_592_000 == 0:
        months = seconds // 2_592_000
        return "月" if months == 1 else f"{months} 个月"
    if seconds % 604800 == 0:
        weeks = seconds // 604800
        return "周" if weeks == 1 else f"{weeks} 周"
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
    return {key: entry for key, entry in data.items()
            if model.identifier(key) and isinstance(entry, dict)
            and isinstance(entry.get("snapshotDigest"), str)
            and PROFILE_RE.fullmatch(entry["snapshotDigest"])}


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
    clean = validate_snapshot(snapshot)
    if clean is None:
        raise ValueError("invalid quota snapshot")
    data = serialize(clean)
    write_bytes(path, data)
    return data


def _anchor(card: dict) -> Optional[datetime]:
    key = "sampledAt" if card.get("status") == "fresh" else "checkedAt"
    return parse_time(card.get(key))


def is_cache_valid(card: Any, now: datetime, force: bool = False, *, ttl: int = 300) -> bool:
    if force or not isinstance(card, dict):
        return False
    if card.get("status") not in STATUSES:
        return False
    anchor = _anchor(card)
    if anchor is None:
        return False
    return now < anchor + timedelta(seconds=ttl)


def _profile_unchanged(card: dict, outcome: Outcome) -> bool:
    if outcome.credential_mtime is None:
        return True
    sampled = parse_time(card.get("sampledAt"))
    if sampled is None:
        return False
    changed = datetime.fromtimestamp(outcome.credential_mtime, timezone.utc)
    return changed <= sampled




def empty_card(adapter):
    return {
        "id": adapter.quota_id, "agentId": adapter.agent.id, "title": adapter.quota_title,
        "requireLiveVerification": adapter.require_live_verification,
        "emptyMessage": adapter.empty_message, "status": "unavailable",
        "source": None, "plan": None, "credentialSource": None, "sampledAt": None,
        "checkedAt": None, "errorCode": None, "errorMessage": None, "payload": None,
    }


def validate_card(card, adapter, *, legacy=False):
    if not isinstance(card, dict) or card.get("id") != adapter.quota_id:
        return None
    status = card.get("status")
    source = card.get("source")
    credential = card.get("credentialSource")
    error = card.get("errorCode")
    if status not in STATUSES:
        return None
    if any(value is not None and model.identifier(value) is None
           for value in (source, credential, error)):
        return None
    if legacy:
        if (source is not None and source not in adapter.legacy_quota_sources
                or credential is not None and credential not in adapter.legacy_credential_sources
                or error is not None and error not in ERROR_CODES):
            return None
        raw_data = card.get("data")
        card = {**card, "payload": None, "plan": None}
        if raw_data is not None:
            normalized = adapter.convert_legacy_quota(raw_data, source, error)
            if normalized is None:
                return None
            card = {**card, **normalized}
    elif card.get("agentId") != adapter.agent.id:
        return None
    sampled = parse_time(card.get("sampledAt"))
    checked = parse_time(card.get("checkedAt"))
    if any(card.get(key) is not None and value is None
           for key, value in (("sampledAt", sampled), ("checkedAt", checked))):
        return None
    raw = card.get("payload")
    payload = model.validate_payload(adapter.decorate_payload(raw, source, error)) if raw is not None else None
    if status in ("fresh", "stale"):
        if payload is None or sampled is None or source is None:
            return None
    elif raw is not None:
        return None
    clean = empty_card(adapter)
    clean.update(status=status, source=source, credentialSource=credential,
                 plan=model.display_text(card.get("plan")),
                 sampledAt=rfc3339(sampled) if sampled else None,
                 checkedAt=rfc3339(checked) if checked else None,
                 errorCode=error, errorMessage=adapter.error_message(error), payload=payload)
    clean.update(adapter.quota_presentation(source, error))
    return clean


def quota_adapters(home=None, env=None):
    from remote_mcp.agents.registry import quota_adapters as registered

    return registered(Path(home) if home is not None else Path.home(), env if env is not None else {})


def validate_snapshot(snapshot, adapters=None):
    if not isinstance(snapshot, dict):
        return None
    version = snapshot.get("schemaVersion")
    generated = parse_time(snapshot.get("generatedAt"))
    cards = snapshot.get("cards")
    if type(version) is not int or version not in (1, SCHEMA_VERSION) or generated is None or not isinstance(cards, list):
        return None
    if adapters is None:
        adapters = quota_adapters()
    valid = {}
    for card in cards:
        card_id = card.get("id") if isinstance(card, dict) else None
        adapter = adapters.get(card_id) if isinstance(card_id, str) else None
        if adapter is not None and card_id not in valid:
            clean = validate_card(card, adapter, legacy=version == 1)
            if clean is not None:
                valid[card_id] = clean
    return {
        "schemaVersion": SCHEMA_VERSION, "generatedAt": rfc3339(generated),
        "cards": [valid.get(key) or empty_card(adapter) for key, adapter in adapters.items()],
    }


def load_snapshot_bytes(raw, adapters=None):
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None
    return validate_snapshot(parsed, adapters)


def load_snapshot(path):
    try:
        return load_snapshot_bytes(Path(path).expanduser().read_bytes())
    except OSError:
        return None


def merge_outcome(adapter, cached, outcome, now):
    checked = rfc3339(now)
    card = {**empty_card(adapter), "checkedAt": checked, "errorCode": outcome.error_code,
            "credentialSource": outcome.credential_source}
    if outcome.status in ("fresh", "stale"):
        card.update(status=outcome.status, source=outcome.source, plan=outcome.plan,
                    sampledAt=outcome.sampled_at or checked, payload=outcome.payload)
        if outcome.status == "fresh":
            card["errorCode"] = None
        clean = validate_card(card, adapter)
        if clean is not None:
            return clean
        outcome = Outcome(status="error", error_code="invalid_response")
        card["errorCode"] = outcome.error_code
    if (outcome.status == "error" and cached is not None and cached.get("payload") is not None
            and (outcome.credential_source is None
                 or outcome.credential_source == cached.get("credentialSource"))
            and _profile_unchanged(cached, outcome)):
        card = {**cached, "status": "stale", "checkedAt": checked,
                "errorCode": outcome.error_code or cached.get("errorCode")}
    else:
        card.update(status=outcome.status if outcome.status in ("error", "unavailable") else "error",
                    source=None, plan=None, sampledAt=None, payload=None)
    return validate_card(card, adapter) or {**empty_card(adapter), "status": "error",
                                           "checkedAt": checked, "errorCode": "runner_failed"}
