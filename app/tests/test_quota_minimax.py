"""Offline tests for MiniMax Token Plan credentials, parsing and cache."""

import io
import json
import sys
import time
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))
from quota import cache, cli, codex, http_client, minimax
from quota_test_support import CARD_IDS, QUOTAS

from minimax_test_support import (
    Base, Fake, NOW, STAMP, KEY, OTHER, ORDINARY, START, FIVE_H, DAY, WEEK)

class SelectTests(Base):
    def test_priority_sources_and_rejections(self):
        self.assertEqual(minimax.select_credential(self.home, dict(
            self.env, MINIMAX_TOKEN_PLAN_API_KEY=OTHER))[0].key, KEY)
        env = {"HOME": str(self.home), "MINIMAX_TOKEN_PLAN_API_KEY": OTHER,
               "MINIMAX_REGION": "cn"}
        self.assertEqual(minimax.select_credential(self.home, env)[0].key, OTHER)
        self.refs("refs:\n  MINIMAX_CODING_API_KEY: " + KEY + "\n")
        self.assertEqual(minimax.select_credential(self.home, env)[0].source,
                         "environment")
        credential, error = minimax.select_credential(
            self.home, {"HOME": str(self.home), "MINIMAX_REGION": "cn"})
        self.assertEqual((credential.key, credential.source, error), (KEY, "dsh", None))
        self.assertNotIn(KEY, repr(credential))
        self.refs("refs: {}\n")
        env = {"HOME": str(self.home), "MINIMAX_API_KEY": KEY, "MINIMAX_REGION": "cn"}
        self.assertEqual(minimax.select_credential(self.home, env)[0].key, KEY)
        for value, code in ((ORDINARY, "unsupported_auth"),
                            ("${MINIMAX_API_KEY}", "unsupported_auth"),
                            ("sk-cp-placeholder-0001", "unsupported_auth")):
            self.assertEqual(minimax.select_credential(
                self.home, {"HOME": str(self.home), "MINIMAX_API_KEY": value,
                            "MINIMAX_REGION": "cn"})[1], code)
        self.assertEqual(minimax.select_credential(
            self.home, {"HOME": str(self.home)})[1], "missing_credentials")

    def test_region_host_mapping_and_conflicts(self):
        def code(env):
            return minimax.select_credential(self.home, env)[1]

        base = {"HOME": str(self.home), "MINIMAX_CODING_API_KEY": KEY}
        self.assertEqual(minimax.select_credential(
            self.home, dict(base, MINIMAX_REGION="global"))[0].region, "global")
        self.assertEqual(minimax.select_credential(
            self.home, dict(base, MINIMAX_API_HOST="https://www.minimax.cn"))[0].region, "cn")
        self.assertEqual(minimax.select_credential(
            self.home, dict(base, MINIMAX_API_HOST="api.minimax.io"))[0].region, "global")
        for env in (dict(base, MINIMAX_REGION="cn", MINIMAX_API_HOST="https://www.minimax.io"),
                    dict(base, MINIMAX_API_HOST="https://agent.minimaxi.com"),
                    dict(base, MINIMAX_API_HOST="https://www.minimax.io/v1"),
                    dict(base, MINIMAX_REGION="bad"), dict(base)):
            self.assertEqual(code(env), "non_official_config")


