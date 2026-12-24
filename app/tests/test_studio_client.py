"""Integration tests for studio_client against Herdr Studio's runtime/ctl.py."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import uuid

ROOT = Path(__file__).resolve().parents[2]
STUDIO_RUNTIME = ROOT.parent / "herdr-studio/mods/studio/runtime"
sys.path.insert(0, str(ROOT / "scripts"))

from codex_switch import sessions, studio_client
from codex_mcp import herdr

MOCK_CODEX = """#!/usr/bin/python3
import os, subprocess, time
subprocess.run(["/usr/bin/python3", "-I", "-B", os.environ["STUDIO_RUNTIME_CTL"],
                "register", "--instance", os.environ["STUDIO_INSTANCE_ID"],
                "--session", os.environ["SID"]], stdout=subprocess.DEVNULL)
while True:
    time.sleep(0.05)
"""


class StudioClientTests(unittest.TestCase):
    def setUp(self):
        box = tempfile.TemporaryDirectory(dir="/private/tmp" if sys.platform == "darwin" else None)
        self.addCleanup(box.cleanup)
        self.home = Path(box.name).resolve()

    def test_missing_studio_degrades_cleanly(self):
        missing = self.home / "no-such-ctl.py"
        with patch.dict(os.environ, {"HERDR_STUDIO_RUNTIME_CTL": str(missing)}):
            self.assertFalse(studio_client.available())
            self.assertIsNone(studio_client.launcher_path())
            self.assertEqual(studio_client.list_instances(), [])
            self.assertEqual(studio_client.verify("codex", "t1", 123),
                             {"ok": True, "verified": False, "sleeping": False})
            ctrl = studio_client.control_launchers(["abc"], "resume")
            self.assertFalse(ctrl["ok"])
            self.assertEqual(ctrl["errorCode"], "studio_unavailable")

    @unittest.skipUnless((STUDIO_RUNTIME / "ctl.py").is_file(), "herdr-studio sibling repo not present")
    def test_live_protocol_with_studio(self):
        sid = str(uuid.uuid4())
        sdir = self.home / ".codex/sessions/2026/12/01"
        sdir.mkdir(parents=True)
        (sdir / f"rollout-{sid}.jsonl").write_text("{}")
        codex = self.home / "codex"
        codex.write_text(MOCK_CODEX)
        codex.chmod(0o700)
        ctl_path = STUDIO_RUNTIME / "ctl.py"
        launcher = STUDIO_RUNTIME / "agent_launcher.py"
        env = dict(
            HOME=str(self.home),
            PATH=str(self.home) + ":/usr/bin:/bin",
            HC_TERMINAL_ID="t55",
            CODEX_HOME=str(self.home / ".codex"),
            SID=sid,
            HERDR_STUDIO_RUNTIME_CTL=str(ctl_path),
        )
        with patch.dict(os.environ, env, clear=True):
            self.assertTrue(studio_client.available())
            self.assertEqual(studio_client.launcher_path(), launcher)
            proc = subprocess.Popen(
                ["/usr/bin/python3", "-I", "-B", str(launcher), "codex"],
                cwd=self.home, stdin=subprocess.DEVNULL, env=env,
            )
            self.addCleanup(lambda: (proc.terminate(), proc.wait(timeout=5)) if proc.poll() is None else None)
            row = None
            for _ in range(100):
                items = studio_client.list_instances("codex")
                if items and items[0].get("sessionId") == sid:
                    row = items[0]
                    break
                time.sleep(0.05)
            self.assertIsNotNone(row)
            iid = row["instanceId"]
            ver = studio_client.verify("codex", "t55", proc.pid)
            self.assertTrue(ver["verified"])
            self.assertFalse(ver["sleeping"])

            # Account switch stop & resume round-trip via sessions.control_launchers
            stopped = sessions.control_launchers(
                [iid], "stop_for_switch",
                expected={iid: {"sessionId": sid, "childPid": row["childPid"]}},
            )
            self.assertTrue(stopped["ok"], stopped)
            self.assertEqual(stopped["results"][0]["status"], "stopped")
            resumed = sessions.control_launchers([iid], "resume")
            self.assertTrue(resumed["ok"], resumed)
            self.assertEqual(resumed["results"][0]["status"], "running")

            # Hibernate via Studio runtime and verify herdr.member hides it
            sys.path.insert(0, str(STUDIO_RUNTIME.parent))
            try:
                from runtime import store
                latest = store.lookup_instance(iid)
                hib = store.control_socket(iid, "hibernate", 8.0, dict(
                    created=77, sessionId=sid, childPid=latest["childPid"],
                ))
                self.assertTrue(hib["ok"], hib)
            finally:
                sys.path.remove(str(STUDIO_RUNTIME.parent))

            term = dict(address="t55", created_ms=77, state="live", reported=True,
                        foreground=dict(name="python3", pid=proc.pid),
                        status=dict(app="codex", state="idle"))
            self.assertIsNone(herdr.member(term))
            denied = sessions.control_launchers([iid], "resume")
            self.assertFalse(denied["ok"])
            self.assertEqual(denied["results"][0]["error"], "studio_sleeping")


if __name__ == "__main__":
    unittest.main()
