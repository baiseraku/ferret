"""Offline regressions for the quota review fixes."""

import io
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))
from quota import agy, cache, cli, codex, http_client
from quota_test_support import CARD_IDS, write_fixture

BASE = datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
STAMP = cache.rfc3339(BASE)
MARKER = "SYNTHETIC-CREDENTIAL-MARKER-42"
SOURCES = {"deepseek": "deepseekOfficial", "codex": "codexUsage", "agy": "agyUsage"}


def write_text(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def write_json(path, payload):
    write_text(path, json.dumps(payload))


def data_for(card_id, plan="plus"):
    if card_id == "deepseek":
        return {"available": True, "balances": [{
            "currency": "CNY", "total": "1.00", "toppedUp": "1.00", "granted": "0.00"}]}
    if card_id == "codex":
        return {"plan": plan, "windows": [{
            "id": "primary", "label": "5 小时", "durationSeconds": 18000,
            "remainingPercent": 50, "resetsAt": None}],
            "sessionAccountVerified": None}
    return {"groups": [{"id": "gemini", "label": "Gemini", "buckets": [{
        "id": "weekly", "label": "周", "durationSeconds": 604800,
        "remainingPercent": 80, "resetsAt": None}]}]}


def fresh(card_id, plan="plus"):
    return cache.Outcome(status="fresh", source=SOURCES[card_id],
                         credential_source="dsh" if card_id == "deepseek" else None,
                         sampled_at=STAMP, data=data_for(card_id, plan))


def clean_collectors(plan="plus"):
    return {card_id: (lambda card_id=card_id: fresh(card_id, plan))
            for card_id in CARD_IDS}


def card(card_id, data=None, error=None, plan="plus"):
    return {"id": card_id, "status": "fresh", "source": SOURCES[card_id],
            "credentialSource": "dsh" if card_id == "deepseek" else None,
            "sampledAt": STAMP, "checkedAt": STAMP, "errorCode": error,
            "data": data_for(card_id, plan) if data is None else data}


class Base(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.home = Path(self._temp.name)
        self.cache_path = self.home / "quota-cache.json"
        self.auth = self.home / "codex" / "auth.json"
        write_json(self.auth, {"auth_mode": "chatgpt",
                               "tokens": {"access_token": "synthetic-access",
                                          "account_id": "acct-1"}})
        self.dsh = self.home / ".dsh" / ".credentials.yaml"
        write_text(self.dsh, "refs:\n  DEEPSEEK_API_KEY: sk-synthetic\n")
        old = BASE.timestamp() - 3600
        os.utime(self.dsh, (old, old))
        os.utime(self.auth, (old, old))
        self.env = {"HOME": str(self.home), "PATH": "/usr/bin:/bin",
                    "CODEX_HOME": str(self.home / "codex")}

    def snapshot(self, cards, generated=STAMP, version=1):
        return {"schemaVersion": version, "generatedAt": generated, "cards": cards}


class CodexTimeoutCliTests(Base):
    def test_timeout_still_yields_session_and_exits_quickly(self):
        pidfile = self.home / "worker.pid"
        worker = self.home / "slow_worker.py"
        write_text(worker, (
            "import os, time\n"
            "open(%r, 'w').write(str(os.getpid()))\n"
            "time.sleep(30)\n" % str(pidfile)
        ))
        session = self.home / "codex" / "sessions" / "2026" / "01" / "01" / "rollout-a.jsonl"
        write_text(session, json.dumps({
            "timestamp": "2025-12-31T23:58:00Z", "type": "event_msg",
            "payload": {"type": "token_count", "rate_limits": {
                "plan_type": "plus",
                "primary": {"used_percent": 40, "window_minutes": 300,
                            "resets_at": 1767276000},
                "secondary": None}}}) + "\n")
        out, err = io.BytesIO(), io.BytesIO()
        started = time.monotonic()
        with patch.object(http_client, "_worker_command",
                          return_value=[sys.executable, "-B", str(worker)]), \
                patch.object(http_client, "TIMEOUT_SECONDS", 0.4):
            code = cli.run_read(stream=True, cache_path=self.cache_path, stdout=out,
                                stderr=err, home=self.home, env=self.env)
        elapsed = time.monotonic() - started
        self.assertEqual(code, 0, err.getvalue().decode("utf-8", "replace"))
        lines = out.getvalue().decode("utf-8").splitlines()
        self.assertGreaterEqual(len(lines), 2)
        first = json.loads(lines[0])
        self.assertEqual(first["cards"][2]["status"], "unavailable")
        codex_card = json.loads(lines[-1])["cards"][1]
        self.assertEqual(codex_card["status"], "stale")
        self.assertEqual(codex_card["source"], "codexSession")
        self.assertEqual(codex_card["errorCode"], "timeout")
        self.assertTrue(codex_card["payload"]["windowGroups"][0]["windows"])
        self.assertLess(elapsed, 5.0)
        self.assertTrue(pidfile.exists())
        worker_pid = int(pidfile.read_text(encoding="utf-8"))
        with self.assertRaises(ProcessLookupError):
            os.kill(worker_pid, 0)


class SignalCleanupTests(Base):
    def test_sigterm_reaps_agy_child(self):
        binary = self.home / ".local" / "bin" / "agy"
        write_text(binary, (
            "#!/bin/sh\n"
            "echo $$ > \"$HOME/agy.pid\"\n"
            "echo started > \"$HOME/agy.started\"\n"
            "sleep 30\n"
            "echo done > \"$HOME/agy.done\"\n"
        ))
        binary.chmod(0o755)
        env = {"HOME": str(self.home), "PATH": "/usr/bin:/bin"}
        process = subprocess.Popen(
            [sys.executable, "-B", str(REPO / "scripts/quota/cli.py"),
             "read", "--cache-path", str(self.cache_path)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=str(REPO))
        started = time.monotonic()
        while time.monotonic() - started < 5 and not (self.home / "agy.started").exists():
            if process.poll() is not None:
                break
            time.sleep(0.02)
        self.assertTrue((self.home / "agy.started").exists(),
                        process.stderr.read().decode("utf-8", "replace") if process.poll() is not None else "")
        agy_pid = int((self.home / "agy.pid").read_text(encoding="utf-8"))
        try:
            process.send_signal(signal.SIGTERM)
            process.communicate(timeout=5)
        finally:
            if process.poll() is None:
                process.kill()
        self.assertNotEqual(process.returncode, 0)
        self.assertFalse((self.home / "agy.done").exists())
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            try:
                os.kill(agy_pid, 0)
            except ProcessLookupError:
                break
            time.sleep(0.02)
        with self.assertRaises(ProcessLookupError):
            os.kill(agy_pid, 0)


class CorruptCacheTests(Base):
    def test_labels_are_rebuilt_and_never_leak(self):
        codex_bad = data_for("codex")
        codex_bad["windows"][0]["label"] = MARKER
        agy_bad = data_for("agy")
        agy_bad["groups"][0]["label"] = MARKER
        agy_bad["groups"][0]["buckets"][0]["label"] = MARKER
        cards = [card("deepseek"), card("codex", codex_bad), card("agy", agy_bad)]
        write_fixture(self.cache_path, self.snapshot(cards))
        cache.write_meta(self.cache_path, {"codex": {
            "fingerprint": codex.profile_fingerprint(self.home, self.env),
            "snapshotDigest": cache.snapshot_digest(self.cache_path)}})
        loaded = cache.load_snapshot(self.cache_path)
        self.assertIsNotNone(loaded)
        labels = (loaded["cards"][1]["payload"]["windowGroups"][0]["windows"][0]["label"],
                  loaded["cards"][2]["payload"]["windowGroups"][0]["label"],
                  loaded["cards"][2]["payload"]["windowGroups"][0]["windows"][0]["label"])
        self.assertEqual(labels, ("5 小时", "Gemini", "周"))
        self.assertNotIn(MARKER, cache.serialize(loaded).decode("utf-8"))

        def boom():
            raise AssertionError("cache should hit")

        out, err = io.BytesIO(), io.BytesIO()
        code = cli.run_read(now=BASE, cache_path=self.cache_path,
                            collectors={cid: boom for cid in CARD_IDS},
                            stdout=out, stderr=err, home=self.home, env=self.env)
        self.assertEqual(code, 0)
        self.assertNotIn(MARKER, out.getvalue().decode("utf-8"))
        self.assertEqual(err.getvalue(), b"")

        out = io.BytesIO()
        cli.run_read(force=True, now=BASE, cache_path=self.cache_path,
                     collectors=clean_collectors(), stdout=out, stderr=io.BytesIO(),
                     home=self.home, env=self.env)
        self.assertNotIn(MARKER, out.getvalue().decode("utf-8"))
        self.assertNotIn(MARKER, self.cache_path.read_bytes().decode("utf-8"))

    def test_missing_bool_and_invalid_ids_drop_cards(self):
        bad_available = card("deepseek", {"available": 1, "balances": []})
        bad_id = data_for("codex")
        bad_id["windows"][0]["id"] = "BAD ID"
        write_fixture(self.cache_path, self.snapshot(
            [bad_available, card("codex", bad_id), card("agy")]))
        loaded = cache.load_snapshot(self.cache_path)
        self.assertIsNotNone(loaded)
        self.assertEqual(loaded["cards"][0]["status"], "unavailable")
        self.assertEqual(loaded["cards"][1]["status"], "unavailable")
        self.assertEqual(loaded["cards"][2]["status"], "fresh")

    def test_error_plan_amount_and_version_are_dropped(self):
        bad_amount = data_for("deepseek")
        bad_amount["balances"][0]["total"] = MARKER
        cards = [card("deepseek", bad_amount, error=MARKER),
                 card("codex", plan=MARKER), card("agy")]
        write_fixture(self.cache_path, self.snapshot(cards))
        loaded = cache.load_snapshot(self.cache_path)
        self.assertIsNotNone(loaded)
        self.assertEqual(loaded["cards"][0]["status"], "unavailable")
        self.assertEqual(loaded["cards"][1]["status"], "unavailable")
        self.assertNotIn(MARKER, cache.serialize(loaded).decode("utf-8"))
        out = io.BytesIO()
        cli.run_read(force=True, now=BASE, cache_path=self.cache_path,
                     collectors=clean_collectors(), stdout=out, stderr=io.BytesIO(),
                     home=self.home, env=self.env)
        self.assertNotIn(MARKER, out.getvalue().decode("utf-8"))
        self.assertNotIn(MARKER, self.cache_path.read_bytes().decode("utf-8"))

        write_fixture(self.cache_path, self.snapshot(
            [card("deepseek", error=MARKER), card("codex"), card("agy")], version=True))
        self.assertIsNone(cache.load_snapshot(self.cache_path))
        out = io.BytesIO()
        cli.run_read(force=True, now=BASE, cache_path=self.cache_path,
                     collectors=clean_collectors(), stdout=out, stderr=io.BytesIO(),
                     home=self.home, env=self.env)
        self.assertNotIn(MARKER, out.getvalue().decode("utf-8"))
        self.assertNotIn(MARKER, self.cache_path.read_bytes().decode("utf-8"))


class ProfileSwitchTests(Base):
    def test_switching_codex_home_invalidates_cached_reading(self):
        other = self.home / "codex-b"
        write_json(other / "auth.json", {"auth_mode": "chatgpt",
                                         "tokens": {"access_token": "synthetic-b",
                                                    "account_id": "acct-2"}})
        old = BASE.timestamp() - 3600
        os.utime(other / "auth.json", (old, old))
        first_calls = []
        collectors = {cid: (lambda cid=cid: (first_calls.append(cid), fresh(cid))[1])
                      for cid in CARD_IDS}
        out = io.BytesIO()
        cli.run_read(now=BASE, cache_path=self.cache_path, collectors=collectors,
                     stdout=out, stderr=io.BytesIO(), home=self.home, env=self.env)
        meta = cache.load_meta(self.cache_path)
        self.assertEqual(meta["codex"]["fingerprint"],
                         codex.profile_fingerprint(self.home, self.env))
        self.assertNotIn(str(self.home / "codex"), json.dumps(meta))
        second_calls = []

        def codex_task():
            second_calls.append("codex")
            return fresh("codex", "pro")

        def boom():
            raise AssertionError("cached card should not refresh")

        second = {cid: (codex_task if cid == "codex" else boom) for cid in CARD_IDS}
        out = io.BytesIO()
        cli.run_read(now=BASE, cache_path=self.cache_path, collectors=second,
                     stdout=out, stderr=io.BytesIO(), home=self.home,
                     env=dict(self.env, CODEX_HOME=str(other)))
        self.assertEqual(second_calls, ["codex"])
        final = json.loads(out.getvalue())
        self.assertEqual(final["cards"][1]["plan"], "pro")
        self.assertEqual(cache.load_meta(self.cache_path)["codex"]["fingerprint"],
                         codex.profile_fingerprint(self.home,
                                                   dict(self.env, CODEX_HOME=str(other))))


class ProtocolParsingTests(unittest.TestCase):
    def test_nested_additional_rate_limits(self):
        main = {"used_percent": 20, "limit_window_seconds": 18000, "reset_at": 1767225600}
        extra = {"used_percent": 10, "limit_window_seconds": 604800, "reset_at": 1767225600}
        parsed = codex.parse_usage({
            "plan_type": "plus", "rate_limit": {"primary_window": main, "secondary_window": None},
            "additional_rate_limits": [{"rate_limit": {"primary_window": extra}}]})
        self.assertEqual([w["id"] for w in parsed["windows"]],
                         ["primary", "additional-1-primary"])
        self.assertEqual(parsed["windows"][1]["label"], "周")
        only_extra = codex.parse_usage({
            "plan_type": "plus", "rate_limit": None,
            "additional_rate_limits": [{"rate_limit": {"primary_window": extra}}]})
        self.assertEqual(len(only_extra["windows"]), 1)
        fallback = codex.parse_usage({
            "plan_type": "plus", "rate_limit": None,
            "additional_rate_limits": [{"primary_window": extra}]})
        self.assertEqual(fallback["windows"][0]["label"], "周")

    def test_agy_five_hour_spellings(self):
        buckets = [{"window": spelling, "remaining_fraction": 0.5,
                    "reset_time": "2026-01-02T03:00:00Z"}
                   for spelling in ("5-hour", "five_hour", "five-hour", "5h")]
        parsed = agy.parse_usage({"command": {"data": {"groups": [
            {"name": "Gemini Models", "buckets": buckets}]}}})
        labels = [b["label"] for b in parsed["groups"][0]["buckets"]]
        self.assertEqual(labels, ["5 小时"] * 4)


if __name__ == "__main__":
    unittest.main()
