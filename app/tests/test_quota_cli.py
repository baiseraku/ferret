"""Offline quota CLI, scheduling and process cleanup tests."""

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
from types import SimpleNamespace
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))
from quota import cache, cli, codex, deepseek, http_client
from quota_test_support import CARD_IDS, QUOTAS, write_fixture
from remote_mcp.agents.quota_component import QuotaComponent

from test_quota_cache import BASE, DATA, DEEPSEEK, SOURCE, make_card, snapshot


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
        return {card_id: make(card_id) for card_id in (card_ids or CARD_IDS)}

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
        write_fixture(self.cache_path, snapshot(
            [make_card(card_id) for card_id in CARD_IDS[:3]]))
        cache.write_meta(self.cache_path, {"codex": {
            "fingerprint": codex.profile_fingerprint(self.home, self.env),
            "snapshotDigest": cache.snapshot_digest(self.cache_path)}})
        calls = []

        def boom():
            calls.append("called")
            raise AssertionError("cache hit")

        code, out, err = self.run_cli({card_id: boom for card_id in CARD_IDS[:3]})
        self.assertEqual((code, err), (0, b""))
        self.assertEqual(out.count(b"\n"), 1)
        self.assertEqual(calls, [])
        cards = json.loads(out)["cards"]
        self.assertEqual([c["status"] for c in cards], ["fresh"] * 3 + ["unavailable"])
        self.assertEqual(cards[1]["emptyMessage"], "暂无额度窗口")

        forced = []
        code, out, _ = self.run_cli(self.fresh_all(forced), force=True, stream=True)
        self.assertEqual(code, 0)
        self.assertEqual(sorted(forced), sorted(CARD_IDS))
        self.assertEqual(json.loads(out.splitlines()[-1])["generatedAt"],
                         "2026-01-01T00:00:00Z")

    def test_changed_credentials_force_refresh(self):
        self.stale_credentials()
        write_fixture(self.cache_path, snapshot(
            [make_card(card_id) for card_id in CARD_IDS[:3]]))
        future = BASE.timestamp() + 60
        for relative in (".dsh/.credentials.yaml", ".codex/auth.json"):
            os.utime(self.home / relative, (future, future))
        calls = []
        self.run_cli(self.fresh_all(calls, card_ids=CARD_IDS[:3]))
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
        with patch.object(type(QUOTAS["agy"]), "quota_timeout", 0.05):
            started = time.monotonic()
            code, out, _ = self.run_cli(self.fresh_all(agy_delay=0.5))
        self.assertEqual(code, 0)
        self.assertLess(time.monotonic() - started, 0.4)
        cards = json.loads(out)["cards"]
        self.assertEqual(cards[2]["status"], "error")
        self.assertEqual(cards[2]["errorCode"], "timeout")

    def test_more_than_eight_collectors_all_run_with_a_bounded_pool(self):
        ids = [f"synthetic-{index}" for index in range(10)]
        adapters = {key: QuotaComponent(SimpleNamespace(id=key, display_name=key)) for key in ids}

        def collect():
            return cache.Outcome(status="fresh", source="synthetic", payload={})

        executor = cli.concurrent.futures.ThreadPoolExecutor
        with patch.object(cache, "quota_adapters", return_value=adapters), \
                patch.object(cli.concurrent.futures, "ThreadPoolExecutor", wraps=executor) as pool:
            code, out, err = self.run_cli(dict.fromkeys(ids, collect))
        pool.assert_called_once_with(max_workers=8)
        self.assertEqual((code, err), (0, b""))
        cards = json.loads(out)["cards"]
        self.assertEqual([card["id"] for card in cards], ids)
        self.assertEqual([card["status"] for card in cards], ["fresh"] * len(ids))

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
                  for card_id in CARD_IDS}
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
                                     for card_id in CARD_IDS})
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
