"""Codex ChatGPT usage collection with JSONL session fallback."""

import base64
import hashlib
import json
import os
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from . import cache, codex_session, http_client

USAGE_URL = "https://chatgpt.com/backend-api/wham/usage"
ACCOUNTS_URL = "https://chatgpt.com/backend-api/accounts/check/v4-2023-04-27"
ACCOUNTS_TIMEOUT = 4.0
AUTH_CLAIM = "https://api.openai.com/auth"
UNTIL_CLAIM = "chatgpt_subscription_active_until"
_ISO_UTC_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$")


@dataclass
class Auth:
    access_token: str
    account_id: str
    mtime: Optional[float]
    subscription_expires_at: Optional[str] = None


def codex_home(home: Optional[Path], env: Dict[str, str]) -> Path:
    value = (env.get("CODEX_HOME") or "").strip()
    if value:
        return Path(value).expanduser()
    return Path(home) / ".codex" if home is not None else Path.home() / ".codex"


def profile_fingerprint(home: Optional[Path] = None,
                        env: Optional[Dict[str, str]] = None) -> str:
    env = dict(os.environ if env is None else env)
    root = codex_home(home, env)
    try:
        resolved = root.resolve()
    except OSError:
        resolved = root
    auth = resolved / "auth.json"
    try:
        stat = auth.stat()
    except OSError:
        material = "%s\0missing" % resolved
    else:
        material = "%s\0%d\0%d\0%d" % (resolved, stat.st_ino, stat.st_mtime_ns, stat.st_size)
    return hashlib.sha256(material.encode("utf-8")).hexdigest()[:16]


def _utc_seconds(value: Any) -> Optional[str]:
    if not isinstance(value, str) or _ISO_UTC_RE.match(value.strip()) is None:
        return None
    try:
        parsed = cache.parse_time(value)
        return cache.rfc3339(parsed) if parsed is not None else None
    except (ValueError, OverflowError, OSError):
        return None


def _token_expiry(tokens: dict, account_id: str) -> Optional[str]:
    raw = tokens.get("id_token")
    if not isinstance(raw, str):
        return None
    parts = raw.split(".")
    if len(parts) != 3:
        return None
    segment = parts[1]
    try:
        decoded = base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4))
        payload = json.loads(decoded)
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    claim = payload.get(AUTH_CLAIM)
    if not isinstance(claim, dict):
        return None
    if claim.get("chatgpt_account_id") != account_id:
        return None
    return _utc_seconds(claim.get(UNTIL_CLAIM))


def _mtime(path: Path) -> Optional[float]:
    try:
        return path.stat().st_mtime
    except OSError:
        return None


def read_auth(root: Path) -> Tuple[Optional[Auth], Optional[str]]:
    path = root / "auth.json"
    if not path.is_file():
        return None, "missing_credentials"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError):
        return None, "local_read"
    if not isinstance(payload, dict):
        return None, "local_read"
    mode = payload.get("auth_mode")
    if isinstance(mode, str) and mode.strip().lower() in ("apikey", "api_key"):
        return None, "unsupported_auth"
    tokens = payload.get("tokens")
    if not isinstance(tokens, dict):
        return None, "missing_credentials"
    token = tokens.get("access_token")
    account = tokens.get("account_id")
    if not isinstance(token, str) or not token.strip():
        return None, "missing_credentials"
    if not isinstance(account, str) or not account.strip():
        return None, "missing_credentials"
    return Auth(token.strip(), account.strip(), _mtime(path),
                _token_expiry(tokens, account.strip())), None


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
    duration = raw.get("limit_window_seconds")
    if isinstance(duration, bool) or not isinstance(duration, int) or duration <= 0:
        duration = None
    return {
        "id": window_id,
        "label": cache.duration_label(duration, fallback),
        "durationSeconds": duration,
        "remainingPercent": remaining,
        "resetsAt": _unix_time(raw.get("reset_at")),
    }


def _windows_from_block(block: Any, prefix: str, start: int) -> list:
    if not isinstance(block, dict):
        return []
    windows = []
    number = start
    for window_id, raw in (("primary", block.get("primary_window")),
                           ("secondary", block.get("secondary_window"))):
        parsed = _window(raw, prefix + window_id, "窗口 %d" % number)
        if parsed is not None:
            windows.append(parsed)
        number += 1
    return windows


def _additional(payload: dict) -> list:
    extra = payload.get("additional_rate_limits")
    windows = []
    number = 1
    entries = []
    if isinstance(extra, dict):
        entries = list(extra.values())
    elif isinstance(extra, list):
        entries = extra
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        parsed = []
        nested = entry.get("rate_limit")
        if isinstance(nested, dict):
            parsed = _windows_from_block(nested, "additional-%d-" % number, number)
        if not parsed and ("primary_window" in entry or "secondary_window" in entry):
            parsed = _windows_from_block(entry, "additional-%d-" % number, number)
        if not parsed:
            single = _window(entry, "additional-%d" % number, "窗口 %d" % number)
            if single is not None:
                parsed = [single]
        windows.extend(parsed)
        number += 1
    return windows


