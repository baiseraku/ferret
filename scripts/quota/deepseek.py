"""DeepSeek official balance collection and restricted credential lookup."""

import json
import math
import os
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import urlsplit

from . import cache, http_client

BALANCE_URL = "https://api.deepseek.com/user/balance"
OFFICIAL_HOST = "api.deepseek.com"
_KEY_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*$")


@dataclass
class Credential:
    source: Optional[str] = None
    key: Optional[str] = None
    error_code: Optional[str] = None
    mtime: Optional[float] = None


def _mtime(path: Path) -> Optional[float]:
    try:
        return path.stat().st_mtime
    except OSError:
        return None


def _scalar(raw: str) -> str:
    value = raw.strip()
    if not value:
        return ""
    if value[0] == '"':
        try:
            parsed, end = json.JSONDecoder().raw_decode(value)
        except ValueError:
            raise ValueError("bad quoted scalar")
        if not isinstance(parsed, str):
            raise ValueError("not a string")
        rest = value[end:].strip()
        if rest and not rest.startswith("#"):
            raise ValueError("trailing content")
        return parsed
    if value[0] == "'":
        chars = []
        index = 1
        while index < len(value):
            char = value[index]
            if char == "'":
                if index + 1 < len(value) and value[index + 1] == "'":
                    chars.append("'")
                    index += 2
                    continue
                rest = value[index + 1:].strip()
                if rest and not rest.startswith("#"):
                    raise ValueError("trailing content")
                return "".join(chars)
            chars.append(char)
            index += 1
        raise ValueError("unterminated scalar")
    if value[0] in "|>{[&*!":
        raise ValueError("unsupported scalar")
    comment = value.find(" #")
    if comment >= 0:
        value = value[:comment].rstrip()
    if value.startswith("#"):
        return ""
    return value


def read_refs(path: Path) -> Dict[str, str]:
    """Read only single-line scalars under the top-level ``refs:`` block."""
    text = path.read_text(encoding="utf-8")
    refs: Dict[str, str] = {}
    inside = False
    seen_block = False
    for raw in text.splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        if "\t" in raw[:len(raw) - len(raw.lstrip())]:
            raise ValueError("tab indentation")
        indent = len(raw) - len(raw.lstrip(" "))
        content = raw.strip()
        if indent == 0:
            if content == "refs:":
                if seen_block:
                    raise ValueError("duplicate refs")
                seen_block = True
                inside = True
                continue
            if content.startswith("refs:"):
                raise ValueError("inline refs")
            inside = False
            continue
        if not inside:
            continue
        if indent != 2 or ":" not in content:
            raise ValueError("unsupported refs syntax")
        key, _, raw_value = content.partition(":")
        key = key.strip()
        if not _KEY_RE.match(key) or key in refs:
            raise ValueError("bad ref key")
        refs[key] = _scalar(raw_value)
    return refs


def _official_base(value: Any) -> bool:
    if value is None or value == "":
        return True
    if not isinstance(value, str):
        return False
    return value.strip().rstrip("/").lower() == "https://api.deepseek.com"


