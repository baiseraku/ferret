"""Offline collector tests: no real accounts, network or AGY calls."""

import json
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))
from quota import agy, cache, codex, deepseek, http_client

NOW = datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
DSH_KEY = "sk-synth-dsh-0001"
ENV_KEY = "sk-synth-env-0002"
LOCAL_KEY = "sk-synth-local-0003"
MAGPIE_KEY = "sk-synth-magpie-0004"
ACCESS = "synth-access-token-0005"


def write_text(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def write_json(path, payload):
    write_text(path, json.dumps(payload))


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def balance_body(available=True, infos=None):
    if infos is None:
        infos = [
            {"currency": "CNY", "total_balance": "12.30",
             "topped_up_balance": "10.00", "granted_balance": "2.30"},
            {"currency": "USD", "total_balance": "1.05",
             "topped_up_balance": "1.00", "granted_balance": "0.05"},
        ]
    return {"is_available": available, "balance_infos": infos}


class FakeTransport:
    def __init__(self, body=None, status=200, error=None):
        self.body = body
        self.status = status
        self.error = error
        self.calls = []

    def __call__(self, url, headers, timeout, max_bytes):
        self.calls.append((url, dict(headers), timeout, max_bytes))
        if self.error is not None:
            raise self.error
        body = self.body if isinstance(self.body, bytes) else json.dumps(self.body).encode("utf-8")
        return self.status, body


class Base(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.home = Path(self._temp.name)
        self.env = {"HOME": str(self.home), "PATH": "/usr/bin:/bin"}

    def write_all_deepseek_sources(self):
        write_text(self.home / ".dsh" / ".credentials.yaml", (
            "version: 1\n"
            "refs:\n"
            "  DEEPSEEK_API_KEY: \"" + DSH_KEY + "\"\n"
            "  OTHER: 'quoted: value'\n"
            "records:\n"
            "  nested:\n"
            "    - id: 1\n"
            "      payload:\n"
            "        token: should-not-be-read\n"
        ))
        write_json(self.home / ".config" / "deepseek-balance" / "config.json",
                   {"apiKey": LOCAL_KEY})
        write_json(self.home / ".config" / "magpie" / "providers.json", {
            "providers": [{"id": "deepseek", "key": MAGPIE_KEY,
                           "chat": "https://api.deepseek.com/v1"}],
        })
        self.env["DEEPSEEK_API_KEY"] = ENV_KEY


class DeepSeekTests(Base):
    def test_priority_and_metrics(self):
        self.write_all_deepseek_sources()
        transport = FakeTransport(balance_body())
        outcome = deepseek.collect(home=self.home, env=self.env,
                                   transport=transport, now=NOW)
        self.assertEqual(outcome.status, "fresh")
        self.assertEqual(outcome.credential_source, "dsh")
        self.assertEqual(len(transport.calls), 1)
        url, headers, timeout, _ = transport.calls[0]
        self.assertEqual(url, deepseek.BALANCE_URL)
        self.assertEqual(timeout, 10.0)
        self.assertIn(DSH_KEY, headers["Authorization"])
        self.assertEqual(outcome.data["balances"][0]["total"], "12.30")
        self.assertEqual(outcome.data["balances"][1]["currency"], "USD")

    def test_four_level_fallback_and_missing(self):
        self.write_all_deepseek_sources()
        sources = []
        sources.append(deepseek.collect(home=self.home, env=self.env,
                                        transport=FakeTransport(balance_body()), now=NOW).credential_source)
        (self.home / ".dsh" / ".credentials.yaml").unlink()
        sources.append(deepseek.collect(home=self.home, env=self.env,
                                        transport=FakeTransport(balance_body()), now=NOW).credential_source)
        del self.env["DEEPSEEK_API_KEY"]
        sources.append(deepseek.collect(home=self.home, env=self.env,
                                        transport=FakeTransport(balance_body()), now=NOW).credential_source)
        (self.home / ".config" / "deepseek-balance" / "config.json").unlink()
        sources.append(deepseek.collect(home=self.home, env=self.env,
                                        transport=FakeTransport(balance_body()), now=NOW).credential_source)
        (self.home / ".config" / "magpie" / "providers.json").unlink()
        missing = deepseek.collect(home=self.home, env=self.env,
                                   transport=FakeTransport(balance_body()), now=NOW)
        self.assertEqual(sources, ["dsh", "environment", "localConfig", "magpie"])
        self.assertEqual((missing.status, missing.error_code), ("unavailable", "missing_credentials"))

    def test_non_official_config_blocks_magpie(self):
        write_json(self.home / ".config" / "deepseek-balance" / "config.json",
                   {"apiKey": LOCAL_KEY, "baseUrl": "https://proxy.invalid/v1"})
        write_json(self.home / ".config" / "magpie" / "providers.json", {
            "providers": [{"id": "deepseek", "key": MAGPIE_KEY}],
        })
        transport = FakeTransport(balance_body())
        outcome = deepseek.collect(home=self.home, env={}, transport=transport, now=NOW)
        self.assertEqual((outcome.status, outcome.error_code), ("unavailable", "non_official_config"))
        self.assertEqual(transport.calls, [])
        (self.home / ".config" / "deepseek-balance" / "config.json").unlink()
        write_json(self.home / ".config" / "magpie" / "providers.json", {
            "providers": [{"id": "deepseek", "key": MAGPIE_KEY,
                           "chat": "https://proxy.invalid/v1"}],
        })
        transport = FakeTransport(balance_body())
        outcome = deepseek.collect(home=self.home, env={}, transport=transport, now=NOW)
        self.assertEqual(outcome.error_code, "non_official_config")
        self.assertEqual(transport.calls, [])

    def test_auth_failure_does_not_switch_key(self):
        self.write_all_deepseek_sources()
        transport = FakeTransport(error=http_client.HttpError("auth_failed", 401))
        outcome = deepseek.collect(home=self.home, env=self.env,
                                   transport=transport, now=NOW)
        self.assertEqual((outcome.status, outcome.error_code, outcome.credential_source),
                         ("error", "auth_failed", "dsh"))
        self.assertEqual(len(transport.calls), 1)

    def test_metrics_and_invalid_entries(self):
        unavailable = balance_body(False, [{
            "currency": "CNY", "total_balance": "0.00",
            "topped_up_balance": "0.00", "granted_balance": "0.00"}])
        outcome = deepseek.collect(home=self.home, env={"DEEPSEEK_API_KEY": ENV_KEY},
                                   transport=FakeTransport(unavailable), now=NOW)
        self.assertEqual(outcome.status, "fresh")
        self.assertFalse(outcome.data["available"])
        self.assertEqual(outcome.data["balances"][0]["total"], "0.00")
        parsed = deepseek.parse_balance({"is_available": True, "balance_infos": [
            {"currency": "EUR", "total_balance": "1", "topped_up_balance": "1", "granted_balance": "0"},
            {"currency": "USD", "total_balance": "bad", "topped_up_balance": "1", "granted_balance": "0"},
            {"currency": "CNY", "total_balance": "1.00", "topped_up_balance": "1", "granted_balance": "0"},
        ]})
        self.assertEqual([b["currency"] for b in parsed["balances"]], ["CNY"])

    def test_yaml_parser_is_limited_to_refs(self):
        path = self.home / ".dsh" / ".credentials.yaml"
        write_text(path, (
            "version: 1\nrefs:\n"
            "  DEEPSEEK_API_KEY: 'sk-one''quote'\n"
            "  OTHER: plain value\n"
            "records:\n  list:\n    - a\n    - b\n"
        ))
        self.assertEqual(deepseek.read_refs(path),
                         {"DEEPSEEK_API_KEY": "sk-one'quote", "OTHER": "plain value"})
        write_text(path, "refs:\n  A: 1\n  A: 2\n")
        with self.assertRaises(ValueError):
            deepseek.read_refs(path)

    def test_http_error_mapping_and_size(self):
        for error, expected in (
            (http_client.HttpError("rate_limited", 429), "rate_limited"),
            (TimeoutError(), "timeout"),
        ):
            outcome = deepseek.collect(home=self.home, env={"DEEPSEEK_API_KEY": ENV_KEY},
                                       transport=FakeTransport(error=error), now=NOW)
            self.assertEqual(outcome.error_code, expected)
        bad = deepseek.collect(home=self.home, env={"DEEPSEEK_API_KEY": ENV_KEY},
                               transport=FakeTransport(body=b"{"), now=NOW)
        self.assertEqual(bad.error_code, "invalid_response")
        with self.assertRaises(http_client.HttpError):
            http_client.get_json("https://api.deepseek.com/user/balance", {},
                                 max_bytes=10, transport=FakeTransport(body=b"x" * 20))


class CodexTests(Base):
    def setUp(self):
        super().setUp()
        self.root = self.home / "codex"
        write_json(self.root / "auth.json", {
            "auth_mode": "chatgpt",
            "tokens": {"access_token": ACCESS, "account_id": "acct-1"},
        })
        self.env["CODEX_HOME"] = str(self.root)

    def usage(self, primary=None, secondary=None, plan="plus"):
        return {"plan_type": plan, "rate_limit": {"primary_window": primary, "secondary_window": secondary}}

    def primary(self, used=38, seconds=18000, reset=1767225600):
        return {"used_percent": used, "limit_window_seconds": seconds, "reset_at": reset}

    def session_line(self, timestamp, used=40, minutes=300, account=None, plan="plus"):
        payload = {"type": "token_count", "rate_limits": {
            "plan_type": plan,
            "primary": {"used_percent": used, "window_minutes": minutes,
                        "resets_at": 1767276000},
            "secondary": None,
        }}
        if account is not None:
            payload["account_id"] = account
        return json.dumps({"timestamp": timestamp, "type": "event_msg",
                           "payload": payload}) + "\n"

    def add_session(self, name, lines):
        path = self.root / "sessions" / "2026" / "01" / "01" / name
        write_text(path, "".join(lines))
        return path

    def test_fresh_windows_and_optional_fields(self):
        transport = FakeTransport(self.usage(self.primary()))
        outcome = codex.collect(home=self.home, env=self.env,
                                transport=transport, now=NOW)
        self.assertEqual((outcome.status, outcome.source), ("fresh", "codexUsage"))
        self.assertEqual(transport.calls[0][0], codex.USAGE_URL)
        self.assertEqual(transport.calls[0][1]["Authorization"], "Bearer " + ACCESS)
        self.assertEqual(transport.calls[0][1]["ChatGPT-Account-Id"], "acct-1")
        self.assertNotIn("Cookie", transport.calls[0][1])
        self.assertEqual(outcome.data["plan"], "plus")
        window = outcome.data["windows"][0]
        self.assertEqual((window["label"], window["durationSeconds"],
                          window["remainingPercent"], window["resetsAt"]),
                         ("5 小时", 18000, 62, "2026-01-01T00:00:00Z"))
        dual = codex.collect(home=self.home, env=self.env, transport=FakeTransport(
            self.usage(self.primary(), self.primary(10, 604800, 0), "unknown")), now=NOW)
        self.assertEqual(dual.data["plan"], None)
        self.assertEqual(dual.data["windows"][1]["label"], "周")
        self.assertIsNone(dual.data["windows"][1]["resetsAt"])

    def test_auth_modes(self):
        write_json(self.root / "auth.json", {"auth_mode": "apikey", "tokens": {}})
        unavailable = codex.collect(home=self.home, env=self.env,
                                    transport=FakeTransport({}), now=NOW)
        self.assertEqual((unavailable.status, unavailable.error_code),
                         ("unavailable", "unsupported_auth"))
        (self.root / "auth.json").unlink()
        missing = codex.collect(home=self.home, env=self.env,
                                transport=FakeTransport({}), now=NOW)
        self.assertEqual(missing.error_code, "missing_credentials")

    def test_401_falls_back_to_session(self):
        self.add_session("rollout-a.jsonl", [
            self.session_line("2025-12-31T23:58:00.000Z"),
            '{"timestamp":',
        ])
        outcome = codex.collect(home=self.home, env=self.env, transport=FakeTransport(
            error=http_client.HttpError("auth_failed", 401)), now=NOW)
        self.assertEqual((outcome.status, outcome.source), ("stale", "codexSession"))
        self.assertEqual(outcome.sampled_at, "2025-12-31T23:58:00Z")
        self.assertEqual(outcome.error_code, "auth_failed")
        self.assertFalse(outcome.data["sessionAccountVerified"])
        window = outcome.data["windows"][0]
        self.assertEqual((window["durationSeconds"], window["remainingPercent"]), (18000, 60))

    def test_session_selection_filters_and_account(self):
        self.add_session("rollout-a.jsonl", [self.session_line("2025-12-31T23:50:00Z")])
        self.add_session("rollout-b.jsonl", [
            self.session_line("2025-12-31T23:59:00Z", account="other-account"),
            self.session_line("2025-12-31T23:58:00Z"),
            '{"timestamp":',
            json.dumps({"timestamp": "invalid", "type": "event_msg",
                        "payload": {"type": "token_count", "rate_limits": {}}}) + "\n",
        ])
        outcome = codex.collect(home=self.home, env=self.env, transport=FakeTransport(
            error=http_client.HttpError("network")), now=NOW)
        self.assertEqual(outcome.sampled_at, "2025-12-31T23:58:00Z")
        self.assertFalse(outcome.data["sessionAccountVerified"])
        self.add_session("rollout-c.jsonl", [
            self.session_line("2025-12-31T23:59:00Z", account="acct-1")])
        verified = codex.collect(home=self.home, env=self.env, transport=FakeTransport(
            error=http_client.HttpError("timeout")), now=NOW)
        self.assertEqual(verified.sampled_at, "2025-12-31T23:59:00Z")
        self.assertTrue(verified.data["sessionAccountVerified"])

    def test_no_session_and_invalid_payload(self):
        failed = codex.collect(home=self.home, env=self.env, transport=FakeTransport(
            error=http_client.HttpError("auth_failed", 401)), now=NOW)
        self.assertEqual((failed.status, failed.error_code), ("error", "auth_failed"))
        invalid = codex.collect(home=self.home, env=self.env,
                                transport=FakeTransport({"rate_limit": {"primary_window": {}}}), now=NOW)
        self.assertEqual(invalid.error_code, "invalid_response")
        limited = codex.collect(home=self.home, env=self.env, transport=FakeTransport(
            error=http_client.HttpError("rate_limited", 429)), now=NOW)
        self.assertEqual(limited.error_code, "rate_limited")


class AgyTests(Base):
    def setUp(self):
        super().setUp()
        self.binary = self.home / ".local" / "bin" / "agy"
        write_text(self.binary, "#!/bin/sh\nexit 0\n")
        self.binary.chmod(0o755)

    def payload(self):
        return {"command": {"data": {"groups": [
            {"name": "Gemini Models", "buckets": [
                {"window": "weekly", "remaining_fraction": 0.7,
                 "reset_time": "2026-01-07T00:00:00Z"},
                {"window": "5h", "remaining_fraction": 0.5,
                 "reset_time": "1970-01-01T00:00:00Z"}]},
            {"name": "Claude and GPT models", "buckets": [
                {"window": "5h", "remaining_fraction": 1,
                 "reset_time": "2026-01-01T05:00:00Z"}]},
        ]}}}

    def test_home_binary_parse_and_env_sanitizing(self):
        calls = {}

        def runner(binary, env, timeout):
            calls["binary"] = binary
            calls["env"] = dict(env)
            return 0, json.dumps(self.payload()).encode("utf-8"), b"noise", False

        env = dict(self.env, DEEPSEEK_API_KEY="secret", OPENAI_API_KEY="secret",
                   HTTPS_PROXY="http://127.0.0.1:7897", NO_PROXY="localhost")
        outcome = agy.collect(home=self.home, env=env, runner=runner, now=NOW)
        self.assertEqual(outcome.status, "fresh")
        self.assertEqual(outcome.source, "agyUsage")
        self.assertEqual(calls["binary"], str(self.binary))
        self.assertNotIn("DEEPSEEK_API_KEY", calls["env"])
        self.assertNotIn("OPENAI_API_KEY", calls["env"])
        self.assertEqual(calls["env"]["HTTPS_PROXY"], "http://127.0.0.1:7897")
        groups = outcome.data["groups"]
        self.assertEqual([g["label"] for g in groups], ["Gemini", "Claude/GPT"])
        self.assertEqual([b["label"] for b in groups[0]["buckets"]], ["周", "5 小时"])
        self.assertEqual(groups[0]["buckets"][0]["remainingPercent"], 70)
        self.assertIsNone(groups[0]["buckets"][1]["resetsAt"])

    def test_unknown_group_window_and_path_fallback(self):
        payload = {"command": {"data": {"groups": [
            {"name": "Other", "buckets": [
                {"window": "3h", "remaining_fraction": 0.25,
                 "reset_time": "2026-01-01T05:00:00Z"}]}]}}}
        outcome = agy.collect(home=self.home, env=self.env,
                              runner=lambda *args: (0, json.dumps(payload).encode(), b"", False),
                              now=NOW)
        group = outcome.data["groups"][0]
        self.assertEqual(group["label"], "模型组 1")
        self.assertEqual(group["buckets"][0]["label"], "窗口 1")
        self.assertIsNone(group["buckets"][0]["durationSeconds"])
        fallback_home = self.home / "empty"
        fallback_home.mkdir()
        other = self.home / "bin" / "agy"
        write_text(other, "#!/bin/sh\nexit 0\n")
        other.chmod(0o755)
        env = {"HOME": str(fallback_home), "PATH": str(other.parent)}
        self.assertEqual(agy.find_binary(fallback_home, env), str(other))
        self.assertIsNone(agy.find_binary(fallback_home, {"PATH": "/nonexistent"}))

    def test_missing_and_error_mapping(self):
        home = self.home / "empty"
        home.mkdir()
        missing = agy.collect(home=home, env={"PATH": "/nonexistent"},
                              runner=lambda *args: (0, b"{}", b"", False), now=NOW)
        self.assertEqual((missing.status, missing.error_code), ("unavailable", "missing_cli"))
        cases = [
            ((1, b"", b"please log in", False), "auth_failed"),
            ((1, b"boom", b"", False), "upstream"),
            ((0, b"not json", b"", False), "invalid_response"),
            ((None, b"", b"", True), "timeout"),
        ]
        for result, expected in cases:
            outcome = agy.collect(home=self.home, env=self.env,
                                  runner=lambda *args, result=result: result, now=NOW)
            self.assertEqual(outcome.error_code, expected)
        broken = agy.collect(home=self.home, env=self.env,
                             runner=lambda *args: (_ for _ in ()).throw(OSError("no")), now=NOW)
        self.assertEqual(broken.error_code, "runner_failed")

    def test_subprocess_timeout_is_reaped(self):
        script = self.home / "slow-agy"
        write_text(script, "#!/bin/sh\nsleep 5\n")
        script.chmod(0o755)
        started = time.monotonic()
        code, out, err, timed_out = agy.run_usage(str(script), {"PATH": "/usr/bin:/bin"}, 0.2)
        self.assertTrue(timed_out)
        self.assertLess(time.monotonic() - started, 3.0)


if __name__ == "__main__":
    unittest.main()
