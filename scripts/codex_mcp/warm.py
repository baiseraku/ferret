"""Exclusive, bounded reuse of local Codex writers within one MCP process."""
from contextlib import contextmanager
import os
from pathlib import Path
import threading

from .client import Client


def fingerprint(root):
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    stamps = []
    for path in (home / "auth.json", home / "config.toml", root / ".codex/config.toml"):
        try:
            stat = path.stat()
            stamps.append((stat.st_ino, stat.st_mtime_ns, stat.st_size))
        except OSError:
            stamps.append(None)
    return tuple(stamps)


class WarmClients:
    def __init__(self):
        self.lock = threading.Lock()
        self.idle = {}
        self.closed = False

    def release(self, key, timer=None):
        with self.lock:
            item = self.idle.get(key)
            if item and (timer is None or item[1] is timer):
                self._drop(key)

    def _drop(self, key):
        client, timer, _ = self.idle.pop(key)
        timer.cancel()
        client.__exit__()

    def close(self):
        with self.lock:
            self.closed = True
            for key in list(self.idle):
                self._drop(key)

    @contextmanager
    def session(self, project, row=None):
        # Callers hold a per-thread file lease for the duration of a turn.
        stamp = fingerprint(project.root)
        key = (project.path, row["id"]) if row else None
        client = None
        with self.lock:
            if self.closed:
                raise ValueError("MCP 正在退出")
            if key in self.idle:
                cached, timer, prior = self.idle[key]
                if prior == stamp and cached.matches(row) and cached.proc.poll() is None:
                    self.idle.pop(key)
                    timer.cancel()
                    client = cached
                else:
                    self._drop(key)
        if row is not None:
            row["reused"] = client is not None
        if client is None:
            client = Client(project.root).__enter__()
        client.keep = False
        try:
            yield client
        except BaseException:
            client.__exit__()
            raise
        else:
            client.peer = None
            if client.keep and client.bound and stamp == fingerprint(project.root):
                key = (project.path, client.bound[0])
                with self.lock:
                    if not self.closed:
                        if len(self.idle) >= 4:
                            self._drop(next(iter(self.idle)))
                        timer = threading.Timer(90, lambda: self.release(key, timer))
                        timer.daemon = True
                        self.idle[key] = (client, timer, stamp)
                        timer.start()
                        return
            client.__exit__()
