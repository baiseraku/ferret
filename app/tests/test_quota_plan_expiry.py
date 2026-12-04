"""Offline tests for Codex subscription expiry/renewal metadata."""

import base64
import io
import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))
from quota import cache, cli, codex, http_client

NOW = datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
STAMP = cache.rfc3339(NOW)
ACCESS = "synthetic-access-token"
ACCOUNT = "acct-synthetic-secret"
EMAIL = "synthetic@example.invalid"
SUBJECT = "subject-synthetic-secret"
TOKEN_UNTIL = "2026-02-03T12:34:56.789+00:00"
TOKEN_EXPECTED = "2026-02-03T12:34:56Z"
EXPIRES = "2026-02-03T12:34:56+00:00"
RENEWS = "2026-02-01T00:00:00.500Z"


def b64(value):
    raw = json.dumps(value, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def make_token(until=TOKEN_UNTIL):
    payload = {
        "email": EMAIL, "sub": SUBJECT, "account_id": ACCOUNT,
        "https://api.openai.com/auth": {
            "chatgpt_subscription_active_until": until,
            "chatgpt_account_id": ACCOUNT},
    }
    return ".".join([b64({"alg": "none", "typ": "JWT"}), b64(payload),
                     "synthetic-signature"])


def write_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


class Routed:
    def __init__(self, usage, check=None, usage_error=None, check_error=None,
                 check_status=200):
        self.usage = usage
        self.check = check
        self.usage_error = usage_error
        self.check_error = check_error
        self.check_status = check_status
        self.calls = []

    def __call__(self, url, headers, timeout, max_bytes):
        self.calls.append((url, dict(headers), timeout, max_bytes))
        if url == codex.USAGE_URL:
            if self.usage_error is not None:
                raise self.usage_error
            return 200, json.dumps(self.usage).encode("utf-8")
        if url == codex.ACCOUNTS_URL:
            if self.check_error is not None:
                raise self.check_error
            body = self.check
            if not isinstance(body, bytes):
                body = json.dumps(body if body is not None else {"accounts": {}}).encode("utf-8")
            return self.check_status, body
        raise AssertionError("unexpected URL " + url)


class Base(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.home = Path(self._temp.name)
        self.root = self.home / "codex"
        self.auth = self.root / "auth.json"
        self.env = {"HOME": str(self.home), "PATH": "/usr/bin:/bin",
                    "CODEX_HOME": str(self.root)}
        self.write_auth()

    def write_auth(self, token=make_token()):
        tokens = {"access_token": ACCESS, "account_id": ACCOUNT}
        if token is not None:
            tokens["id_token"] = token
        write_json(self.auth, {"auth_mode": "chatgpt", "tokens": tokens})

    def usage(self):
        return {"plan_type": "plus", "rate_limit": {"primary_window": {
            "used_percent": 20, "limit_window_seconds": 18000,
            "reset_at": 1767225600}}}

    def accounts(self, expires=EXPIRES, renews=RENEWS, cancels=None,
                 active=True, will_renew=True):
        return {"accounts": {
            "other-account": {"entitlement": {
                "expires_at": "2027-01-01T00:00:00Z", "renews_at": None,
                "cancels_at": None, "has_active_subscription": True},
                "last_active_subscription": {"will_renew": True}},
            ACCOUNT: {"entitlement": {
                "expires_at": expires, "renews_at": renews,
                "cancels_at": cancels, "has_active_subscription": active},
                "last_active_subscription": {"will_renew": will_renew}},
        }}

    def collect(self, transport):
        return codex.collect(home=self.home, env=self.env,
                            transport=transport, now=NOW)

    def add_session(self):
        path = self.root / "sessions" / "2026" / "01" / "01" / "rollout-a.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        line = {"timestamp": "2025-12-31T23:58:00Z", "type": "event_msg",
                "payload": {"type": "token_count", "rate_limits": {
                    "plan_type": "plus",
                    "primary": {"used_percent": 40, "window_minutes": 300,
                                "resets_at": 1767276000},
                    "secondary": None}}}
        path.write_text(json.dumps(line) + "\n", encoding="utf-8")


class CheckTests(Base):
    def test_auto_renew_and_request_shape(self):
        transport = Routed(self.usage(), self.accounts())
        outcome = self.collect(transport)
        self.assertEqual((outcome.status, outcome.source), ("fresh", "codexUsage"))
        data = outcome.data
        self.assertEqual(data["subscriptionExpiresAt"], "2026-02-03T12:34:56Z")
        self.assertEqual(data["subscriptionRenewsAt"], "2026-02-01T00:00:00Z")
        self.assertIs(data["subscriptionFromToken"], False)
        self.assertEqual(len(transport.calls), 2)
        url, headers, timeout, _ = transport.calls[1]
        self.assertEqual(url, codex.ACCOUNTS_URL)
        self.assertEqual(timeout, codex.ACCOUNTS_TIMEOUT)
        self.assertEqual(headers["Authorization"], "Bearer " + ACCESS)
        self.assertEqual(headers["ChatGPT-Account-Id"], ACCOUNT)
        self.assertNotIn("Cookie", headers)

    def test_cancels_or_unconfirmed_renewal_only_expiry(self):
        cases = [
            {"cancels": "2026-01-15T00:00:00Z"},
            {"active": False},
            {"will_renew": False},
            {"renews": "not-a-date"},
        ]
        for kwargs in cases:
            with self.subTest(**kwargs):
                outcome = self.collect(Routed(self.usage(), self.accounts(**kwargs)))
                self.assertEqual(outcome.data["subscriptionExpiresAt"],
                                 "2026-02-03T12:34:56Z")
                self.assertIsNone(outcome.data["subscriptionRenewsAt"])
                self.assertIs(outcome.data["subscriptionFromToken"], False)

    def test_check_failures_fall_back_to_token(self):
        cases = [
            Routed(self.usage(), check_error=http_client.HttpError("timeout")),
            Routed(self.usage(), {"detail": "fail"}, check_status=500),
            Routed(self.usage(), b"not-json"),
            Routed(self.usage(), {"accounts": {}}),
            Routed(self.usage(), self.accounts(expires="not-a-date")),
        ]
        for transport in cases:
            with self.subTest(calls=len(transport.calls)):
                outcome = self.collect(transport)
                self.assertEqual(outcome.status, "fresh")
                self.assertTrue(outcome.data["windows"])
                self.assertEqual(outcome.data["subscriptionExpiresAt"], TOKEN_EXPECTED)
                self.assertIsNone(outcome.data["subscriptionRenewsAt"])
                self.assertIs(outcome.data["subscriptionFromToken"], True)

    def test_session_fallback_includes_token_expiry(self):
        self.add_session()
        transport = Routed(self.usage(),
                           usage_error=http_client.HttpError("auth_failed", 401))
        outcome = self.collect(transport)
        self.assertEqual((outcome.status, outcome.source), ("stale", "codexSession"))
        self.assertEqual(outcome.data["subscriptionExpiresAt"], TOKEN_EXPECTED)
        self.assertIsNone(outcome.data["subscriptionRenewsAt"])
        self.assertIs(outcome.data["subscriptionFromToken"], True)
        self.assertEqual(len(transport.calls), 1)

    def test_missing_or_bad_token(self):
        for token in (None, make_token("not-a-date")):
            with self.subTest(token=token is None):
                self.write_auth(token)
                outcome = self.collect(Routed(
                    self.usage(), check_error=http_client.HttpError("network")))
                self.assertEqual(outcome.status, "fresh")
                self.assertIsNone(outcome.data["subscriptionExpiresAt"])
                self.assertIsNone(outcome.data["subscriptionRenewsAt"])
                self.assertIsNone(outcome.data["subscriptionFromToken"])


class CacheTests(Base):
    def card(self, data):
        return {"id": "codex", "status": "fresh", "source": "codexUsage",
                "sampledAt": STAMP, "checkedAt": STAMP,
                "errorCode": None, "data": data}

    def snapshot(self, data):
        return {"schemaVersion": 1, "generatedAt": STAMP,
                "cards": [self.card(data)]}

    def valid_data(self):
        return {"plan": "plus", "windows": [{
            "id": "primary", "durationSeconds": 18000,
            "remainingPercent": 80, "resetsAt": None}],
            "sessionAccountVerified": None,
            "subscriptionExpiresAt": "2026-02-03T12:34:56Z",
            "subscriptionRenewsAt": "2026-02-01T00:00:00Z",
            "subscriptionFromToken": False}

    def test_round_trip_and_old_cache(self):
        raw = cache.serialize(self.snapshot(self.valid_data()))
        loaded = cache.load_snapshot_bytes(raw)
        by_id = {card["id"]: card for card in loaded["cards"]}
        self.assertEqual(by_id["codex"]["data"]["subscriptionExpiresAt"],
                         "2026-02-03T12:34:56Z")
        old = self.valid_data()
        for key in ("subscriptionExpiresAt", "subscriptionRenewsAt",
                    "subscriptionFromToken"):
            old.pop(key)
        loaded = cache.load_snapshot_bytes(cache.serialize(self.snapshot(old)))
        by_id = {card["id"]: card for card in loaded["cards"]}
        data = by_id["codex"]["data"]
        self.assertIsNone(data["subscriptionExpiresAt"])
        self.assertIsNone(data["subscriptionRenewsAt"])
        self.assertIsNone(data["subscriptionFromToken"])

    def test_polluted_values_drop_card(self):
        cases = [
            ("subscriptionExpiresAt", "2026-02-03T12:34:56+00:00"),
            ("subscriptionExpiresAt", "not-a-date"),
            ("subscriptionExpiresAt", 123),
            ("subscriptionRenewsAt", "2026-02-01T00:00:00.500Z"),
            ("subscriptionFromToken", 1),
            ("subscriptionFromToken", "true"),
        ]
        for key, value in cases:
            with self.subTest(key=key, value=value):
                data = self.valid_data()
                data[key] = value
                loaded = cache.load_snapshot_bytes(cache.serialize(self.snapshot(data)))
                card = {item["id"]: item for item in loaded["cards"]}["codex"]
                self.assertEqual(card["status"], "unavailable")
                self.assertIsNone(card["data"])


class LeakTests(Base):
    def outcomes(self):
        deep = cache.Outcome(
            status="fresh", source="deepseekOfficial", credential_source="dsh",
            sampled_at=STAMP, data={"available": False, "balances": []})
        agy = cache.Outcome(
            status="fresh", source="agyUsage", sampled_at=STAMP,
            data={"groups": [{"id": "gemini", "buckets": [{
                "id": "weekly", "durationSeconds": 604800,
                "remainingPercent": 50, "resetsAt": None}]}]})
        return {"deepseek": lambda: deep, "agy": lambda: agy}

    def test_secrets_never_reach_output_or_cache(self):
        token = make_token()
        self.write_auth(token)
        transport = Routed(self.usage(), self.accounts())
        cache_path = self.home / "quota-cache.json"
        collectors = self.outcomes()
        collectors["codex"] = lambda: self.collect(transport)
        out, err = io.BytesIO(), io.BytesIO()
        code = cli.run_read(now=NOW, cache_path=cache_path, collectors=collectors,
                            stdout=out, stderr=err, home=self.home, env=self.env)
        self.assertEqual((code, err.getvalue()), (0, b""))
        blobs = [out.getvalue(), err.getvalue(), cache_path.read_bytes(),
                 cache.meta_path(cache_path).read_bytes()]
        for value in (token, ACCESS, EMAIL, SUBJECT, ACCOUNT):
            for blob in blobs:
                self.assertNotIn(value.encode("utf-8"), blob)
        payload = json.loads(out.getvalue())
        self.assertEqual(payload["cards"][1]["data"]["subscriptionExpiresAt"],
                         "2026-02-03T12:34:56Z")


if __name__ == "__main__":
    unittest.main()
