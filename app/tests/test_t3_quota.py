import http.client
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from quota import t3_bridge as bridge
from quota.cache import Outcome
from quota.minimax import Credential


class QuotaTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=ROOT / ".cache")
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        env = patch.dict(os.environ, T3CODE_HOME=str(self.home / ".t3"))
        env.start()
        self.addCleanup(env.stop)
        self.path = bridge.settings_path(self.home)
        self.path.parent.mkdir(parents=True)
        self.config = self.home / "Library/Application Support/Ferret/config.json"
        self.config.parent.mkdir(parents=True)
        self.config.write_text('{"collaborationMode":"t3code"}')
        provider = dict(driver="acpRegistry", config=dict(agentId="minimax-code"))
        self.initial = dict(providerInstances={"custom": provider}, usageLimitSources={"other": {}})
        self.path.write_text(json.dumps(self.initial))
        self.entry = bridge.source(53421, "ferret-" + "a" * 64)
        self.data = dict(groups=[dict(id="group-1", kind="other", windows=[
            dict(id="interval", remainingPercent=100, durationSeconds=18000,
                 limitState="limited", resetsAt=None),
            dict(id="weekly", remainingPercent=64, durationSeconds=604800,
                 limitState="limited", resetsAt="2026-12-25T02:51:44Z")])])

    def test_replacement_and_cleanup(self):
        self.assertEqual(bridge.register(self.home, self.entry), "custom")
        newer = bridge.source(53422, "ferret-" + "b" * 64)
        self.assertEqual(bridge.register(self.home, newer), "custom")
        bridge.register(self.home, self.entry, remove=True)
        self.assertEqual(json.loads(self.path.read_text())["usageLimitSources"][bridge.SOURCE], newer)
        bridge.register(self.home, newer, remove=True)
        self.assertEqual(json.loads(self.path.read_text()), self.initial)

    def test_t3_secret_store_migration(self):
        bridge.register(self.home, self.entry)
        settings = json.loads(self.path.read_text())
        settings["usageLimitSources"][bridge.SOURCE]["managementKey"] = "••••••"
        self.path.write_text(json.dumps(settings))
        self.assertTrue(bridge.owned(settings["usageLimitSources"][bridge.SOURCE]))
        bridge.register(self.home, self.entry, remove=True)
        self.assertEqual(json.loads(self.path.read_text()), self.initial)

    def test_preserves_disabled_or_unrelated_sources(self):
        self.config.write_text('{"collaborationMode":"herdr"}')
        self.assertIsNone(bridge.register(self.home, self.entry))
        self.config.write_text('{"collaborationMode":"t3code"}')
        self.initial["usageLimitSources"][bridge.SOURCE] = dict(self.entry, enabled=False)
        self.path.write_text(json.dumps(self.initial))
        self.assertIsNone(bridge.register(self.home, self.entry))
        self.assertEqual(json.loads(self.path.read_text()), self.initial)

    def test_windows(self):
        account, = bridge.document(self.data, "custom")["accounts"]
        self.assertEqual(account["providerInstanceId"], "custom")
        interval, weekly = account["windows"]
        self.assertEqual((interval["label"], interval["usedPercent"]), ("5 小时", 0))
        self.assertNotIn("resetsAt", interval)
        self.assertEqual(weekly["usedPercent"], 36)
        self.assertEqual(weekly["resetsAt"], "2026-12-25T02:51:44Z")
        self.data["groups"][0]["windows"][1]["remainingPercent"] = None
        self.assertEqual(bridge.document(self.data, "custom")["accounts"][0]["windows"], [interval])

    @patch.object(bridge.minimax, "collect")
    @patch.object(bridge.minimax, "select_credential")
    def test_http_auth_and_profile_change(self, select, collect):
        credential = Credential("private", "cn", "oauth", "one")
        select.return_value = credential, None
        collect.return_value = Outcome(status="fresh", data=self.data)
        with bridge.Bridge(("127.0.0.1", 0), bridge.Handler) as server:
            server.provider = "custom"
            server.auth = b"Bearer local"
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                def get(token):
                    conn = http.client.HTTPConnection(*server.server_address, timeout=3)
                    conn.request("GET", bridge.ROUTE, headers={"Authorization": token})
                    response = conn.getresponse()
                    body = response.read()
                    conn.close()
                    self.assertNotIn(b"private", body)
                    return response.status
                self.assertEqual(get("wrong"), 403)
                collect.assert_not_called()
                for _ in range(2):
                    self.assertEqual(get("Bearer local"), 200)
                collect.assert_called_once()
                credential.profile = "two"
                collect.return_value = Outcome(status="error")
                self.assertEqual(get("Bearer local"), 503)
            finally:
                server.shutdown()
