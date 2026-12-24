"""Expose only MiniMax Coding Plan windows to T3 while Ferret is open."""
import hmac
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import re
import secrets
import select
import sys
import time

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from quota import minimax
from codex_switch.t3code import settings_path
from remote_mcp.agents.config_io import Transaction, json_bytes, json_object, lock
from remote_mcp.agents.t3code import MCODE_ID

SOURCE = "ferret-minimax-plan"
LABEL = "MiniMax Coding Plan"
ROUTE = "/v1/ferret/minimax"


def document(data, provider):
    windows = []
    groups = data["groups"]
    for group in groups:
        for item in group["windows"]:
            percent = item["remainingPercent"]
            if percent is None or item["limitState"] == "unlimited":
                continue
            weekly = item["id"] == "weekly"
            seconds = item["durationSeconds"]
            label = "周额度" if weekly else "当前周期"
            if not weekly and seconds and seconds % 3600 == 0:
                label = f"{seconds // 3600} 小时"
            if len(groups) > 1:
                label = f"{group['kind']} {group['id'][6:]} · {label}"
            window = dict(id=group["id"] + "-" + item["id"],
                          kind="weekly" if weekly else "session",
                          label=label, usedPercent=round(100 - percent, 2))
            if item["resetsAt"]:
                window["resetsAt"] = item["resetsAt"]
            windows.append(window)
    accounts = []
    if windows:
        accounts.append(dict(id="minimax", label="MiniMax Code",
                             providerInstanceId=provider, windows=windows))
    return dict(version=1, accounts=accounts)


def source(port, token):
    return dict(kind="http", label=LABEL, enabled=True, managementKey=token,
                url=f"http://127.0.0.1:{port}{ROUTE}")


def matches(current, entry):
    # T3 moves the bearer to its secret store and masks it in settings.json.
    return current == entry or current == dict(entry, managementKey="••••••")


def owned(entry):
    if not isinstance(entry, dict):
        return False
    token = entry.get("managementKey")
    match = re.fullmatch(r"http://127\.0\.0\.1:([0-9]{1,5})" + ROUTE, str(entry.get("url")))
    return bool(match and (token == "••••••" or re.fullmatch(r"ferret-[0-9a-f]{64}", str(token)))
                and entry == source(int(match[1]), token))


def register(home, entry, remove=False):
    folder = home / "Library/Application Support/Ferret"
    path = settings_path(home)
    with lock(folder / ".agent-integrations.lock"):
        tx = Transaction()
        settings = json_object(tx.read(path))
        sources = settings.setdefault("usageLimitSources", {})
        if not isinstance(sources, dict):
            return None
        current = sources.get(SOURCE)
        provider = None
        if remove:
            # A replacement process may already have registered another port.
            if not matches(current, entry):
                return None
            del sources[SOURCE]
            if not sources:
                settings.pop("usageLimitSources")
        else:
            if json_object(tx.read(folder / "config.json")).get("collaborationMode") != "t3code":
                return None
            if SOURCE in sources and not owned(current):
                return None
            providers = settings.get("providerInstances", {})
            if not isinstance(providers, dict):
                return None
            for key, value in providers.items():
                if not isinstance(value, dict) or value.get("enabled") is False:
                    continue
                config = value.get("config")
                if value.get("driver") != "acpRegistry" or not isinstance(config, dict):
                    continue
                if config.get("agentId") in ("minimax-code", "mcode") or Path(
                        str(config.get("commandPath", ""))).name == "mcode":
                    provider = key
                    if key == MCODE_ID:
                        break
            if not provider:
                return None
            sources[SOURCE] = entry
        tx.write(path, json_bytes(settings))
        tx.commit()
        return None if remove else provider


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path != ROUTE or not hmac.compare_digest(
                self.headers.get("Authorization", "").encode(), self.server.auth):
            self.send_error(403)
            return
        result = self.server.read_quota()
        if result is None:
            self.send_error(503)
            return
        body = json.dumps(result, ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class Bridge(HTTPServer):
    cached = None
    expires = 0
    profile = None

    def get_request(self):
        client, address = super().get_request()
        client.settimeout(3)
        return client, address

    def read_quota(self):
        credential, error = minimax.select_credential()
        if error or not credential:
            return None
        if self.profile != credential.profile or time.monotonic() >= self.expires:
            outcome = minimax.collect(credential=credential)
            self.profile = credential.profile
            self.cached = document(outcome.data, self.provider) if outcome.status == "fresh" else None
            self.expires = time.monotonic() + (30 if self.cached else 5)
        return self.cached


def main():
    home = Path.home()
    token = "ferret-" + secrets.token_hex(32)
    with Bridge(("127.0.0.1", 0), Handler) as server:
        entry = source(server.server_port, token)
        server.auth = ("Bearer " + token).encode()
        server.provider = register(home, entry)
        if not server.provider:
            return
        try:
            # The parent owns the write end. EOF also covers an app crash.
            while True:
                ready, _, _ = select.select([server, sys.stdin], [], [])
                if sys.stdin in ready:
                    return
                server.handle_request()
        finally:
            register(home, entry, remove=True)


if __name__ == "__main__":
    main()
