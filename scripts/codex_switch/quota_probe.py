"""Read-only quota sampling. Never exchange refresh tokens."""
from concurrent.futures import ThreadPoolExecutor
import math
import re
from datetime import datetime, timezone
from urllib.parse import urlsplit

from . import vault

if __package__ == "codex_switch":
    from quota import cache, http_client
    from quota.codex import USAGE_URL
else:
    from ..quota import cache, http_client
    from ..quota.codex import USAGE_URL

try:
    import tomllib
except ImportError:
    tomllib = None


def _config(text):
    if tomllib:
        return tomllib.loads(text)
    # System Python before 3.11: read only the two simple string settings.
    result = {"mcp_servers": {}}
    section = ""
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("["):
            section = line.partition("]")[0][1:].strip()
        match = re.fullmatch(r"""(openai_base_url|url)\s*=\s*(['"])(.*?)\2\s*(?:#.*)?""", line)
        if not match:
            continue
        key, _, value = match.groups()
        if not section and key == "openai_base_url":
            result[key] = value
        elif section.startswith("mcp_servers.") and key == "url":
            result["mcp_servers"][section] = {"url": value}
    return result


def _local(url):
    return (url.scheme in ("http", "https") and url.hostname in
            ("127.0.0.1", "localhost", "::1") and url.port == 3425)


def magpie_state(codex_home=None):
    path = vault.home_path(codex_home) / "config.toml"
    data = _config((vault.read(path, True) or b"").decode("utf-8"))
    base = urlsplit(data.get("openai_base_url") or "")
    points = _local(base)
    count = 0
    for entry in data.get("mcp_servers", {}).values():
        if isinstance(entry, dict):
            url = urlsplit(entry.get("url") or "")
            count += int(_local(url) and url.path.startswith("/mcp/run/"))
    # Do not return URL userinfo, query strings, private paths or MCP identifiers.
    shown = None
    if base.scheme in ("http", "https") and base.hostname:
        host = base.hostname
        shown = base.scheme + "://" + ("[" + host + "]" if ":" in host else host)
        if base.port:
            shown += ":" + str(base.port)
        if base.path.rstrip("/") in ("", "/v1", "/backend-api/codex"):
            shown += base.path
    return dict(openaiBaseUrl=shown, pointsToMagpie3425=points, mcpCountOn3425=count,
                conflictWarning="Magpie 仍接管模型请求，切号后实际使用的账号可能不同。" if points else None)


def _windows(data, threshold):
    windows = []
    block = data.get("rate_limit")
    if not isinstance(block, dict):
        return windows
    for name in ("primary", "secondary"):
        value = block.get(name + "_window")
        if not isinstance(value, dict):
            continue
        seconds = value.get("limit_window_seconds")
        used = value.get("used_percent")
        if seconds not in (18000, 604800) or isinstance(used, bool):
            continue
        try:
            raw = 100.0 - float(used)
        except (TypeError, ValueError, OverflowError):
            continue
        if not math.isfinite(raw):
            continue
        epoch = value.get("reset_at")
        reset = None
        try:
            epoch = int(epoch)
            reset = datetime.fromtimestamp(epoch, timezone.utc).isoformat().replace("+00:00", "Z")
        except (TypeError, ValueError, OverflowError, OSError):
            epoch = None
        windows.append(dict(windowId=name, durationSeconds=seconds,
                            label="5 小时" if seconds == 18000 else "7 天",
                            remainingPercent=round(max(0, min(raw, 100)), 2),
                            rawRemainingPercent=raw, resetsAt=reset, resetsAtEpoch=epoch,
                            isLow=0 <= raw < threshold))
    return windows


def check_quota(codex_home=None, threshold=10.0, transport=None, local_only=False):
    threshold = float(threshold)
    if not 0 <= threshold <= 100:
        raise vault.SwitchError("invalid_threshold")
    state = magpie_state(codex_home)
    accounts, alerts = [], []
    batch = []
    with vault.probe_vault(codex_home) as store:
        live = store.live(True)
        active = store.key_for(live) if live else None
        rows = list(store.rows)
        if active and not any(row["accountKey"] == active for row in rows):
            rows.append(dict(id="__live__", label="当前账号（未登记）", accountKey=active, plan=None))
        for row in rows:
            item = dict(id=row["id"], label=row["label"], accountKey=row["accountKey"],
                        isActive=active == row["accountKey"], plan=row["plan"],
                        status="error", errorCode=None, windows=[])
            accounts.append(item)
            try:
                raw = live if item["isActive"] else store.snapshot(row["id"])
                if store.key_for(raw) != row["accountKey"]:
                    raise vault.SwitchError("target_mismatch")
                creds = vault.credentials(raw)
                path = store.home / "auth.json" if item["isActive"] else store.slot(item["id"])
                item["credentialRevision"] = str(path.stat().st_mtime_ns)
                if local_only:
                    item["status"] = "local"
                else:
                    batch.append((item, creds))
            except (vault.SwitchError, OSError):
                item["errorCode"] = "invalid_auth"
    # Never hold the switch lock across a network call.
    sampled = vault.now()
    def probe(entry):
        item, (account, access) = entry
        headers = {"Authorization": "Bearer " + access, "ChatGPT-Account-Id": account,
                   "Accept": "application/json"}
        try:
            data = http_client.get_json(USAGE_URL, headers, transport=transport, tag="codex")
            if not isinstance(data, dict):
                raise http_client.HttpError("invalid_response")
            windows = _windows(data, threshold)
            if not windows:
                raise http_client.HttpError("invalid_response")
            item.update(status="fresh", windows=windows, plan=cache.known_plan(data.get("plan_type")))
        except http_client.HttpError as exc:
            item["errorCode"] = ("auth_expired" if exc.code == "auth_failed" or exc.status == 401
                                 else exc.code if exc.code in http_client.ERROR_CODES else "upstream")

    # Each worker updates its own account. Keep presentation and alert order deterministic.
    if batch:
        with ThreadPoolExecutor(max_workers=min(4, len(batch))) as pool:
            list(pool.map(probe, batch))
    for item in accounts:
        for window in item["windows"]:
            if item["isActive"] and item["status"] == "fresh" and window["isLow"]:
                alerts.append(dict(accountId=item["id"], accountKey=item["accountKey"],
                                   label=item["label"], windowLabel=window["label"],
                                   **{k: window[k] for k in ("durationSeconds", "remainingPercent",
                                                             "rawRemainingPercent", "resetsAt",
                                                             "resetsAtEpoch")}))
    return dict(ok=True, thresholdPercent=threshold, sampledAt=sampled, activeAccountKey=active,
                magpieState=state, accounts=accounts, lowAlerts=alerts)
