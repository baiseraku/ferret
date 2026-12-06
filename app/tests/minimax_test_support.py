"""Shared fixtures and helpers for MiniMax offline tests."""

import io
import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from quota import cache, cli
from quota_test_support import CARD_IDS

NOW = datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
STAMP = cache.rfc3339(NOW)
KEY = "sk-cp-synthetic-key-0001"
OTHER = "sk-cp-synthetic-key-0002"
ORDINARY = "sk-synthetic-ordinary-key-0001"
START = 1767225600000
FIVE_H = 5 * 3600 * 1000
DAY = 24 * 3600 * 1000
WEEK = 7 * 24 * 3600 * 1000
MINI = {"groups": [{"id": "group-1", "kind": "text", "available": True,
                    "windows": [{"id": "interval", "durationSeconds": 18000,
                                 "remainingPercent": 50, "limitState": "limited"},
                                {"id": "weekly", "durationSeconds": 604800,
                                 "remainingPercent": 70, "limitState": "limited"}]}]}
DEEP = {"available": False, "balances": []}
CODEX = {"plan": "plus", "sessionAccountVerified": None, "windows": [
    {"id": "primary", "durationSeconds": 18000,
     "remainingPercent": 50, "resetsAt": None}]}
AGY = {"groups": [{"id": "gemini", "buckets": [{
    "id": "weekly", "durationSeconds": 604800,
    "remainingPercent": 50, "resetsAt": None}]}]}


def write_text(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


class Fake:
    def __init__(self, payload=None, status=200, error=None):
        self.payload = payload
        self.status = status
        self.error = error
        self.calls = []

    def __call__(self, url, headers, timeout, max_bytes):
        self.calls.append((url, dict(headers), timeout))
        if self.error is not None:
            raise self.error
        return self.status, json.dumps(self.payload).encode("utf-8")


class Base(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.home = Path(self._temp.name)
        self.cache_path = self.home / "quota-cache.json"
        self.env = {"HOME": str(self.home), "PATH": "/usr/bin:/bin",
                    "MINIMAX_CODING_API_KEY": KEY, "MINIMAX_REGION": "cn"}
        write_text(self.home / ".dsh" / ".credentials.yaml",
                   "refs:\n  DEEPSEEK_API_KEY: sk-synthetic\n")
        write_text(self.home / ".codex" / "auth.json", "{}")
        old = NOW.timestamp() - 3600
        os.utime(self.home / ".dsh" / ".credentials.yaml", (old, old))
        os.utime(self.home / ".codex" / "auth.json", (old, old))

    def refs(self, text):
        write_text(self.home / ".dsh" / ".credentials.yaml", text)

    def outcome(self, card_id, status="fresh", error=None):
        return cache.Outcome(
            status=status,
            source={"deepseek": "deepseekOfficial", "codex": "codexUsage",
                    "agy": "agyUsage", "minimax": "minimaxTokenPlan"}[card_id]
            if status in ("fresh", "stale") else None,
            credential_source="dsh" if card_id == "deepseek" else None,
            sampled_at=STAMP if status in ("fresh", "stale") else None,
            error_code=error,
            data={"deepseek": DEEP, "codex": CODEX, "agy": AGY, "minimax": MINI}[card_id]
            if status in ("fresh", "stale") else None)

    def collectors(self, status=None, error=None, card_ids=None):
        status = status or {cid: "fresh" for cid in CARD_IDS}
        return {cid: (lambda cid=cid: self.outcome(cid, status[cid],
                                                   error if status[cid] == "error" else None))
                for cid in (card_ids or CARD_IDS)}

    def run_cli(self, collectors, **kwargs):
        out, err = io.BytesIO(), io.BytesIO()
        code = cli.run_read(now=NOW, cache_path=self.cache_path, collectors=collectors,
                            stdout=out, stderr=err, home=self.home, env=self.env, **kwargs)
        return code, out.getvalue(), err.getvalue()
