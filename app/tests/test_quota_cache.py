"""Offline tests for quota snapshot validation, TTL, merge and atomic writes."""

import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stderr
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))
from quota import cache, cli, codex, deepseek, http_client

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "quota-v1.json"
BASE = cache.parse_time("2026-01-01T00:00:00Z")
DEEPSEEK = {
    "available": True,
    "balances": [{"currency": "CNY", "total": "12.30", "toppedUp": "10.00", "granted": "2.30"}],
}
CODEX = {
    "plan": "plus",
    "windows": [{"id": "primary", "label": "5 小时", "durationSeconds": 18000,
                 "remainingPercent": 62, "resetsAt": "2026-01-01T01:00:00Z"}],
    "sessionAccountVerified": None,
}
MINIMAX = {"groups": [{"id": "group-1", "kind": "other",
                        "available": False, "windows": []}]}
AGY = {
    "groups": [{"id": "gemini", "label": "Gemini", "buckets": [
        {"id": "weekly", "label": "周", "durationSeconds": 604800,
         "remainingPercent": 70, "resetsAt": None},
    ]}],
}
DATA = {"deepseek": DEEPSEEK, "codex": CODEX, "agy": AGY, "minimax": MINIMAX}
SOURCE = {"deepseek": "deepseekOfficial", "codex": "codexUsage", "agy": "agyUsage", "minimax": "minimaxTokenPlan"}

def make_card(card_id, status="fresh", sampled="2026-01-01T00:00:00Z",
              checked="2026-01-01T00:00:00Z", error=None, data=None):
    return {
        "id": card_id,
        "status": status,
        "source": SOURCE[card_id] if status in ("fresh", "stale") else None,
        "credentialSource": "dsh" if card_id == "deepseek" and status in ("fresh", "stale") else None,
        "sampledAt": sampled if status in ("fresh", "stale") else None,
        "checkedAt": checked,
        "errorCode": error,
        "data": DATA[card_id] if data is None and status in ("fresh", "stale") else data,
    }

def snapshot(cards, generated="2026-01-01T00:00:00Z"):
    return {"schemaVersion": 1, "generatedAt": generated, "cards": cards}

class TimeTests(unittest.TestCase):
    def test_rfc3339_round_trip(self):
        moment = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
        self.assertEqual(cache.rfc3339(moment), "2026-01-02T03:04:05Z")
        self.assertEqual(cache.parse_time("2026-01-02T11:04:05+08:00"), moment)
        self.assertEqual(cache.parse_time("2026-01-02T03:04:05.900Z"),
                         moment.replace(microsecond=900000))
        self.assertIsNone(cache.parse_time("not-a-time"))
        self.assertIsNone(cache.parse_time(None))

    def test_duration_and_percent_helpers(self):
        self.assertEqual(cache.duration_label(18000, "窗口 1"), "5 小时")
        self.assertEqual(cache.duration_label(604800, "窗口 1"), "周")
        self.assertEqual(cache.duration_label(7200, "窗口 1"), "2 小时")
        self.assertEqual(cache.duration_label(None, "窗口 1"), "窗口 1")
        self.assertEqual(cache.remaining_percent(38), 62)
        self.assertEqual(cache.remaining_percent(150), 0)
        self.assertEqual(cache.remaining_percent(-5), 100)
        self.assertIsNone(cache.remaining_percent("38"))
        self.assertEqual(cache.fraction_percent(0.625), 62.5)
        self.assertEqual(cache.fraction_percent(2), 100)

