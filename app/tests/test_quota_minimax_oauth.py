"""Offline tests for MiniMax Code OAuth credential discovery and routing."""

import io
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))
from quota import cache, cli, http_client, minimax, minimax_auth
from quota_test_support import CARD_IDS
from minimax_test_support import DEEP, CODEX, AGY, MINI, NOW, STAMP, write_text

NOW_MS = int(NOW.timestamp() * 1000)
TOKEN = "synthetic-oauth-access-token-0001"
REFRESH = "synthetic-oauth-refresh-token-0001"
DYNAMIC = "dynamic-record-key-synthetic-0001"
CLIENT = "client-synthetic-0001"
AUDIENCE = "audience-synthetic-0001"
KEY = "sk-cp-synthetic-key-0001"
PAYLOAD = {"base_resp": {"status_code": 0}, "model_remains": [{
    "model_name": "MiniMax-M2",
    "start_time": 1767225600000, "end_time": 1767243600000,
    "current_interval_status": 1, "current_interval_remaining_percent": 50,
    "weekly_start_time": 1767225600000, "weekly_end_time": 1767830400000,
    "current_weekly_status": 1, "current_weekly_remaining_percent": 50,
}]}


class Fake:
    def __init__(self, payload=PAYLOAD, status=200):
        self.payload = payload
        self.status = status
        self.calls = []

    def __call__(self, url, headers, timeout=10, max_bytes=None, **kwargs):
        self.calls.append((url, dict(headers), timeout))
        return self.status, json.dumps(self.payload).encode("utf-8")


