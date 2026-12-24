"""Tests for Herdr terminal ID inspection, active tracking, and safe reset."""
import json
import os
from pathlib import Path
import shutil
import socketserver
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from scripts.codex_mcp import herdr_ids


class _FakeCore(socketserver.StreamRequestHandler):
    def handle(self):
        line = self.rfile.readline()
        if not line:
            return
        req = json.loads(line)
        self.server.requests.append(req)
        method = req.get("method")
        if method == "server.status":
            result = {"ok": True}
        elif method == "terminal.list":
            result = {"terminals": list(self.server.live_rows)}
        elif method == "server.stop":
            result = {"stopped": True}
            threading.Thread(target=self.server.stop_callback, daemon=True).start()
        else:
            return
        payload = json.dumps({"id": req["id"], "jsonrpc": "2.0", "result": result}) + "\n"
        self.wfile.write(payload.encode("utf-8"))


class HerdrIDCodecTests(unittest.TestCase):
    def test_encode_decode_known_and_boundaries(self):
        cases = [
            (1, "t1"),
            (9, "t9"),
            (10, "t10"),
            (279, "t9z"),
            (280, "t100"),
            (8379, "t9zz"),
            (8380, "t1000"),
            (103798, "t4j0m"),
            (104013, "t4j7s"),
            (104048, "t4j8y"),
            (104049, "t4j8z"),
            (251379, "t9zzz"),
            (251380, "t10000"),
        ]
        for num, addr in cases:
            self.assertEqual(herdr_ids.encode_id(num), addr)
            self.assertEqual(herdr_ids.decode_id(addr), num)
        for bad in (0, -1, True, "1"):
            with self.assertRaises(ValueError):
                herdr_ids.encode_id(bad)
        for bad in ("", "t", "t0", "t01", "ta", "t1a", "t1l", "x1", None):
            self.assertIsNone(herdr_ids.decode_id(bad))

    def test_choose_safe_next_id(self):
        self.assertEqual(herdr_ids.choose_safe_next_id([]), (1, None, None))
        self.assertEqual(
            herdr_ids.choose_safe_next_id([103798, 104013, 104048]),
            (1, 103798, 103797),
        )
        self.assertEqual(herdr_ids.choose_safe_next_id([1, 2, 5]), (6, None, None))
        self.assertEqual(
            herdr_ids.choose_safe_next_id([1, 2, 5, 104013]),
            (6, 104013, 104007),
        )
        self.assertEqual(herdr_ids.choose_safe_next_id([2, 3, 4]), (5, None, None))
        self.assertEqual(
            herdr_ids.choose_safe_next_id(list(range(1, 301))),
            (301, None, None),
        )
        self.assertEqual(
            herdr_ids.choose_safe_next_id([260], min_runway=256),
            (1, 260, 259),
        )
        self.assertEqual(
            herdr_ids.choose_safe_next_id([256], min_runway=256),
            (257, None, None),
        )


class HerdrIDStateTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="hid", dir="/tmp")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.state = self.root / "state"
        self.state.mkdir(mode=0o700)
        self.sock = self.state / "default.sock"
        self.support = self.root / "support"
        self.support.mkdir(mode=0o700)
        self.hc_dir = self.root / "bin"
        self.hc_dir.mkdir(mode=0o700)
        hc = self.hc_dir / "hc"
        hc.write_text("#!/bin/sh\n: > \"$HOME/hc-spawned\"\nexit 1\n")
        hc.chmod(0o700)
        self.env = {
            "HOME": str(self.root),
            "PATH": str(self.hc_dir) + ":/usr/bin:/bin",
            "HC_SOCKET": str(self.sock),
        }
        p_env = patch.dict(os.environ, self.env, clear=True)
        p_sup = patch.object(herdr_ids, "_support", return_value=self.support)
        p_env.start()
        p_sup.start()
        self.addCleanup(p_env.stop)
        self.addCleanup(p_sup.stop)

    def _write_terminals(self, next_id, terminals):
        path = self.state / "terminals.json"
        path.write_text(json.dumps({"next_id": next_id, "terminals": terminals}))
        path.chmod(0o600)
        return path

    def test_offline_status_record_reset_and_eviction(self):
        terminals = {
            "1": {"address": "t1", "state": "live", "keep": True, "title": "low-live"},
            "2": {"address": "t2", "state": "finished", "keep": False, "title": "low-done"},
            "104013": {"address": "t4j7s", "state": "live", "keep": True, "title": "high-live"},
        }
        tpath = self._write_terminals(104049, terminals)
        (self.state / "docs.json").write_text(
            json.dumps({"herdr-app": {"value": {"terminal": "t4j7s"}}})
        )
        info = herdr_ids.status(save_record=True)
        self.assertTrue(info["available"])
        self.assertFalse(info["coreOnline"])
        self.assertEqual(info["currentNextId"], 104049)
        self.assertEqual(info["currentAddress"], "t4j8z")
        self.assertEqual(info["suggestedNextId"], 3)
        self.assertEqual(info["suggestedAddress"], "t3")
        self.assertEqual(info["nextOccupiedId"], 104013)
        self.assertEqual(info["safeRunway"], 104010)
        self.assertFalse((self.root / "hc-spawned").exists())

        rec = herdr_ids.record_path()
        self.assertTrue(rec.is_file())
        self.assertEqual(stat.S_IMODE(rec.stat().st_mode), 0o600)
        saved = json.loads(rec.read_text())
        self.assertEqual([x["address"] for x in saved["active"]], ["t1", "t4j7s"])

        res = herdr_ids.reset(confirm_stop=False)
        self.assertEqual(res["reset"]["previousNextId"], 104049)
        self.assertEqual(res["reset"]["newNextId"], 3)
        self.assertEqual(res["reset"]["newAddress"], "t3")
        self.assertEqual(stat.S_IMODE(tpath.stat().st_mode), 0o600)
        updated = json.loads(tpath.read_text())
        self.assertEqual(updated["next_id"], 3)
        self.assertEqual(updated["terminals"], terminals)

        bpath = herdr_ids.backup_path()
        self.assertTrue(bpath.is_file())
        self.assertEqual(stat.S_IMODE(bpath.stat().st_mode), 0o600)
        self.assertEqual(json.loads(bpath.read_text())["next_id"], 104049)

        # Remove t1 and t2 from terminals.json; eviction should allow reset to t1.
        updated["terminals"].pop("1")
        updated["terminals"].pop("2")
        self._write_terminals(3, updated["terminals"])
        after = herdr_ids.status(save_record=True)
        self.assertEqual([x["address"] for x in after["active"]], ["t4j7s"])
        self.assertEqual(after["suggestedNextId"], 1)
        self.assertTrue(after["canReset"])

    def test_symlink_rejected(self):
        real = self.state / "real.json"
        real.write_text(json.dumps({"next_id": 10, "terminals": {}}))
        link = self.state / "terminals.json"
        link.symlink_to(real)
        with self.assertRaises(ValueError):
            herdr_ids.status()

    def test_online_core_confirm_stop_and_restart(self):
        self._write_terminals(
            104049,
            {
                "104013": {
                    "address": "t4j7s",
                    "state": "live",
                    "keep": True,
                    "title": "主对话",
                    "status": {"state": "working"},
                }
            },
        )
        server = socketserver.UnixStreamServer(str(self.sock), _FakeCore)
        server.requests = []
        server.live_rows = [
            {
                "address": "t4j7s",
                "state": "live",
                "keep": True,
                "name": "主对话",
                "status": {"state": "working"},
                "cwd": "/tmp/demo",
                "created_ms": 12345,
            }
        ]
        server.stop_callback = lambda: (server.shutdown(), server.server_close(), self.sock.unlink(missing_ok=True))
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            info = herdr_ids.status(save_record=True)
            self.assertTrue(info["coreOnline"])
            self.assertEqual(info["workingCount"], 1)
            self.assertEqual(info["unkeptCount"], 0)
            self.assertFalse((self.root / "hc-spawned").exists())

            with self.assertRaises(ValueError) as ctx:
                herdr_ids.reset(confirm_stop=False)
            self.assertTrue(str(ctx.exception).startswith("CONFIRM_REQUIRED:"))

            with patch.object(herdr_ids, "_start_core", return_value=(True, None)) as starter:
                res = herdr_ids.reset(confirm_stop=True)
            self.assertTrue(res["reset"]["restarted"])
            self.assertFalse(res["reset"]["raced"])
            self.assertEqual(res["reset"]["newNextId"], 1)
            starter.assert_called_once()
            self.assertIn("server.stop", [r["method"] for r in server.requests])
            self.assertFalse((self.root / "hc-spawned").exists())
        finally:
            if self.sock.exists():
                server.shutdown()
                server.server_close()
            worker.join(timeout=2)

    def test_dashboard_bridge_works_in_herdr_and_native_modes(self):
        self._write_terminals(
            104049,
            {"104013": {"address": "t4j7s", "state": "live", "keep": True, "title": "demo"}},
        )
        dashboard = Path(herdr_ids.__file__).with_name("dashboard.py")
        mode_file = self.root / "Library/Application Support/Ferret/config.json"
        mode_file.parent.mkdir(parents=True, exist_ok=True)
        for mode in ("herdr", "native"):
            mode_file.write_text(json.dumps({"collaborationMode": mode, "servers": []}))
            out = subprocess.check_output(
                [sys.executable, "-B", str(dashboard)],
                env=self.env,
                input=json.dumps({"herdrIds": {"action": "status"}}).encode("utf-8"),
            )
            reply = json.loads(out)
            self.assertTrue(reply["available"])
            self.assertEqual(reply["currentAddress"], "t4j8z")
            self.assertEqual(reply["suggestedAddress"], "t1")
        out = subprocess.check_output(
            [sys.executable, "-B", str(dashboard)],
            env=self.env,
            input=json.dumps({"herdrIds": {"action": "reset", "confirmStop": False}}).encode("utf-8"),
        )
        reset_reply = json.loads(out)
        self.assertEqual(reset_reply["reset"]["newAddress"], "t1")