class FixtureTests(unittest.TestCase):
    def test_shared_fixture_decodes_and_validates(self):
        raw = json.loads(FIXTURE.read_text(encoding="utf-8"))
        loaded = cache.load_snapshot(FIXTURE)
        self.assertIsNotNone(loaded)
        self.assertEqual([c["id"] for c in loaded["cards"]], list(cache.CARD_IDS))
        self.assertEqual([c["status"] for c in loaded["cards"]], ["fresh", "stale", "unavailable", "unavailable"])
        self.assertEqual(loaded["cards"][1]["source"], "codexSession")
        self.assertEqual(loaded["cards"][1]["errorCode"], "auth_failed")
        self.assertEqual(loaded["cards"][2]["errorCode"], "missing_cli")
        self.assertEqual(raw["cards"][0]["data"]["balances"][0]["total"], "12.30")
        encoded = cache.serialize(loaded)
        self.assertTrue(encoded.endswith(b"\n"))
        self.assertEqual(json.loads(encoded)["schemaVersion"], 1)

    def test_wrong_version_and_invalid_json_are_misses(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "cache.json"
            path.write_text(json.dumps({"schemaVersion": 2, "generatedAt": "2026-01-01T00:00:00Z",
                                        "cards": []}), encoding="utf-8")
            self.assertIsNone(cache.load_snapshot(path))
            path.write_text("{not json", encoding="utf-8")
            self.assertIsNone(cache.load_snapshot(path))
            path.write_text("[]", encoding="utf-8")
            self.assertIsNone(cache.load_snapshot(path))
            self.assertIsNone(cache.load_snapshot(Path(temporary) / "missing.json"))

    def test_bad_card_is_dropped_and_filled(self):
        good = make_card("deepseek")
        bad = make_card("codex")
        bad["data"] = {"plan": "plus", "windows": [], "sessionAccountVerified": None}
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "cache.json"
            path.write_text(json.dumps(snapshot([good, bad])), encoding="utf-8")
            loaded = cache.load_snapshot(path)
        self.assertIsNotNone(loaded)
        by_id = {card["id"]: card for card in loaded["cards"]}
        self.assertEqual(by_id["deepseek"]["status"], "fresh")
        self.assertEqual(by_id["codex"]["status"], "unavailable")
        self.assertIsNone(by_id["codex"]["checkedAt"])
        self.assertIsNone(by_id["agy"]["data"])
        self.assertTrue(all(card["id"] in cache.CARD_IDS for card in loaded["cards"]))

class TTLTests(unittest.TestCase):
    def test_deepseek_fifteen_minute_boundary(self):
        card = make_card("deepseek")
        self.assertTrue(cache.is_cache_valid(card, BASE + timedelta(seconds=899)))
        self.assertFalse(cache.is_cache_valid(card, BASE + timedelta(seconds=900)))
        self.assertFalse(cache.is_cache_valid(card, BASE + timedelta(seconds=901)))

    def test_codex_and_agy_five_minute_boundary(self):
        for card_id in ("codex", "agy"):
            card = make_card(card_id)
            self.assertTrue(cache.is_cache_valid(card, BASE + timedelta(seconds=299)))
            self.assertFalse(cache.is_cache_valid(card, BASE + timedelta(seconds=300)))

    def test_stale_and_failed_use_checked_at(self):
        stale = make_card("codex", status="stale", sampled="2025-12-31T00:00:00Z",
                          checked="2026-01-01T00:00:00Z", error="timeout")
        self.assertTrue(cache.is_cache_valid(stale, BASE + timedelta(seconds=299)))
        self.assertFalse(cache.is_cache_valid(stale, BASE + timedelta(minutes=5)))
        failed = make_card("agy", status="error", error="network", checked="2026-01-01T00:00:00Z")
        self.assertTrue(cache.is_cache_valid(failed, BASE + timedelta(seconds=299)))
        self.assertFalse(cache.is_cache_valid(failed, BASE + timedelta(seconds=300)))

class MergeTests(unittest.TestCase):
    def test_fresh_outcome_replaces_card(self):
        cached = make_card("deepseek", sampled="2025-12-31T00:00:00Z")
        outcome = cache.Outcome(status="fresh", source="deepseekOfficial",
                               credential_source="dsh", sampled_at="2026-01-01T00:00:00Z",
                               data=DEEPSEEK)
        merged = cache.merge_outcome("deepseek", cached, outcome, BASE)
        self.assertEqual(merged["status"], "fresh")
        self.assertEqual(merged["sampledAt"], "2026-01-01T00:00:00Z")
        self.assertEqual(merged["checkedAt"], "2026-01-01T00:00:00Z")
        self.assertEqual(merged["credentialSource"], "dsh")

    def test_error_keeps_cached_reading_as_stale(self):
        cached = make_card("deepseek", sampled="2025-12-31T23:00:00Z")
        outcome = cache.Outcome(status="error", credential_source="dsh", error_code="timeout")
        merged = cache.merge_outcome("deepseek", cached, outcome, BASE)
        self.assertEqual(merged["status"], "stale")
        self.assertEqual(merged["sampledAt"], "2025-12-31T23:00:00Z")
        self.assertEqual(merged["checkedAt"], "2026-01-01T00:00:00Z")
        self.assertEqual(merged["errorCode"], "timeout")
        self.assertEqual(merged["data"]["balances"][0]["total"], "12.30")

    def test_credential_source_change_drops_cached_data(self):
        cached = make_card("deepseek")  # dsh
        outcome = cache.Outcome(status="error", credential_source="environment",
                                error_code="auth_failed")
        merged = cache.merge_outcome("deepseek", cached, outcome, BASE)
        self.assertEqual(merged["status"], "error")
        self.assertIsNone(merged["data"])
        self.assertIsNone(merged["sampledAt"])
        self.assertEqual(merged["credentialSource"], "environment")

    def test_newer_credential_file_invalidates_cached_data(self):
        cached = make_card("deepseek", sampled="2025-12-31T00:00:00Z")
        newer = (BASE - timedelta(hours=1)).timestamp()
        outcome = cache.Outcome(status="error", credential_source="dsh",
                                error_code="network", credential_mtime=newer)
        merged = cache.merge_outcome("deepseek", cached, outcome, BASE)
        self.assertEqual(merged["status"], "error")
        self.assertIsNone(merged["data"])

    def test_unavailable_never_keeps_reading(self):
        cached = make_card("agy")
        outcome = cache.Outcome(status="unavailable", error_code="missing_cli")
        merged = cache.merge_outcome("agy", cached, outcome, BASE)
        self.assertEqual(merged["status"], "unavailable")
        self.assertIsNone(merged["data"])
        self.assertEqual(merged["errorCode"], "missing_cli")

class HttpTests(unittest.TestCase):
    def test_redirect_handler_refuses_and_maps_status(self):
        handler = http_client._NoRedirect()
        self.assertIsNone(handler.redirect_request(None, None, 302, "Found", {}, "https://x"))
        self.assertEqual(http_client._status_error(302).code, "upstream")
        self.assertEqual(http_client._status_error(401).code, "auth_failed")
        self.assertEqual(http_client._status_error(429).code, "rate_limited")

class WriteTests(unittest.TestCase):
    def test_atomic_write_mode_and_replace(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "nested" / "quota-cache.json"
            data = cache.serialize(snapshot([make_card(card_id) for card_id in cache.CARD_IDS]))
            cache.write_bytes(path, data)
            self.assertEqual(path.read_bytes(), data)
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            self.assertEqual([p.name for p in path.parent.iterdir()], ["quota-cache.json"])
            cache.write_bytes(path, b"{}\n")
            self.assertEqual(path.read_bytes(), b"{}\n")

    def test_failed_replace_keeps_original_and_cleans_temp(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "quota-cache.json"
            path.write_bytes(b"original\n")
            with patch("quota.cache.os.replace", side_effect=OSError("busy")):
                with self.assertRaises(OSError):
                    cache.write_bytes(path, b"new\n")
            self.assertEqual(path.read_bytes(), b"original\n")
            leftovers = [p.name for p in Path(temporary).iterdir() if p.name != "quota-cache.json"]
            self.assertEqual(leftovers, [])


if __name__ == "__main__":
    unittest.main()

class CliTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.home = Path(self._temp.name)
        self.cache_path = self.home / "quota-cache.json"
        self.env = {"HOME": str(self.home), "PATH": "/nonexistent"}

    def outcome(self, card_id, status="fresh", error=None):
        return cache.Outcome(
            status=status,
            source=SOURCE[card_id] if status in ("fresh", "stale") else None,
            credential_source="dsh" if card_id == "deepseek" and status in ("fresh", "stale") else None,
            sampled_at="2026-01-01T00:00:00Z" if status in ("fresh", "stale") else None,
            error_code=error,
            data=DATA[card_id] if status in ("fresh", "stale") else None,
        )

    def fresh_all(self, calls=None, agy_delay=0.0, card_ids=None):
        def make(card_id):
            def task():
                if calls is not None:
                    calls.append(card_id)
                if card_id == "agy" and agy_delay:
                    time.sleep(agy_delay)
                return self.outcome(card_id)
            return task
        return {card_id: make(card_id) for card_id in (card_ids or cache.CARD_IDS)}

    def stale_credentials(self):
        old = BASE.timestamp() - 3600
        for relative, text in (
            (".dsh/.credentials.yaml", "refs:\n  DEEPSEEK_API_KEY: sk\n"),
            (".codex/auth.json", "{}"),
        ):
            path = self.home / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
            os.utime(path, (old, old))

    def run_cli(self, collectors, **kwargs):
        out, err = io.BytesIO(), io.BytesIO()
        code = cli.run_read(cache_path=self.cache_path, now=BASE, collectors=collectors,
                            stdout=out, stderr=err, home=self.home, env=self.env, **kwargs)
        return code, out.getvalue(), err.getvalue()

    def test_cache_hit_is_one_line_and_force_refreshes(self):
        self.stale_credentials()
        cache.write_snapshot(self.cache_path, snapshot(
            [make_card(card_id) for card_id in cache.CARD_IDS[:3]]))
        cache.write_meta(self.cache_path, {"codex": {
            "fingerprint": codex.profile_fingerprint(self.home, self.env),
            "snapshotDigest": cache.snapshot_digest(self.cache_path)}})
        calls = []

        def boom():
            calls.append("called")
            raise AssertionError("cache hit")

        code, out, err = self.run_cli({card_id: boom for card_id in cache.CARD_IDS[:3]})
        self.assertEqual((code, err), (0, b""))
        self.assertEqual(out.count(b"\n"), 1)
        self.assertEqual(calls, [])
        self.assertEqual([c["status"] for c in json.loads(out)["cards"]],
                         ["fresh"] * 3 + ["unavailable"])

        forced = []
        code, out, _ = self.run_cli(self.fresh_all(forced), force=True, stream=True)
        self.assertEqual(code, 0)
        self.assertEqual(sorted(forced), sorted(cache.CARD_IDS))
        self.assertEqual(json.loads(out.splitlines()[-1])["generatedAt"],
                         "2026-01-01T00:00:00Z")

    def test_changed_credentials_force_refresh(self):
        self.stale_credentials()
        cache.write_snapshot(self.cache_path, snapshot(
            [make_card(card_id) for card_id in cache.CARD_IDS[:3]]))
        future = BASE.timestamp() + 60
        for relative in (".dsh/.credentials.yaml", ".codex/auth.json"):
            os.utime(self.home / relative, (future, future))
        calls = []
        self.run_cli(self.fresh_all(calls, card_ids=cache.CARD_IDS[:3]))
        self.assertEqual(sorted(calls), ["codex", "deepseek"])

    def test_stream_emits_fast_services_first(self):
        code, out, _ = self.run_cli(self.fresh_all(agy_delay=0.2), stream=True)
        lines = out.splitlines()
        self.assertEqual(code, 0)
        self.assertGreaterEqual(len(lines), 2)
        first = json.loads(lines[0])
        self.assertEqual(first["cards"][0]["status"], "fresh")
        self.assertEqual(first["cards"][2]["status"], "unavailable")
        self.assertIsNone(first["cards"][2]["checkedAt"])
        final = json.loads(lines[-1])
        self.assertEqual([c["status"] for c in final["cards"]], ["fresh"] * 4)

    def test_timeout_does_not_block_other_cards(self):
        with patch.dict(cli.SERVICE_TIMEOUT, {"agy": 0.05}):
            started = time.monotonic()
            code, out, _ = self.run_cli(self.fresh_all(agy_delay=0.5))
        self.assertEqual(code, 0)
        self.assertLess(time.monotonic() - started, 0.4)
        cards = json.loads(out)["cards"]
        self.assertEqual(cards[2]["status"], "error")
        self.assertEqual(cards[2]["errorCode"], "timeout")

    def test_final_bytes_match_cache_and_errors_exit_zero(self):
        code, out, _ = self.run_cli(self.fresh_all())
        self.assertEqual(code, 0)
        parsed = json.loads(out)
        self.assertTrue(all(card["fromCache"] is False for card in parsed["cards"]))
        for card in parsed["cards"]:
            card.pop("fromCache")
        self.assertEqual(parsed, json.loads(self.cache_path.read_bytes()))
        self.assertNotIn(b"fromCache", self.cache_path.read_bytes())
        self.assertIsNotNone(cache.load_snapshot(self.cache_path))

        self.cache_path = self.home / "errors.json"
        errors = {card_id: (lambda card_id=card_id: self.outcome(card_id, "error", "network"))
                  for card_id in cache.CARD_IDS}
        code, out, _ = self.run_cli(errors, force=True)
        self.assertEqual(code, 0)
        self.assertEqual([c["status"] for c in json.loads(out)["cards"]], ["error"] * 4)
        self.assertIsNotNone(cache.load_snapshot(self.cache_path))

    def test_corrupt_cache_recovers(self):
        self.stale_credentials()
        self.cache_path.write_text("{bad", encoding="utf-8")
        code, _, _ = self.run_cli(self.fresh_all())
        self.assertEqual(code, 0)
        self.assertIsNotNone(cache.load_snapshot(self.cache_path))
        code, out, _ = self.run_cli({card_id: (lambda: (_ for _ in ()).throw(AssertionError()))
                                     for card_id in cache.CARD_IDS})
        self.assertEqual(code, 0)
        self.assertEqual(out.count(b"\n"), 1)

    def test_usage_error_and_direct_script_help(self):
        stderr = io.StringIO()
        with redirect_stderr(stderr):
            self.assertEqual(cli.main([]), 2)
        self.assertEqual(stderr.getvalue(), "usage_error\n")
        result = subprocess.run([sys.executable, "-B", str(REPO / "scripts" / "quota" / "cli.py"),
                                 "--help"], capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0)
        self.assertIn(b"usage", result.stdout.lower())

    def test_secret_never_reaches_output_or_cache(self):
        key = "sk-cli-synthetic-secret-999"
        credentials = self.home / ".dsh" / ".credentials.yaml"
        credentials.parent.mkdir(parents=True)
        credentials.write_text("refs:\n  DEEPSEEK_API_KEY: " + key +
                               "\nrecords:\n  nested: []\n", encoding="utf-8")
        body = json.dumps(DEEPSEEK).encode("utf-8")
        calls = []

        def transport(url, headers, timeout, max_bytes):
            calls.append((url, dict(headers)))
            return 200, body

        collectors = {
            "deepseek": lambda: deepseek.collect(home=self.home, env=self.env,
                                                 transport=transport, now=BASE),
            "codex": lambda: cache.Outcome(status="unavailable", error_code="missing_credentials"),
            "agy": lambda: cache.Outcome(status="unavailable", error_code="missing_cli"),
        }
        code, out, err = self.run_cli(collectors)
        self.assertEqual(code, 0)
        self.assertIn(key, calls[0][1]["Authorization"])
        for blob in (out, err, self.cache_path.read_bytes()):
            self.assertNotIn(key.encode("utf-8"), blob)
