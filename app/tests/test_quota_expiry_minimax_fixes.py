"""Regressions for final Codex date and MiniMax OAuth boundary fixes."""

import base64
import io
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))
from quota import cache, cli, codex, http_client, minimax, minimax_auth
from quota_test_support import CARD_IDS

NOW = datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
STAMP = cache.rfc3339(NOW)
NOW_MS = int(NOW.timestamp() * 1000)
ACCOUNT = "acct-synthetic-fix-1"
ACCESS = "synthetic-access-fix-1"
TOKEN = "synthetic-oauth-fix-access-1"
REFRESH = "synthetic-oauth-fix-refresh-1"
DYNAMIC = "dynamic-record-fix-key-1"
CLIENT = "client-synthetic-fix-1"
AUDIENCE = "audience-synthetic-fix-1"
UNTIL = "2026-02-03T12:34:56Z"
OVERFLOW = "0001-01-01T00:00:00+01:00"


def b64(value):
    raw = json.dumps(value, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def id_token(account=ACCOUNT, until=UNTIL):
    claim = {"chatgpt_subscription_active_until": until}
    if account is not None:
        claim["chatgpt_account_id"] = account
    payload = {"https://api.openai.com/auth": claim,
               "email": "synthetic@example.invalid", "sub": "synthetic-sub"}
    return ".".join([b64({"alg": "none", "typ": "JWT"}), b64(payload),
                     "synthetic-signature"])


def write_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


USAGE = {"plan_type": "plus", "rate_limit": {"primary_window": {
    "used_percent": 20, "limit_window_seconds": 18000, "reset_at": 1767225600}}}


class Routed:
    def __init__(self, usage=USAGE, check=None, usage_error=None, check_error=None):
        self.usage = usage
        self.check = check
        self.usage_error = usage_error
        self.check_error = check_error
        self.calls = []

    def __call__(self, url, headers, timeout, max_bytes):
        self.calls.append(url)
        if url == codex.USAGE_URL:
            if self.usage_error is not None:
                raise self.usage_error
            return 200, json.dumps(self.usage).encode("utf-8")
        if url == codex.ACCOUNTS_URL:
            if self.check_error is not None:
                raise self.check_error
            return 200, json.dumps(self.check or {"accounts": {}}).encode("utf-8")
        raise AssertionError(url)


class CodexBase(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.home = Path(self._temp.name)
        self.root = self.home / "codex"
        self.env = {"HOME": str(self.home), "CODEX_HOME": str(self.root)}

    def write_auth(self, token):
        write_json(self.root / "auth.json", {
            "auth_mode": "chatgpt", "tokens": {
                "access_token": ACCESS, "account_id": ACCOUNT, "id_token": token}})

    def add_session(self):
        path = self.root / "sessions" / "2026" / "01" / "01" / "rollout-a.jsonl"
        line = {"timestamp": "2025-12-31T23:58:00Z", "type": "event_msg",
                "payload": {"type": "token_count", "rate_limits": {
                    "plan_type": "plus",
                    "primary": {"used_percent": 40, "window_minutes": 300,
                                "resets_at": 1767276000},
                    "secondary": None}}}
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(line) + "\n", encoding="utf-8")


class CodexTests(CodexBase):
    def test_overflow_date_keeps_wham_and_session_windows(self):
        self.write_auth(id_token(account=ACCOUNT, until=OVERFLOW))
        outcome = codex.collect(home=self.home, env=self.env,
                                transport=Routed(check_error=http_client.HttpError("network")),
                                now=NOW)
        self.assertEqual((outcome.status, len(outcome.data["windows"])), ("fresh", 1))
        self.assertIsNone(outcome.data["subscriptionExpiresAt"])
        self.assertIsNone(outcome.data["subscriptionFromToken"])
        self.add_session()
        session = codex.collect(
            home=self.home, env=self.env,
            transport=Routed(usage_error=http_client.HttpError("auth_failed", 401)),
            now=NOW)
        self.assertEqual((session.source, len(session.data["windows"])),
                         ("codexSession", 1))
        self.assertIsNone(session.data["subscriptionExpiresAt"])

    def test_jwt_account_mismatch_and_missing_are_dropped(self):
        for claim_account in ("other-account", None):
            with self.subTest(claim_account=claim_account):
                self.write_auth(id_token(account=claim_account))
                outcome = codex.collect(
                    home=self.home, env=self.env,
                    transport=Routed(check_error=http_client.HttpError("network")),
                    now=NOW)
                self.assertEqual(outcome.status, "fresh")
                self.assertIsNone(outcome.data["subscriptionExpiresAt"])
                self.assertIsNone(outcome.data["subscriptionFromToken"])
        self.add_session()
        self.write_auth(id_token(account="other-account"))
        session = codex.collect(
            home=self.home, env=self.env,
            transport=Routed(usage_error=http_client.HttpError("timeout")),
            now=NOW)
        self.assertEqual(session.source, "codexSession")
        self.assertIsNone(session.data["subscriptionExpiresAt"])

    def test_subscription_id_conflict_keeps_expiry_drops_renewal(self):
        self.write_auth(id_token())
        check = {"accounts": {ACCOUNT: {
            "entitlement": {"expires_at": "2026-02-03T12:34:56Z",
                            "renews_at": "2026-02-01T00:00:00Z",
                            "cancels_at": None, "has_active_subscription": True,
                            "subscription_id": "sub-current"},
            "last_active_subscription": {"will_renew": True,
                                         "subscription_id": "sub-old"}}}}
        outcome = codex.collect(home=self.home, env=self.env,
                                transport=Routed(check=check), now=NOW)
        self.assertEqual(outcome.data["subscriptionExpiresAt"],
                         "2026-02-03T12:34:56Z")
        self.assertIsNone(outcome.data["subscriptionRenewsAt"])
        self.assertIs(outcome.data["subscriptionFromToken"], False)


def write_minimax_region(root, disk, token=TOKEN, expires=NOW_MS + 3600000):
    base = root / "auth" / "prod" / disk / "mcode-public"
    state = {"status": "authenticated", "storeKind": "file", "clientId": CLIENT,
             "audience": AUDIENCE, "buildEnv": "prod", "region": disk,
             "generation": 1, "expiresAtMs": expires, "schemaVersion": 2,
             "scopes": []}
    record = {"accessToken": token, "refreshToken": REFRESH,
              "tokenType": "Bearer", "clientId": CLIENT, "audience": AUDIENCE,
              "generation": 1, "expiresAtMs": expires, "schemaVersion": 1,
              "scopes": []}
    write_json(base / "auth-state.json", state)
    write_json(base / "auth.json", {"schemaVersion": 1,
                                    "records": {DYNAMIC: record}})


class MiniMaxBase(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.home = Path(self._temp.name)
        self.root = self.home / ".minimax"
        self.env = {"HOME": str(self.home)}
        write_json(self.root / "auth" / "prod" / "en" / "mcode-public"
                   / "auth-state.json", {})

    def write_region(self, disk="en", **kwargs):
        write_minimax_region(self.root, disk, **kwargs)


class MiniMaxAuthTests(MiniMaxBase):
    def test_en_dir_maps_to_global(self):
        self.write_region("en")
        token, error = minimax_auth.select_credential(self.home, self.env,
                                                      now_ms=NOW_MS)
        self.assertEqual((error, token.region), (None, "global"))
        credential, error = minimax.select_credential(self.home, self.env, now=NOW)
        self.assertEqual((error, credential.auth_kind, credential.region),
                         (None, "oauth", "global"))
        self.assertEqual(credential.profile,
                         minimax.profile_digest("global", TOKEN, "oauth",
                                                "%s\0%s\0%d" % (CLIENT, AUDIENCE, 1)))

    def test_cn_en_conflict_and_global_selection(self):
        self.write_region("cn")
        self.write_region("en")
        credential, error = minimax_auth.select_credential(
            self.home, self.env, now_ms=NOW_MS)
        self.assertEqual((credential, error), (None, "non_official_config"))
        self.env["MINIMAX_REGION"] = "global"
        token, error = minimax_auth.select_credential(
            self.home, self.env, now_ms=NOW_MS)
        self.assertEqual((error, token.region), (None, "global"))

    def test_pre_selected_expiry_blocks_http(self):
        self.write_region("en", expires=NOW_MS + 500)
        credential, error = minimax.select_credential(self.home, self.env, now=NOW)
        self.assertIsNone(error)
        transport = Routed()
        outcome = minimax.collect(home=self.home, env=self.env,
                                  transport=transport,
                                  now=NOW + timedelta(seconds=1),
                                  credential=credential)
        self.assertEqual((outcome.status, outcome.error_code),
                         ("error", "auth_failed"))
        self.assertEqual(transport.calls, [])

    def test_first_selection_failure_is_not_repeated(self):
        write_json(self.home / ".dsh" / ".credentials.yaml",
                   {"refs": {"DEEPSEEK_API_KEY": "sk-synthetic"}})
        write_json(self.home / ".codex" / "auth.json", {})
        old = NOW.timestamp() - 3600
        for path in (self.home / ".dsh" / ".credentials.yaml",
                     self.home / ".codex" / "auth.json"):
            import os
            os.utime(path, (old, old))
        cache_path = self.home / "quota-cache.json"

        def outcome(card_id):
            data = {"deepseek": {"available": False, "balances": []},
                    "codex": {"plan": "plus", "windows": [], "sessionAccountVerified": None},
                    "agy": {"groups": []}}[card_id]
            return cache.Outcome(status="fresh", source={
                "deepseek": "deepseekOfficial", "codex": "codexUsage",
                "agy": "agyUsage"}[card_id], sampled_at=STAMP, data=data)
        collectors = {cid: (lambda cid=cid: outcome(cid))
                      for cid in CARD_IDS[:3]}
        selected = patch.object(minimax, "select_credential",
                                wraps=minimax.select_credential)
        with selected as selection, patch.object(
                minimax.http_client, "get_json",
                side_effect=AssertionError("missing credentials must not request")):
            out, err = io.BytesIO(), io.BytesIO()
            code = cli.run_read(now=NOW, cache_path=cache_path,
                                collectors=collectors, stdout=out, stderr=err,
                                home=self.home, env=self.env)
        self.assertEqual((code, selection.call_count), (0, 1))
        card = json.loads(out.getvalue())["cards"][3]
        self.assertEqual((card["status"], card["errorCode"]),
                         ("unavailable", "missing_credentials"))


if __name__ == "__main__":
    unittest.main()