class HttpTests(Base):
    def test_targets_headers_and_success(self):
        for region, host in (("cn", "www.minimax.cn"), ("global", "www.minimax.io")):
            with self.subTest(region=region):
                env = dict(self.env, MINIMAX_REGION=region)
                transport = Fake({"base_resp": {"status_code": 0},
                                  "model_remains": [{"model_name": "MiniMax-M2",
                                                     "current_interval_status": 1,
                                                     "current_interval_remaining_percent": 50}]})
                outcome = minimax.collect(home=self.home, env=env,
                                          transport=transport, now=NOW)
                self.assertEqual((outcome.status, outcome.source),
                                 ("fresh", "minimaxTokenPlan"))
                self.assertEqual(transport.calls[0][0], minimax.URLS[region])
                headers = transport.calls[0][1]
                self.assertEqual(headers["Authorization"], "Bearer " + KEY)
                self.assertNotIn("Cookie", headers)
                self.assertNotIn("GroupId", headers)
                self.assertEqual(transport.calls[0][2], 10.0)
                self.assertNotIn(KEY, json.dumps(outcome.data))

    def test_business_and_http_errors(self):
        cases = [
            (Fake({"base_resp": {"status_code": 1004}}), "auth_failed"),
            (Fake({}, status=401), "auth_failed"),
            (Fake({}, status=403), "auth_failed"),
            (Fake({}, status=429), "rate_limited"),
            (Fake({}, status=500), "upstream"),
            (Fake(error=http_client.HttpError("network")), "network"),
            (Fake(error=http_client.HttpError("timeout")), "timeout"),
        ]
        for transport, code in cases:
            outcome = minimax.collect(home=self.home, env=self.env,
                                      transport=transport, now=NOW)
            self.assertEqual((outcome.status, outcome.error_code), ("error", code))
            self.assertNotIn(KEY, repr(outcome))
        bad = minimax.collect(home=self.home, env=self.env,
                              transport=Fake({"model_remains": []}), now=NOW)
        self.assertEqual(bad.error_code, "invalid_response")


def entry(**values):
    base = {"model_name": "MiniMax-M2", "start_time": START, "end_time": START + FIVE_H,
            "current_interval_status": 1, "current_interval_remaining_percent": 60,
            "current_interval_total_count": 100, "current_interval_usage_count": 40,
            "weekly_start_time": START, "weekly_end_time": START + WEEK,
            "current_weekly_status": 1, "current_weekly_remaining_percent": 30,
            "weekly_boost_permille": 2000}
    base.update(values)
    return base


def parsed(**values):
    return minimax.parse_usage({"model_remains": [entry(**values)]}, NOW)