class Base(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.home = Path(self._temp.name)
        self.root = self.home / ".minimax"
        self.cache_path = self.home / "quota-cache.json"
        self.env = {"HOME": str(self.home), "PATH": "/usr/bin:/bin"}
        write_text(self.home / ".dsh" / ".credentials.yaml",
                   "refs:\n  DEEPSEEK_API_KEY: sk-synthetic\n")
        write_text(self.home / ".codex" / "auth.json", "{}")
        old = NOW.timestamp() - 3600
        os.utime(self.home / ".dsh" / ".credentials.yaml", (old, old))
        os.utime(self.home / ".codex" / "auth.json", (old, old))

    def write_region(self, region="cn", token=TOKEN, client=CLIENT,
                     audience=AUDIENCE, generation=7, expires=NOW_MS + 3600000,
                     status="authenticated", build="prod", token_type="Bearer"):
        base = (self.root / "auth" / "prod" / region / "mcode-public")
        state = {"schemaVersion": 2, "status": status, "storeKind": "file",
                 "clientId": client, "audience": audience, "buildEnv": build,
                 "region": region, "generation": generation,
                 "expiresAtMs": expires, "scopes": []}
        record = {"schemaVersion": 1, "accessToken": token, "refreshToken": REFRESH,
                  "tokenType": token_type, "clientId": client,
                  "audience": audience, "generation": generation,
                  "expiresAtMs": expires, "scopes": []}
        write_text(base / "auth-state.json", json.dumps(state))
        write_text(base / "auth.json", json.dumps(
            {"schemaVersion": 1, "records": {DYNAMIC: record}}))
        return base

    def outcome(self, card_id, status="fresh", error=None):
        data = {"deepseek": DEEP, "codex": CODEX, "agy": AGY, "minimax": MINI}[card_id]
        return cache.Outcome(
            status=status,
            source={"deepseek": "deepseekOfficial", "codex": "codexUsage",
                    "agy": "agyUsage", "minimax": "minimaxTokenPlan"}[card_id]
            if status in ("fresh", "stale") else None,
            credential_source="dsh" if card_id == "deepseek" else None,
            sampled_at=STAMP if status in ("fresh", "stale") else None,
            error_code=error,
            data=data if status in ("fresh", "stale") else None)

    def collectors(self, minimax_result=None):
        result = {cid: (lambda cid=cid: self.outcome(cid))
                  for cid in CARD_IDS if cid != "minimax"}
        result["minimax"] = minimax_result or (lambda: self.outcome("minimax"))
        return result

    def run_cli(self, collectors, **kwargs):
        out, err = io.BytesIO(), io.BytesIO()
        code = cli.run_read(now=NOW, cache_path=self.cache_path, collectors=collectors,
                            stdout=out, stderr=err, home=self.home, env=self.env, **kwargs)
        return code, out.getvalue(), err.getvalue()


class SelectTests(Base):
    def test_oauth_routes_and_targets(self):
        for disk, region in (("cn", "cn"), ("en", "global")):
            with self.subTest(region=region):
                self.write_region(disk)
                self.env["MINIMAX_REGION"] = region
                credential, error = minimax.select_credential(self.home, self.env, now=NOW)
                self.assertEqual((error, credential.auth_kind, credential.region),
                                 (None, "oauth", region))
                self.assertNotIn(TOKEN, repr(credential))
                transport = Fake()
                outcome = minimax.collect(home=self.home, env=self.env,
                                          transport=transport, now=NOW)
                self.assertEqual(outcome.status, "fresh")
                self.assertEqual(transport.calls[0][0], minimax.OAUTH_URLS[region])
                self.assertEqual(transport.calls[0][1]["Authorization"], "Bearer " + TOKEN)
                self.assertNotIn("Cookie", transport.calls[0][1])
                self.assertNotIn("GroupId", transport.calls[0][1])

    def test_subscription_key_has_priority(self):
        self.write_region("cn")
        self.env.update({"MINIMAX_CODING_API_KEY": KEY, "MINIMAX_REGION": "cn"})
        with patch.object(minimax.minimax_auth, "select_credential",
                          side_effect=AssertionError("OAuth must not be read")):
            credential, error = minimax.select_credential(self.home, self.env, now=NOW)
        self.assertEqual((error, credential.auth_kind), (None, "api_key"))
        transport = Fake()
        minimax.collect(home=self.home, env=self.env, transport=transport, now=NOW)
        self.assertEqual(transport.calls[0][0], minimax.URLS["cn"])

    def test_data_dir_overrides(self):
        custom = self.home / "custom-minimax"
        self.root = custom
        self.write_region("cn")
        self.env["MINIMAX_DATA_DIR"] = str(custom)
        self.assertEqual(minimax.select_credential(self.home, self.env, now=NOW)[0].region, "cn")
        del self.env["MINIMAX_DATA_DIR"]
        self.env["MAVIS_DATA_DIR"] = str(custom)
        self.assertEqual(minimax.select_credential(self.home, self.env, now=NOW)[0].region, "cn")

    def test_both_regions_need_selection(self):
        self.write_region("cn")
        self.write_region("en")
        credential, error = minimax.select_credential(self.home, self.env, now=NOW)
        self.assertEqual((credential, error), (None, "non_official_config"))
        transport = Fake()
        outcome = minimax.collect(home=self.home, env=self.env,
                                  transport=transport, now=NOW)
        self.assertEqual((outcome.status, outcome.error_code),
                         ("unavailable", "non_official_config"))
        self.assertEqual(transport.calls, [])
        self.env["MINIMAX_REGION"] = "global"
        self.assertEqual(minimax.select_credential(self.home, self.env, now=NOW)[0].region,
                         "global")

    def test_expired_and_invalid_states_do_not_request(self):
        cases = [
            ({"expires": NOW_MS - 1}, "auth_failed"),
            ({"status": "expired"}, "auth_failed"),
            ({"build": "dev"}, "non_official_config"),
            ({"token_type": "Basic"}, "auth_failed"),
        ]
        for values, code in cases:
            with self.subTest(values=values):
                for child in self.root.rglob("*"):
                    if child.is_file():
                        child.unlink()
                self.write_region("cn", **values)
                self.env["MINIMAX_REGION"] = "cn"
                credential, error = minimax.select_credential(self.home, self.env, now=NOW)
                self.assertEqual((credential, error), (None, code))
                transport = Fake()
                outcome = minimax.collect(home=self.home, env=self.env,
                                          transport=transport, now=NOW)
                self.assertEqual((outcome.status, outcome.error_code),
                                 ("unavailable" if code == "non_official_config" else "error",
                                  code))
                self.assertEqual(transport.calls, [])


class ErrorTests(Base):
    def test_oauth_1004_is_auth_failed(self):
        self.write_region("cn")
        self.env["MINIMAX_REGION"] = "cn"
        transport = Fake({"base_resp": {"status_code": 1004}})
        outcome = minimax.collect(home=self.home, env=self.env,
                                  transport=transport, now=NOW)
        self.assertEqual((outcome.status, outcome.error_code), ("error", "auth_failed"))
        self.assertEqual(transport.calls[0][0], minimax.OAUTH_URLS["cn"])


class CliTests(Base):
    def test_cli_routes_and_never_leaks_oauth_secrets(self):
        self.write_region("cn")
        self.env["MINIMAX_REGION"] = "cn"
        calls = []

        def fake(url, headers, **kwargs):
            calls.append((url, dict(headers), kwargs.get("timeout")))
            return PAYLOAD

        collectors = {cid: (lambda cid=cid: self.outcome(cid))
                      for cid in CARD_IDS if cid != "minimax"}
        with patch.object(minimax.http_client, "get_json", fake):
            code, out, err = self.run_cli(collectors)
        self.assertEqual((code, err), (0, b""))
        self.assertEqual(calls[0][0], minimax.OAUTH_URLS["cn"])
        self.assertEqual(calls[0][1]["Authorization"], "Bearer " + TOKEN)
        self.assertNotIn("Cookie", calls[0][1])
        payload = json.loads(out)
        self.assertEqual(payload["cards"][3]["status"], "fresh")
        blobs = [out, err, self.cache_path.read_bytes(),
                 cache.meta_path(self.cache_path).read_bytes()]
        for secret in (TOKEN, REFRESH, DYNAMIC, CLIENT, str(self.root)):
            for blob in blobs:
                self.assertNotIn(secret.encode("utf-8"), blob)
        self.assertEqual(cache.load_meta(self.cache_path)["minimax"]["profile"],
                         minimax.select_credential(self.home, self.env, now=NOW)[0].profile)

    def test_account_and_auth_kind_switch_clears_reading(self):
        self.write_region("cn", token=TOKEN, client=CLIENT, generation=7)
        self.env["MINIMAX_REGION"] = "cn"
        self.run_cli(self.collectors())
        self.write_region("cn", token="synthetic-oauth-access-token-0002",
                          client="client-synthetic-0002", generation=8)
        fail = lambda: self.outcome("minimax", "error", "network")
        code, out, _ = self.run_cli(self.collectors(fail))
        card = json.loads(out)["cards"][3]
        self.assertEqual((card["status"], card["payload"]), ("error", None))

        self.env["MINIMAX_CODING_API_KEY"] = KEY
        self.env["MINIMAX_REGION"] = "cn"
        code, out, _ = self.run_cli(self.collectors(fail))
        card = json.loads(out)["cards"][3]
        self.assertEqual((card["status"], card["payload"]), ("error", None))
        self.assertEqual(cache.load_meta(self.cache_path)["minimax"]["profile"],
                         minimax.profile_digest("cn", KEY))

    def test_expired_token_clears_cache_without_http(self):
        self.write_region("cn")
        self.env["MINIMAX_REGION"] = "cn"
        self.run_cli(self.collectors())
        self.write_region("cn", expires=NOW_MS - 1)
        collectors = {cid: (lambda cid=cid: self.outcome(cid))
                      for cid in CARD_IDS if cid != "minimax"}
        transport = Fake()

        def fail(*args, **kwargs):
            raise AssertionError("expired OAuth must not request")

        with patch.object(minimax.http_client, "get_json", fail):
            code, out, _ = self.run_cli(collectors)
        card = json.loads(out)["cards"][3]
        self.assertEqual((card["status"], card["errorCode"], card["payload"]),
                         ("error", "auth_failed", None))
        self.assertEqual(transport.calls, [])


if __name__ == "__main__":
    unittest.main()
