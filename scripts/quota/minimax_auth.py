"""Read-only MiniMax Code OAuth credential discovery; never refreshes tokens."""

import json
import os
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

REGIONS = ("cn", "global")
DISK_REGIONS = (("cn", "cn"), ("en", "global"))
FUTURE_SKEW_MS = 0


@dataclass
class OAuthCredential:
    access_token: str = field(repr=False)
    region: str
    identity: str = field(repr=False)
    expires_at_ms: int


def _now_ms(value: Any) -> int:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return int(value.timestamp() * 1000)
    if isinstance(value, bool):
        return int(time.time() * 1000)
    if isinstance(value, (int, float)):
        return int(value)
    return int(time.time() * 1000)


def _data_root(home: Optional[Path], env: Dict[str, str]) -> Path:
    for name in ("MINIMAX_DATA_DIR", "MAVIS_DATA_DIR"):
        value = env.get(name)
        if isinstance(value, str) and value.strip():
            return Path(value).expanduser()
    base = Path(home) if home is not None else Path.home()
    return base / ".minimax"


def _read_json(path: Path) -> Optional[dict]:
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def _candidate(root: Path, disk_region: str, region: str, now_ms: int):
    base = root / "auth" / "prod" / disk_region / "mcode-public"
    state_path = base / "auth-state.json"
    auth_path = base / "auth.json"
    if not state_path.is_file() or not auth_path.is_file():
        return None, "missing_credentials"
    state = _read_json(state_path)
    auth = _read_json(auth_path)
    if state is None or auth is None:
        return None, "auth_failed"
    if state.get("status") != "authenticated":
        return None, "auth_failed"
    if state.get("buildEnv") != "prod" or state.get("region") != disk_region:
        return None, "non_official_config"
    client = state.get("clientId")
    audience = state.get("audience")
    generation = state.get("generation")
    if not isinstance(client, str) or not client:
        return None, "auth_failed"
    if not isinstance(audience, str) or not audience:
        return None, "auth_failed"
    if type(generation) is not int:
        return None, "auth_failed"
    state_expires = state.get("expiresAtMs")
    if type(state_expires) is not int or state_expires <= now_ms:
        return None, "auth_failed"
    records = auth.get("records")
    if not isinstance(records, dict):
        return None, "auth_failed"
    matches = []
    for record in records.values():
        if not isinstance(record, dict):
            continue
        if (record.get("clientId") == client
                and record.get("audience") == audience
                and record.get("generation") == generation):
            matches.append(record)
    if len(matches) != 1:
        return None, "auth_failed"
    record = matches[0]
    token_type = record.get("tokenType")
    token = record.get("accessToken")
    if not isinstance(token_type, str) or token_type.lower() != "bearer":
        return None, "auth_failed"
    if not isinstance(token, str) or not token.strip():
        return None, "auth_failed"
    record_expires = record.get("expiresAtMs")
    if type(record_expires) is not int or record_expires <= now_ms:
        return None, "auth_failed"
    identity = "%s\0%s\0%d" % (client, audience, generation)
    return OAuthCredential(token.strip(), region, identity,
                           min(state_expires, record_expires)), None


def select_credential(home: Optional[Path] = None,
                      env: Optional[Dict[str, str]] = None,
                      now_ms: Any = None):
    env = dict(os.environ if env is None else env)
    now = _now_ms(now_ms)
    raw_region = env.get("MINIMAX_REGION")
    hint = None
    if raw_region is not None and not isinstance(raw_region, str):
        return None, "non_official_config"
    if isinstance(raw_region, str) and raw_region.strip():
        hint = raw_region.strip().lower()
        if hint not in REGIONS:
            return None, "non_official_config"
    if hint == "cn":
        regions = (("cn", "cn"),)
    elif hint == "global":
        regions = (("en", "global"),)
    else:
        regions = DISK_REGIONS
    root = _data_root(home, env)
    found = []
    errors = []
    for disk_region, region in regions:
        credential, error = _candidate(root, disk_region, region, now)
        if credential is not None:
            found.append(credential)
        elif error is not None:
            errors.append(error)
    if hint:
        if found:
            return found[0], None
        return None, (errors[0] if errors else "missing_credentials")
    if len(found) > 1:
        return None, "non_official_config"
    if len(found) == 1:
        return found[0], None
    for code in ("auth_failed", "non_official_config", "missing_credentials"):
        if code in errors:
            return None, code
    return None, "missing_credentials"
