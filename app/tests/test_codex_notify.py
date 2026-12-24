"""All hc processes are mocks or a private fixture executable."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from scripts.codex_switch import notify, sessions, vault


def helper(address, parent="p1", state="working", role="helper"):
    return dict(herdrAddress=address, parentAddress=parent, state=state, role=role,
                canAutoRestore=False, name="sk-fake-private", access_token="PRIVATE")


class NotifyTests(unittest.TestCase):
    def setUp(self):
        mode = patch.object(notify, "selected_mode", return_value="herdr")
        mode.start()
        self.addCleanup(mode.stop)
        self.rows = [dict(helper("h1"), instanceId="managed"), helper("h2"),
                     helper("h3", "p2"), helper("h4", "p3"), helper("h5", "p4"),
                     helper("h6", "p5", "idle"), helper("h7", "p5", "done"),
                     helper("h8", "p5", "paused"), helper("solo", None, role="managed_main"),
                     helper("main", "p5", role="unmanaged_main"), helper("orphan", None),
                     helper("h9", "--force"), helper("h10", "bad address")]
        self.terminals = [dict(address="p1", state="live", status="working"),
                          dict(address="p2", state="live", status={"state": "blocked"}),
                          dict(address="p3", state="finished"),
                          dict(address="p5", state="live", status="idle")]
        for target, value in [(sessions, "discover_sessions"), (sessions, "send_notice"),
                              (sessions, "_hc")]:
            stub = patch.object(target, value)
            setattr(self, "send" if value == "send_notice" else value, stub.start())
            self.addCleanup(stub.stop)
        self._hc.return_value = dict(terminals=self.terminals)
        self.discover_sessions.return_value = dict(hcAvailable=True, sessions=self.rows)
        self.send.return_value = dict(started=True, status="done")

    def test_active_groups(self):
        reply = notify.notify_parents("low_quota", account="测试账号", detail="5h 剩余 3%")
        self.assertEqual({x["parentAddress"]: x["status"] for x in reply["results"]},
                         {"p1": "sent", "p2": "parent_blocked", "p3": "not_found", "p4": "not_found"})
        self.assertEqual(reply["results"][0]["helpers"], ["h1", "h2"])
        self.send.assert_called_once()
        args = self.send.call_args.args[:2]
        self.assertEqual(args[:-1], ("p1",))
        for text in ["【Ferret 低额提醒】", "测试账号", "5h 剩余 3%", "checkpoint", "受管", "手动恢复"]:
            self.assertIn(text, args[-1])
        for secret in ["PRIVATE", "sk-fake-private", "--force"]:
            self.assertNotIn(secret, str(reply) + str(args))

    def test_exclusions_and_no_helpers(self):
        notify.notify_parents("low_quota", exclude="p1")
        self.send.assert_not_called()
        self.rows.clear()
        self.assertEqual(notify.notify_parents("low_quota")["results"], [])
        self.send.assert_not_called()

    def test_switched(self):
        self.terminals[1]["status"] = "blocked"
        reply = notify.notify_parents("switched", targets="p1,p2,p1,p4", account="新账号", detail="已恢复 2 个")
        self.assertEqual([x["status"] for x in reply["results"]], ["sent", "parent_blocked", "not_found"])
        self.discover_sessions.assert_not_called()
        self.send.assert_called_once()
        args = self.send.call_args.args[:2]
        self.assertNotIn("--force", args)
        self.assertIn("【Ferret 切号恢复通知】", args[-1])
        self.assertIn("新账号", args[-1])
        self.assertIn("已恢复 2 个", args[-1])

    def test_failures(self):
        for bad in ["--force", "t;echo", "t\n", "x" * 65]:
            with self.assertRaises(vault.SwitchError):
                notify.notify_parents("switched", targets=bad)
        self.send.assert_not_called()
        self.send.side_effect = subprocess.TimeoutExpired("PRIVATE", 1)
        result = notify.notify_parents("switched", targets="p1", account="sk-fake", detail="token=hidden")
        self.assertEqual(result["results"][0]["status"], "send_failed")
        self.assertNotIn("hidden", self.send.call_args.args[:2][-1])
        self.assertNotIn("PRIVATE", str(result))
        self.send.side_effect = None
        for raw, expected in [(b'{"turn":43,"status":"working","started":null}', "sent"),
                              (b'{"turn":44,"status":"working","started":false}', "sent"),
                              (b'{"started":false}', "send_failed"),
                              (b'{"turn":45,"status":"blocked"}', "send_failed")]:
            self.send.return_value = json.loads(raw)
            reply = notify.notify_parents("switched", targets="p1", account="a", detail="ok")
            self.assertEqual(reply["results"][0]["status"], expected)
        self._hc.side_effect = OSError
        self.assertFalse(notify.notify_parents("switched", targets="p1")["hcAvailable"])