def parse_usage(payload: Any) -> dict:
    if not isinstance(payload, dict):
        raise ValueError("payload")
    rate_limit = payload.get("rate_limit")
    windows = _windows_from_block(rate_limit, "", 1) if isinstance(rate_limit, dict) else []
    windows.extend(_additional(payload))
    if not windows:
        raise ValueError("windows")
    plan = cache.known_plan(payload.get("plan_type"))
    if plan is None and isinstance(rate_limit, dict):
        plan = cache.known_plan(rate_limit.get("plan_type"))
    return {"plan": plan, "windows": windows, "sessionAccountVerified": None}


def _subscription_from_check(payload: Any, account_id: str):
    if not isinstance(payload, dict):
        return None
    accounts = payload.get("accounts")
    if not isinstance(accounts, dict):
        return None
    entry = accounts.get(account_id)
    if not isinstance(entry, dict):
        return None
    entitlement = entry.get("entitlement")
    if not isinstance(entitlement, dict):
        return None
    expires = _utc_seconds(entitlement.get("expires_at"))
    if expires is None:
        return None
    renews = None
    active = entitlement.get("has_active_subscription")
    last = entry.get("last_active_subscription")
    will_renew = last.get("will_renew") if isinstance(last, dict) else None
    entitlement_id = entitlement.get("subscription_id")
    last_id = last.get("subscription_id") if isinstance(last, dict) else None
    same_subscription = not (
        entitlement_id is not None and last_id is not None and entitlement_id != last_id)
    cancels = entitlement.get("cancels_at")
    if (same_subscription and active is True and will_renew is True
            and (cancels is None or cancels == "")):
        renews = _utc_seconds(entitlement.get("renews_at"))
    return expires, renews


def _subscription_fields(auth: Auth, transport: Optional[http_client.Transport],
                         headers: Dict[str, str]) -> dict:
    fallback = {
        "subscriptionExpiresAt": auth.subscription_expires_at,
        "subscriptionRenewsAt": None,
        "subscriptionFromToken": True if auth.subscription_expires_at else None,
    }
    try:
        payload = http_client.get_json(
            ACCOUNTS_URL, headers, timeout=ACCOUNTS_TIMEOUT,
            transport=transport, tag="codex")
        parsed = _subscription_from_check(payload, auth.account_id)
    except Exception:
        return fallback
    if parsed is None:
        return fallback
    expires, renews = parsed
    return {"subscriptionExpiresAt": expires,
            "subscriptionRenewsAt": renews,
            "subscriptionFromToken": False}


def _session_data(reading: dict, token_expiry: Optional[str] = None) -> dict:
    return {
        "plan": reading.get("plan"),
        "windows": reading.get("windows") or [],
        "sessionAccountVerified": bool(reading.get("verified")),
        "subscriptionExpiresAt": token_expiry,
        "subscriptionRenewsAt": None,
        "subscriptionFromToken": True if token_expiry else None,
    }


def collect(home: Optional[Path] = None, env: Optional[Dict[str, str]] = None,
            transport: Optional[http_client.Transport] = None,
            now: Optional[Any] = None) -> cache.Outcome:
    env = dict(os.environ if env is None else env)
    root = codex_home(home, env)
    auth, auth_error = read_auth(root)
    if auth_error:
        status = "unavailable" if auth_error in ("missing_credentials", "unsupported_auth") else "error"
        return cache.Outcome(status=status, error_code=auth_error)
    assert auth is not None
    headers = {
        "Authorization": "Bearer " + auth.access_token,
        "ChatGPT-Account-Id": auth.account_id,
        "Accept": "application/json",
    }
    try:
        payload = http_client.get_json(USAGE_URL, headers, transport=transport, tag="codex")
    except http_client.HttpError as error:
        if error.code not in ("auth_failed", "timeout", "network"):
            return cache.Outcome(status="error", error_code=error.code,
                                credential_mtime=auth.mtime)
        reading = codex_session.latest_reading(root, auth.account_id)
        if reading is None:
            return cache.Outcome(status="error", error_code=error.code,
                                credential_mtime=auth.mtime)
        return cache.Outcome(status="stale", source="codexSession",
                            sampled_at=reading.get("sampled_at"),
                            error_code=error.code,
                            data=_session_data(reading, auth.subscription_expires_at),
                            credential_mtime=auth.mtime)
    try:
        data = parse_usage(payload)
    except ValueError:
        return cache.Outcome(status="error", error_code="invalid_response",
                            credential_mtime=auth.mtime)
    data.update(_subscription_fields(auth, transport, headers))
    moment = now if now is not None else cache.utcnow()
    return cache.Outcome(status="fresh", source="codexUsage",
                        sampled_at=cache.rfc3339(moment), data=data,
                        credential_mtime=auth.mtime)