def _official_endpoint(value: Any) -> bool:
    if value is None or value == "":
        return True
    if not isinstance(value, str):
        return False
    try:
        parsed = urlsplit(value.strip())
    except ValueError:
        return False
    try:
        port = parsed.port
    except ValueError:
        return False
    return (parsed.scheme == "https" and (parsed.hostname or "").lower() == OFFICIAL_HOST
            and parsed.username is None and parsed.password is None
            and port in (None, 443))


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def select_credential(home: Optional[Path] = None,
                      env: Optional[Dict[str, str]] = None) -> Credential:
    home = Path(home) if home is not None else Path.home()
    env = dict(os.environ if env is None else env)

    path = home / ".dsh" / ".credentials.yaml"
    if path.is_file():
        try:
            refs = read_refs(path)
        except (OSError, UnicodeError, ValueError):
            return Credential(error_code="local_read")
        key = (refs.get("DEEPSEEK_API_KEY") or "").strip()
        if key:
            return Credential("dsh", key, mtime=_mtime(path))

    key = str(env.get("DEEPSEEK_API_KEY") or "").strip()
    if key:
        return Credential("environment", key)

    path = home / ".config" / "deepseek-balance" / "config.json"
    if path.is_file():
        try:
            config = _read_json(path)
        except (OSError, UnicodeError, ValueError):
            return Credential(error_code="local_read")
        if not isinstance(config, dict):
            return Credential(error_code="local_read")
        raw_key = config.get("apiKey")
        key = raw_key.strip() if isinstance(raw_key, str) else ""
        if key:
            if not _official_base(config.get("baseUrl")):
                return Credential(error_code="non_official_config")
            return Credential("localConfig", key, mtime=_mtime(path))

    path = home / ".config" / "magpie" / "providers.json"
    if path.is_file():
        try:
            providers_file = _read_json(path)
        except (OSError, UnicodeError, ValueError):
            return Credential(error_code="local_read")
        providers = providers_file.get("providers") if isinstance(providers_file, dict) else None
        if not isinstance(providers, list):
            return Credential(error_code="local_read")
        for provider in providers:
            if not isinstance(provider, dict) or provider.get("id") != "deepseek":
                continue
            raw_key = provider.get("key")
            key = raw_key.strip() if isinstance(raw_key, str) else ""
            if not key:
                continue
            for endpoint in ("chat", "responses", "anthropic"):
                if not _official_endpoint(provider.get(endpoint)):
                    return Credential(error_code="non_official_config")
            return Credential("magpie", key, mtime=_mtime(path))
    return Credential()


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
    return str(amount) if amount.is_finite() else None


def parse_balance(payload: Any) -> dict:
    if not isinstance(payload, dict):
        raise ValueError("payload")
    available = payload.get("is_available")
    if not isinstance(available, bool):
        raise ValueError("is_available")
    infos = payload.get("balance_infos")
    if infos is None:
        infos = []
    if not isinstance(infos, list):
        raise ValueError("balance_infos")
    balances = []
    for info in infos:
        if not isinstance(info, dict) or info.get("currency") not in ("CNY", "USD"):
            continue
        total = _amount(info.get("total_balance"))
        topped = _amount(info.get("topped_up_balance"))
        granted = _amount(info.get("granted_balance"))
        if total is None or topped is None or granted is None:
            continue
        balances.append({
            "currency": info["currency"], "total": total,
            "toppedUp": topped, "granted": granted,
        })
    if available and not balances:
        raise ValueError("no balances")
    return {"available": available, "balances": balances}


def collect(home: Optional[Path] = None, env: Optional[Dict[str, str]] = None,
            transport: Optional[http_client.Transport] = None,
            now: Optional[Any] = None) -> cache.Outcome:
    credential = select_credential(home, env)
    if credential.error_code:
        status = "unavailable" if credential.error_code == "non_official_config" else "error"
        return cache.Outcome(status=status, error_code=credential.error_code)
    if not credential.key:
        return cache.Outcome(status="unavailable", error_code="missing_credentials")
    headers = {"Authorization": "Bearer " + credential.key, "Accept": "application/json"}
    try:
        payload = http_client.get_json(BALANCE_URL, headers, transport=transport, tag="deepseek")
    except http_client.HttpError as error:
        return cache.Outcome(status="error", credential_source=credential.source,
                            error_code=error.code, credential_mtime=credential.mtime)
    try:
        data = parse_balance(payload)
    except ValueError:
        return cache.Outcome(status="error", credential_source=credential.source,
                            error_code="invalid_response", credential_mtime=credential.mtime)
    moment = now if now is not None else cache.utcnow()
    return cache.Outcome(status="fresh", source="deepseekOfficial",
                        credential_source=credential.source,
                        sampled_at=cache.rfc3339(moment), data=data,
                        credential_mtime=credential.mtime)