@unittest.skipUnless(
    Path("/Users/seraku/.local/bin/herdr-core").is_file() or shutil.which("herdr-core"),
    "herdr-core binary not available",
)
class HerdrIDRealCoreIntegrationTests(unittest.TestCase):
    def test_real_isolated_core_reset_skips_kept_terminal(self):
        binary = (
            "/Users/seraku/.local/bin/herdr-core"
            if Path("/Users/seraku/.local/bin/herdr-core").is_file()
            else shutil.which("herdr-core")
        )
        with tempfile.TemporaryDirectory(prefix="hri", dir="/tmp") as tmp:
            root = Path(tmp)
            state = root / "s"
            cfg = root / "c"
            support = root / "sup"
            state.mkdir()
            cfg.mkdir()
            support.mkdir()
            env = {
                "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
                "HOME": tmp,
                "XDG_STATE_HOME": str(state),
                "XDG_CONFIG_HOME": str(cfg),
                "HC_SESSION": "r",
            }

            def hc(*args, check=True):
                proc = subprocess.run([binary, *args], env=env, capture_output=True, text=True)
                if check and proc.returncode != 0:
                    raise RuntimeError(f"{args} rc={proc.returncode} err={proc.stderr!r}")
                return proc

            try:
                t1 = json.loads(hc("--json", "run", "--bg", "--keep", "--", "/bin/sleep", "60").stdout)
                t2 = json.loads(hc("--json", "run", "--bg", "--keep", "--", "/bin/sleep", "60").stdout)
                t3 = json.loads(hc("--json", "run", "--bg", "--keep", "--", "/bin/sleep", "60").stdout)
                self.assertEqual((t1["address"], t2["address"], t3["address"]), ("t1", "t2", "t3"))

                # Remove t1 and t2 so t3 stays kept while next_id sits at a high value.
                for addr in ("t1", "t2"):
                    hc("kill", addr)
                    time.sleep(0.15)
                    hc("rm", addr)
                hc("--json", "server", "stop")
                time.sleep(0.3)
                tjson = state / "herdr-core" / "r" / "terminals.json"
                data = json.loads(tjson.read_text())
                data["next_id"] = 104049
                tjson.write_text(json.dumps(data))
                hc("--json", "server", "start")
                time.sleep(0.3)

                with patch.dict(os.environ, env, clear=True), patch.object(
                    herdr_ids, "_support", return_value=support
                ):
                    before = herdr_ids.status(save_record=True)
                    self.assertTrue(before["coreOnline"])
                    self.assertEqual(before["currentNextId"], 104049)
                    self.assertEqual(before["suggestedNextId"], 4)
                    result = herdr_ids.reset(
                        confirm_stop=True, min_runway=256, core_bin=binary
                    )
                    self.assertTrue(result["reset"]["restarted"])
                    self.assertFalse(result["reset"]["raced"])
                    self.assertEqual(result["reset"]["newNextId"], 4)

                new_term = json.loads(
                    hc("--json", "run", "--bg", "--", "/bin/sleep", "60").stdout
                )
                self.assertEqual(new_term["address"], "t4")
                listed = json.loads(hc("--json", "ls", "--all").stdout)["terminals"]
                addrs = {item["address"] for item in listed}
                self.assertIn("t3", addrs)
                self.assertIn("t4", addrs)
            finally:
                hc("--json", "server", "stop", check=False)


if __name__ == "__main__":
    unittest.main()
