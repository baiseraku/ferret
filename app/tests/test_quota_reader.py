from datetime import timedelta
import json
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import threading
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from quota import cache, reader


class ReaderTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=ROOT / ".cache")
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "cache.json"
        fixture = Path(__file__).parent / "fixtures/quota-v1.json"
        data = cache.load_snapshot(fixture)
        self.now = cache.parse_time(data["generatedAt"])
        for card in data["cards"]:
            card["accountId"] = "private"
            card["credentialSource"] = "private"
        self.path.write_bytes(cache.serialize(data))

    def test_fields_and_expiry(self):
        raw = self.path.read_bytes()
        status, document = reader.read(self.path, reader.ROUTE, self.now + timedelta(minutes=6))
        self.assertEqual(status, 200)
        self.assertNotIn("private", json.dumps(document))
        cards = {c["id"]: c for c in document["cards"]}
        self.assertEqual(cards.keys(), cache.quota_adapters().keys())
        self.assertEqual(cards["deepseek"]["balances"], [{"currency": "CNY", "total": "12.30"}])
        self.assertTrue(cards["deepseek"]["expired"])
        self.assertTrue(cards["codex"]["expired"])
        window = cards["codex"]["windows"][0]
        self.assertEqual(window["usedPercent"] + window["remainingPercent"], 100)
        self.assertEqual(self.path.read_bytes(), raw)

    def test_one_minute_expiry_for_all_cards(self):
        data = json.loads(self.path.read_bytes())
        for card in data["cards"]:
            card.update(status="fresh", sampledAt=data["generatedAt"], source="quota",
                        payload={"windowGroups": []}, errorCode=None)
        self.path.write_bytes(cache.serialize(data))
        for seconds, expired in ((59, False), (60, True)):
            with self.subTest(seconds=seconds):
                status, doc = reader.read(self.path, reader.ROUTE, self.now + timedelta(seconds=seconds))
                self.assertEqual(status, 200)
                for card in doc["cards"]:
                    self.assertEqual(card["status"], "fresh", card["id"])
                    self.assertEqual(card["expired"], expired, card["id"])

    def test_routes_and_bad_cache(self):
        self.assertEqual(reader.read(self.path, "/v1/quotas/../config")[0], 404)
        self.path.write_text("invalid")
        self.assertEqual(reader.read(self.path, reader.ROUTE)[0], 503)
        self.path.unlink()
        self.assertEqual(reader.read(self.path, reader.ROUTE)[0], 503)

    def test_socket_permissions_lifecycle_and_read_only(self):
        with reader.listener(self.path) as server:
            endpoint = Path(server.server_address)
            self.assertEqual(stat.S_IMODE(endpoint.stat().st_mode), 0o600)
            with self.assertRaises(BlockingIOError):
                with reader.listener(self.path):
                    self.fail("second listener took over")
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                cmd = ["/usr/bin/curl", "-qsS", "--max-time", "3", "--unix-socket", str(endpoint),
                       "http://localhost/v1/quotas/codex"]
                reply = json.loads(subprocess.check_output(cmd))
                self.assertEqual([c["id"] for c in reply["cards"]], ["codex"])
                rejected = json.loads(subprocess.check_output(cmd + ["-X", "POST"]))
                self.assertEqual(rejected, {"error": "read_only"})
                self.path.unlink()
                self.assertEqual(json.loads(subprocess.check_output(cmd))["error"], "snapshot_unavailable")
            finally:
                server.shutdown()
                thread.join()
        self.assertFalse(endpoint.exists())

    def test_does_not_unlink_other_files(self):
        folder = self.path.parent / "quota"
        folder.mkdir(mode=0o700)
        file = folder / "read.sock"
        file.write_text("keep")
        with self.assertRaises(PermissionError):
            with reader.listener(self.path):
                self.fail("replaced regular file")
        self.assertEqual(file.read_text(), "keep")
