"""Read-only quota API. No collector, credential lookup or cache writes."""
import argparse
from contextlib import contextmanager
import fcntl
from http.server import BaseHTTPRequestHandler
import os
from pathlib import Path
import select
from socketserver import UnixStreamServer
import stat
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from quota import cache

ROUTE = "/v1/quotas"
REFRESH_SECONDS = 60


def public_card(card, now):
    result = {key: card[key] for key in (
        "id", "title", "status", "sampledAt", "checkedAt", "errorCode", "plan")}
    result["expired"] = not cache.is_cache_valid(card, now, ttl=REFRESH_SECONDS)
    payload = card["payload"] or {}
    result["balances"] = [
        {"currency": item["currency"], "total": item["total"]}
        for item in payload.get("balances", [])
    ]
    result["windows"] = []
    for group in payload.get("windowGroups", []):
        for item in group["windows"]:
            window = {key: item[key] for key in (
                "id", "kind", "label", "durationSeconds", "limitState", "remainingPercent",
                "remainingCount", "totalCount", "countUnit", "resetsAt")}
            percent = item["remainingPercent"]
            window.update(groupId=group["id"], groupLabel=group["label"],
                          usedPercent=None if percent is None else round(100 - percent, 6))
            result["windows"].append(window)
    return result


def read(path, route, now=None):
    adapters = cache.quota_adapters()
    key = route.removeprefix(ROUTE + "/")
    if route != ROUTE and (not route.startswith(ROUTE + "/") or key not in adapters):
        return 404, {"error": "not_found"}
    try:
        snapshot = cache.load_snapshot_bytes(path.read_bytes(), adapters)
        if not snapshot:
            return 503, {"error": "invalid_snapshot"}
        now = now or cache.utcnow()
        cards = [public_card(card, now)
                 for card in snapshot["cards"] if route == ROUTE or card["id"] == key]
    except OSError:
        return 503, {"error": "snapshot_unavailable"}
    except (ValueError, OverflowError, TypeError, RecursionError):
        return 503, {"error": "invalid_snapshot"}
    return 200, {"version": 1, "generatedAt": snapshot["generatedAt"], "cards": cards}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def address_string(self):
        return "local"

    def reply(self, status, document):
        body = cache.serialize(document)
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.reply(*read(self.server.cache_path, self.path))

    def reject(self):
        self.reply(405, {"error": "read_only"})

    do_POST = do_PATCH = do_PUT = do_DELETE = reject


class Server(UnixStreamServer):
    def get_request(self):
        client, address = super().get_request()
        client.settimeout(2)
        return client, address


@contextmanager
def listener(path):
    folder = path.parent / "quota"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(folder, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
    try:
        info = os.fstat(fd)
        if info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise PermissionError("Expected a private quota directory")
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        endpoint = folder / "read.sock"
        try:
            previous = endpoint.lstat()
        except FileNotFoundError:
            pass
        else:
            if not stat.S_ISSOCK(previous.st_mode) or previous.st_uid != os.getuid():
                raise PermissionError("Refusing to replace a non-Ferret file")
            endpoint.unlink()
        with Server(str(endpoint), Handler) as server:
            server.cache_path = path
            identity = endpoint.lstat()
            try:
                endpoint.chmod(0o600)
                yield server
            finally:
                try:
                    if os.path.samestat(identity, endpoint.lstat()):
                        endpoint.unlink()
                except FileNotFoundError:
                    pass
    finally:
        os.close(fd)


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--serve", action="store_true")
    mode.add_argument("--provider", metavar="ID")
    args = parser.parse_args()
    path = cache.default_cache_path()
    if args.serve:
        with listener(path) as server:
            # Ferret owns the pipe. EOF closes the socket even after an app crash.
            while True:
                ready, _, _ = select.select([server, sys.stdin], [], [])
                if sys.stdin in ready:
                    return 0
                server.handle_request()
    route = ROUTE if args.provider is None else ROUTE + "/" + args.provider
    status, document = read(path, route)
    sys.stdout.buffer.write(cache.serialize(document))
    return 0 if status == 200 else 1


if __name__ == "__main__":
    sys.exit(main())
