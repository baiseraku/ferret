import json
import os
import threading
from unittest.mock import patch

from scripts.codex_switch import quota_probe, sessions
from test_codex_switch import Fixture


class AccountLoadingTests(Fixture):
    def test_parallel_with_stable_order(self):
        self.enroll("A")
        self.enroll("B")
        barrier = threading.Barrier(2, timeout=3)

        def get(*args):
            barrier.wait()
            return 200, json.dumps({"rate_limit": {"primary_window": {
                "limit_window_seconds": 18000, "used_percent": 96}}}).encode()

        reply = quota_probe.check_quota(transport=get)
        self.assertEqual([a["label"] for a in reply["accounts"]], ["A", "B"])
        self.assertEqual([a["label"] for a in reply["lowAlerts"]], ["B"])

    def test_local_check_never_connects(self):
        self.enroll("A")
        with patch.object(quota_probe.http_client, "get_json") as get:
            result = quota_probe.check_quota(local_only=True)
            get.assert_not_called()
        self.assertEqual(result["accounts"][0]["status"], "local")
        self.assertTrue(result["accounts"][0]["credentialRevision"])
        self.assertFalse(result["lowAlerts"])