class ParseTests(unittest.TestCase):
    def test_durations_and_resets(self):
        data = parsed()
        windows = {item["id"]: item for item in data["groups"][0]["windows"]}
        self.assertEqual(windows["interval"]["durationSeconds"], 18000)
        self.assertEqual(windows["weekly"]["durationSeconds"], 604800)
        self.assertEqual(windows["interval"]["resetsAt"], "2026-01-01T05:00:00Z")
        self.assertEqual(windows["weekly"]["resetsAt"], "2026-01-08T00:00:00Z")
        day = parsed(start_time=START, end_time=START + DAY,
                     weekly_start_time=None, weekly_end_time=None,
                     current_weekly_status=None)
        self.assertEqual(day["groups"][0]["windows"][0]["durationSeconds"], 86400)
        weekly = parsed(start_time=None, end_time=None,
                        current_interval_status=None,
                        current_interval_remaining_percent=None,
                        current_interval_total_count=None,
                        current_interval_usage_count=None)
        self.assertEqual([w["id"] for w in weekly["groups"][0]["windows"]], ["weekly"])
        self.assertEqual(weekly["groups"][0]["windows"][0]["durationSeconds"], 604800)
        fallback = parsed(start_time=None, end_time=0, remains_time=60000,
                          weekly_start_time=None, weekly_end_time=None,
                          current_weekly_status=None)
        self.assertEqual(fallback["groups"][0]["windows"][0]["resetsAt"],
                         "2026-01-01T00:01:00Z")

    def test_counts_explanations(self):
        percent = parsed(current_interval_remaining_percent=50,
                         current_interval_total_count=None,
                         current_interval_usage_count=None)
        window = percent["groups"][0]["windows"][0]
        self.assertEqual((window["remainingCount"], window["totalCount"]), (None, None))
        old = parsed(current_interval_remaining_percent=None,
                     current_interval_total_count=100,
                     current_interval_usage_count=30)
        window = old["groups"][0]["windows"][0]
        self.assertEqual((window["remainingPercent"], window["remainingCount"],
                          window["totalCount"]), (30, 30, 100))
        new = parsed(current_interval_remaining_percent=70,
                     current_interval_total_count=100,
                     current_interval_usage_count=30)
        window = new["groups"][0]["windows"][0]
        self.assertEqual((window["remainingCount"], window["totalCount"]), (70, 100))
        ambiguous = parsed(current_interval_remaining_percent=50,
                           current_interval_total_count=100,
                           current_interval_usage_count=49)
        window = ambiguous["groups"][0]["windows"][0]
        self.assertEqual((window["remainingPercent"], window["remainingCount"],
                          window["totalCount"]), (50, None, None))

    def test_states_missing_unlimited_exhausted_and_kinds(self):
        missing = parsed(current_interval_status=3, current_weekly_status=3,
                         current_interval_total_count=0, current_weekly_total_count=0)
        group = missing["groups"][0]
        self.assertEqual((group["available"], group["windows"]), (False, []))
        unlimited = parsed(current_interval_status=3,
                           current_interval_remaining_percent=100,
                           current_interval_total_count=1,
                           current_interval_usage_count=0)
        window = unlimited["groups"][0]["windows"][0]
        self.assertEqual(window["limitState"], "unlimited")
        self.assertIsNone(window["remainingPercent"])
        self.assertIsNone(window["resetsAt"])
        exhausted = parsed(current_interval_status=2,
                           current_interval_remaining_percent=None,
                           current_interval_total_count=0,
                           current_interval_usage_count=0)
        self.assertEqual(exhausted["groups"][0]["windows"][0]["remainingPercent"], 0)
        boost = parsed()["groups"][0]["windows"][1]["boostPermille"]
        self.assertEqual(boost, 2000)
        for name, kind in (("MiniMax-Text-01", "text"), ("MiniMax-VL-01", "image"),
                           ("speech-02", "speech"), ("Hailuo-video-01", "video"),
                           ("forged;drop", "other")):
            data = parsed(model_name=name)
            self.assertEqual(data["groups"][0]["kind"], kind)
            self.assertNotIn(name, json.dumps(data))

    def test_bad_values_and_base_resp(self):
        for value in (True, "50", float("nan"), float("inf"), 101, -1):
            window = parsed(current_interval_remaining_percent=value,
                            current_interval_total_count=None,
                            current_interval_usage_count=None)["groups"][0]["windows"][0]
            self.assertIsNone(window["remainingPercent"])
        for value in (0, -1, True, "1767225600000", 253402300800000):
            window = parsed(end_time=value, remains_time=None)["groups"][0]["windows"][0]
            self.assertIsNone(window["resetsAt"])
        with self.assertRaises(minimax.MinimaxError) as context:
            minimax.parse_usage({"base_resp": {"status_code": 1004}}, NOW)
        self.assertEqual(context.exception.code, "auth_failed")
        for payload in ({"model_remains": []}, {}, {"base_resp": {"status_code": 7}}):
            with self.assertRaises(minimax.MinimaxError):
                minimax.parse_usage(payload, NOW)


class CacheTests(Base):
    def test_fixtures_and_old_cache_migration(self):
        fixture = json.loads((REPO / "app/tests/fixtures/quota-v1-minimax.json")
                             .read_text(encoding="utf-8"))
        loaded = cache.load_snapshot_bytes(json.dumps(fixture).encode("utf-8"))
        self.assertEqual([c["id"] for c in loaded["cards"]], list(CARD_IDS))
        self.assertEqual(loaded["cards"][3]["payload"]["windowGroups"][0]["windows"][0]["label"], "文本 · 周")
        old = json.loads((REPO / "app/tests/fixtures/quota-v1.json")
                         .read_text(encoding="utf-8"))
        loaded = cache.load_snapshot_bytes(json.dumps(old).encode("utf-8"))
        self.assertEqual(loaded["cards"][3]["status"], "unavailable")
        self.assertIsNone(loaded["cards"][3]["payload"])
        for original, clean in zip(old["cards"], loaded["cards"][:3]):
            self.assertEqual(original["sampledAt"], clean["sampledAt"])
            self.assertEqual(original["checkedAt"], clean["checkedAt"])

    def test_schema_pollution_drops_card(self):
        fixture = json.loads((REPO / "app/tests/fixtures/quota-v1-minimax.json")
                             .read_text(encoding="utf-8"))
        card = fixture["cards"][3]
        cases = [("groups", []), ("groups", [{"id": "g", "kind": "text",
                                              "available": True, "windows": []}])]
        for group_key, value in cases:
            with self.subTest(key=group_key):
                bad = json.loads(json.dumps(card))
                bad["data"][group_key] = value
                loaded = cache.load_snapshot_bytes(cache.serialize({
                    "schemaVersion": 1, "generatedAt": STAMP, "cards": [bad]}))
                self.assertEqual({c["id"]: c for c in loaded["cards"]}["minimax"]["status"],
                                 "unavailable")
        bad = json.loads(json.dumps(card))
        bad["data"]["groups"][0]["windows"][0]["resetsAt"] = "not-a-date"
        loaded = cache.load_snapshot_bytes(cache.serialize({
            "schemaVersion": 1, "generatedAt": STAMP, "cards": [bad]}))
        self.assertEqual({c["id"]: c for c in loaded["cards"]}["minimax"]["payload"], None)

    def test_ttl(self):
        card = {"id": "minimax", "status": "fresh", "sampledAt": STAMP}
        self.assertTrue(cache.is_cache_valid(card, NOW))
        self.assertFalse(cache.is_cache_valid(card, NOW + timedelta(seconds=300)))


class CliTests(Base):
    def test_cache_meta_from_cache_force_and_no_secret(self):
        code, out, err = self.run_cli(self.collectors())
        self.assertEqual((code, err), (0, b""))
        meta = cache.load_meta(self.cache_path)
        self.assertEqual(meta["minimax"]["profile"],
                         minimax.profile_digest("cn", KEY))
        self.assertEqual(meta["minimax"]["snapshotDigest"],
                         cache.snapshot_digest(self.cache_path))
        for blob in (out, err, self.cache_path.read_bytes(),
                     cache.meta_path(self.cache_path).read_bytes()):
            self.assertNotIn(KEY.encode("utf-8"), blob)
        boom = {cid: (lambda: (_ for _ in ()).throw(AssertionError()))
                for cid in CARD_IDS}
        code, out, _ = self.run_cli(boom)
        self.assertEqual(code, 0)
        self.assertTrue(all(c["fromCache"] for c in json.loads(out)["cards"]))
        code, out, _ = self.run_cli(self.collectors(), force=True)
        self.assertEqual(code, 0)
        self.assertTrue(all(not c["fromCache"] for c in json.loads(out)["cards"]))

    def test_same_profile_error_stale_and_switch_clear(self):
        self.run_cli(self.collectors())
        stale = self.collectors({cid: "fresh" for cid in CARD_IDS})
        stale["minimax"] = lambda: self.outcome("minimax", "error", "network")
        code, out, _ = self.run_cli(stale, force=True)
        card = json.loads(out)["cards"][3]
        self.assertEqual((code, card["status"], card["errorCode"]), (0, "stale", "network"))
        self.assertEqual(card["payload"]["windowGroups"][0]["windows"][0]["label"], "文本 · 周")

        self.run_cli(self.collectors())
        self.env["MINIMAX_CODING_API_KEY"] = OTHER
        cleared = self.collectors({cid: "fresh" for cid in CARD_IDS})
        cleared["minimax"] = lambda: self.outcome("minimax", "error", "network")
        code, out, _ = self.run_cli(cleared)
        card = json.loads(out)["cards"][3]
        self.assertEqual((code, card["status"], card["payload"]), (0, "error", None))

        self.env["MINIMAX_CODING_API_KEY"] = KEY
        self.run_cli(self.collectors())
        self.env["MINIMAX_REGION"] = "global"
        cleared = self.collectors({cid: "fresh" for cid in CARD_IDS})
        cleared["minimax"] = lambda: self.outcome("minimax", "error", "network")
        code, out, _ = self.run_cli(cleared)
        self.assertIsNone(json.loads(out)["cards"][3]["payload"])

    def test_corrupt_meta_clears_and_three_card_migration(self):
        self.run_cli(self.collectors())
        cache.meta_path(self.cache_path).write_text("{bad", encoding="utf-8")
        partial = self.collectors({cid: "fresh" for cid in CARD_IDS})
        partial["minimax"] = lambda: self.outcome("minimax", "error", "network")
        code, out, _ = self.run_cli(partial)
        self.assertIsNone(json.loads(out)["cards"][3]["payload"])

        self.run_cli(self.collectors())
        self.cache_path.write_bytes((REPO / "app/tests/fixtures/quota-v1.json").read_bytes())
        code, out, _ = self.run_cli(partial)
        self.assertIsNone(json.loads(out)["cards"][3]["payload"])

        old = (REPO / "app/tests/fixtures/quota-v1.json").read_bytes()
        self.cache_path.write_bytes(old)
        cache.write_meta(self.cache_path, {"codex": {
            "fingerprint": codex.profile_fingerprint(self.home, self.env),
            "snapshotDigest": cache.digest_bytes(old)}})
        calls = []
        code, out, _ = self.run_cli(
            {"minimax": lambda: (calls.append("minimax"), self.outcome("minimax"))[1]})
        self.assertEqual((code, calls), (0, ["minimax"]))
        final = json.loads(out)
        self.assertEqual([c["id"] for c in final["cards"]], list(CARD_IDS))
        self.assertEqual(final["cards"][3]["status"], "fresh")

    def test_inflight_old_minimax_stays_from_cache(self):
        self.run_cli(self.collectors())

        def slow():
            time.sleep(0.4)
            return self.outcome("minimax")
        collectors = {cid: (lambda cid=cid: self.outcome(cid))
                      for cid in CARD_IDS[:3]}
        collectors["minimax"] = slow
        tags = []
        with patch.object(type(QUOTAS["minimax"]), "quota_timeout", 0.15), \
                patch.object(cli.procguard, "terminate_tag",
                             side_effect=lambda tag: tags.append(tag)):
            code, out, _ = self.run_cli(collectors, force=True, stream=True)
        self.assertEqual(code, 0)
        lines = out.decode("utf-8").splitlines()
        self.assertTrue(json.loads(lines[0])["cards"][3]["fromCache"])
        final = json.loads(lines[-1])["cards"][3]
        self.assertEqual((final["fromCache"], final["status"],
                          final["errorCode"]), (False, "stale", "timeout"))
        self.assertEqual(tags, ["minimax"])

    def test_fourth_timeout_streams_and_only_reaps_minimax(self):
        self.assertEqual(QUOTAS["minimax"].quota_timeout, 13.0)

        def slow():
            time.sleep(0.4)
            return self.outcome("minimax")
        collectors = {"deepseek": lambda: self.outcome("deepseek"),
                      "codex": lambda: self.outcome("codex"),
                      "agy": lambda: self.outcome("agy"), "minimax": slow}
        tags = []
        with patch.object(type(QUOTAS["minimax"]), "quota_timeout", 0.15), \
                patch.object(cli.procguard, "terminate_tag",
                             side_effect=lambda tag: tags.append(tag)):
            code, out, _ = self.run_cli(collectors, force=True, stream=True)
        self.assertEqual(code, 0)
        lines = out.decode("utf-8").splitlines()
        self.assertGreaterEqual(len(lines), 2)
        self.assertEqual(json.loads(lines[-1])["cards"][3]["errorCode"], "timeout")
        self.assertEqual(tags, ["minimax"])


if __name__ == "__main__":
    unittest.main()
