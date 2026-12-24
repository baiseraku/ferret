"""Local fixtures only. No user terminals, state, or messages are touched."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from codex_mcp import herdr, hc_delivery, peer_links


def terminal(address, app, parent=None, state="idle", keep=False):
    return dict(address=address, foreground=dict(name=app), status=dict(state=state, app=app),
                state="live", reported=True, parent=parent, cwd="/Demo", created_ms=1, keep=keep)


class CollaborationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[2] / ".cache")
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.rows = [terminal("t1", "agy", keep=True), terminal("t2", "codex", "t1"),
                     terminal("t3", "claude", "t1", "blocked"), terminal("t4", "zsh"),
                     terminal("t5", "ssh"), terminal("t6", "mcode", state="working")]
        for row in self.rows:
            row["cwd"] = str(self.base)
        self.calls = []
        for name, value in [("_rpc", self.rpc), ("support", lambda: self.base),
                            ("_core_socket", lambda: self.base / "default.sock")]:
            stub = patch.object(herdr, name, value)
            stub.start()
            self.addCleanup(stub.stop)

    def rpc(self, method, params, **kwargs):
        if kwargs.get("send_guard") is not None:
            with kwargs["send_guard"]:
                self.calls.append((method, params))
        else:
            self.calls.append((method, params))
        if method == "terminal.list":
            return dict(terminals=self.rows)
        row = next(r for r in self.rows if r["address"] == params["terminal"])
        if method == "terminal.keep":
            row["keep"] = params["keep"]
        elif method == "terminal.send":
            self.assertFalse(params["force"])
            self.assertEqual(params["if"], None if row["status"]["state"] == "done" else "idle")
            return dict(turn=1)
        else:
            self.assertEqual(method, "terminal.get")
        return row

    def test_launcher_identity_does_not_imply_ready(self):
        row = terminal("t42", "Python")
        row["foreground"]["pid"] = 42
        row["status"].pop("app")
        instances = [dict(agent="mcode", herdrAddress="t42", state="running",
                          launcherPid=42, childPid=43, sleeping=False)]
        with patch("codex_switch.studio_client.list_instances", return_value=instances) as list_mock, \
             patch("codex_switch.studio_client._not_exited", return_value=True):
            member = herdr.member(row)
            self.assertEqual(member["model"], "mcode")
            self.assertFalse(member["canSend"])
            list_mock.assert_called_once()

    def test_agents_online_queries_studio_once(self):
        rows = []
        instances = []
        for i in range(1, 6):
            row = terminal(f"t{i}", "Python")
            row["foreground"]["pid"] = 100 + i
            row["status"].pop("app")
            rows.append(row)
            instances.append(dict(agent="codex", herdrAddress=f"t{i}", state="running",
                                  launcherPid=100 + i, childPid=200 + i, sleeping=False))
        with patch.object(herdr, "_rpc", return_value=dict(terminals=rows)), \
             patch("codex_switch.studio_client.list_instances", return_value=instances) as list_mock, \
             patch("codex_switch.studio_client._not_exited", return_value=True):
            found = herdr.agents_online()
            self.assertEqual(len(found), 5)
            list_mock.assert_called_once()

    def test_enable_only_live_agents_once(self):
        self.rows.append(dict(terminal("t9", "codex"), state="finished"))
        self.assertTrue(herdr.request(dict(maintain=True))["disabled"])
        self.assertEqual(herdr.request(dict(maintain=True, autoKeep=True))["enabled"], ["t2", "t3", "t6"])
        self.assertEqual(herdr.request(dict(maintain=True))["enabled"], [])
        self.assertFalse(self.rows[3]["keep"])
        self.assertFalse(self.rows[4]["keep"])
        self.assertTrue(herdr.request(dict(maintain=True, autoKeep=False))["disabled"])
        self.assertTrue(self.rows[1]["keep"])

    def test_live_parent_and_recovery(self):
        records = [dict(self.rows[1], resume=dict(launch="saved")),
                   dict(self.rows[0], resume=dict(launch=None))]
        (self.base / "terminals.json").write_text(json.dumps(dict(terminals=records)))
        data = herdr.request({})
        self.assertEqual(len(data["groups"]), 1)
        group = data["groups"][0]
        self.assertEqual(group["leader"]["address"], "t1")
        self.assertFalse(group["leader"]["resume"])
        self.assertTrue(group["members"][0]["resume"])
        self.assertEqual(len(group["members"]), 3)
        self.assertFalse(group["members"][1]["canSend"])

    def test_timeline_uses_creation_not_listing_order(self):
        self.rows[1]["created_ms"] = 3000
        self.rows[2]["created_ms"] = 1250
        group = herdr.request({})["groups"][0]
        self.assertEqual([item["address"] for item in group["members"]], ["t3", "t2", "t6"])
        self.assertEqual([item["createdAt"] for item in group["members"]], [1.25, 3, 0.001])
        self.assertEqual(group["leader"]["createdAt"], 0.001)

    def test_delivery_and_explicit_reply(self):
        key = herdr.request({})["key"]
        for recipient in ["t3@1", "t4@1", "t6@1", "t1@0"]:
            with self.assertRaises(ValueError):
                herdr.request(dict(key=key, to=recipient, text="invalid"))
        self.assertFalse(any(m == "terminal.send" for m, _ in self.calls))
        herdr.request(dict(key=key, to="t2@1", text="检查"))
        with patch.dict(herdr.os.environ, HC_TERMINAL_ID="t2"):
            herdr.reply("已检查")
        self.assertEqual([n["body"] for n in herdr.request(dict(key=key))["notes"]], ["检查", "已检查"])
        self.assertEqual(herdr.request({})["key"], key)

    def test_native_send_routes(self):
        self.rows[2]["name"] = "review"
        with patch.dict(herdr.os.environ, HC_TERMINAL_ID="t2"):
            self.assertTrue(hc_delivery.capture(["send", "--json", "--if", "idle", "review", "peer"]))
            self.assertTrue(hc_delivery.capture(["--json", "send", "t1", "result"]))
            self.assertFalse(hc_delivery.capture(["send", "t6", "private"]))
            for target in ("machine/t1", "t2", "t5", "missing"):
                self.assertFalse(hc_delivery.capture(["send", target, "skip"]))
        with patch.dict(herdr.os.environ, HC_TERMINAL_ID="t1"):
            self.assertTrue(hc_delivery.capture(["send", "--wait", "--timeout=60", "t2", "task"]))
        notes = herdr.request({})["notes"]
        self.assertEqual([note["body"] for note in notes], ["peer", "result", "task"])
        self.assertEqual((notes[0]["sender"], notes[0]["recipient"]), ("t2@1", "t3@1"))
        self.assertTrue(all(method == "terminal.list" for method, _ in self.calls))

    def test_delivery_arguments(self):
        parse = hc_delivery.sent_args
        self.assertEqual(parse(["send", "--", "t2", "-v"]), ["t2", "-v"])
        for args in (["keys", "t1", "y"], ["send", "--help"], ["send", "--future", "t1", "text"]):
            self.assertIsNone(parse(args))

    def test_older_arrows_survive_card_limit(self):
        key = herdr.request({})["key"]
        for index in range(62):
            herdr.record(key, "t1@1", "t2@1", str(index) + "a" * 300)
        data = herdr.request(dict(key=key))
        self.assertEqual(len(data["notes"]), 60)
        self.assertEqual(len(data["earlier"]), 2)
        self.assertEqual(len(data["earlier"][0]["body"]), 160)
        self.assertTrue(data["notes"][0]["body"].startswith("2a"))

    def test_offline(self):
        with patch.object(herdr, "_rpc", side_effect=FileNotFoundError):
            self.assertEqual(herdr.request({})["core"], "offline")
            self.assertTrue(herdr.request(dict(autoKeep=True, maintain=True))["unavailable"])

    def test_agent_returned_to_shell(self):
        self.rows[0]["foreground"]["name"] = "zsh"
        self.assertIsNone(herdr.member(self.rows[0]))
        self.assertNotIn("t1", herdr.agents_online())

    def connect(self):
        key = herdr.request({})["key"]
        herdr.request(dict(key=key, pair=["t6@1", "t2@1"]))
        herdr.request(dict(key=key, pair=["t2@1", "t6@1"]))
        links = herdr.request({})["links"]
        self.assertEqual(len(links), 1)
        return key, links[0]["id"]

    def test_free_peer_communication(self):
        key, link = self.connect()
        with patch.dict(herdr.os.environ, HC_TERMINAL_ID="t2"):
            self.assertTrue(hc_delivery.capture(["send", "t6", "cross"]))
        self.assertTrue(herdr.request(dict(notifyPeers=True))["again"])
        self.assertTrue(herdr.request(dict(notifyPeers=True))["pending"])
        with patch.dict(herdr.os.environ, HC_TERMINAL_ID="t2"), self.assertRaises(ValueError):
            peer_links.send(link, "busy")
        self.rows[-1]["status"]["state"] = "idle"
        self.assertTrue(herdr.request(dict(notifyPeers=True))["again"])
        self.assertFalse(herdr.request(dict(notifyPeers=True))["pending"])
        self.assertFalse(peer_links.marker().exists())
        for sender in ("t2", "t6"):
            with patch.dict(herdr.os.environ, HC_TERMINAL_ID=sender):
                peer_links.send(link, sender)
        self.assertEqual([n["body"] for n in herdr.request({})["notes"]], ["cross", "t2", "t6"])
        with patch.dict(herdr.os.environ, HC_TERMINAL_ID="t1"), self.assertRaises(ValueError):
            peer_links.send(link, "unrelated")
        herdr.request(dict(key=key, pair=["t2@1", "t6@1"], disconnect=link))
        self.assertFalse(herdr.request({})["links"])
        with patch.dict(herdr.os.environ, HC_TERMINAL_ID="t2"), self.assertRaises(ValueError):
            peer_links.send(link, "disconnected")
        messages = [p for method, p in self.calls if method == "terminal.send"]
        self.assertEqual([p["terminal"] for p in messages], ["t2", "t6", "t6", "t2"])
        self.assertTrue(all(link in p["text"] for p in messages))

    def test_no_replay_or_retarget(self):
        key, link = self.connect()
        def timeout(method, params, **kwargs):
            if method == "terminal.send":
                raise TimeoutError()
            return self.rpc(method, params, **kwargs)
        with patch.object(herdr, "_rpc", timeout), self.assertRaises(TimeoutError):
            peer_links.notify()
        self.assertEqual(herdr.request({})["links"][0]["first"], "unknown")
        peer_links.notify()
        self.rows[-1]["created_ms"] += 1
        self.assertFalse(peer_links.notify()["pending"])
        self.assertEqual(herdr.request({})["links"], [])
        with patch.dict(herdr.os.environ, HC_TERMINAL_ID="t2"), self.assertRaises(ValueError):
            peer_links.send(link, "wrong generation")
        self.assertFalse(any(m == "terminal.send" for m, _ in self.calls))

    def test_git_worktrees_and_legacy_history(self):
        for root in ("a", "b"):
            (self.base / root / ".git").mkdir(parents=True)
            (self.base / root / "src").mkdir()
        for row in self.rows:
            row["cwd"] = str(self.base / "a")
        self.rows[1]["cwd"] = str(self.base / "a/src")
        self.rows[-1]["cwd"] = str(self.base / "b/src")
        data = herdr.request({})
        self.assertEqual(len(data["groups"]), 2)
        self.assertEqual(data["groups"][0]["members"][0]["parentID"], "t1@1")
        with self.assertRaises(ValueError):
            herdr.request(dict(key=data["key"], pair=["t2@1", "t6@1"]))
        herdr.record("herdr:t1@1", "t1@1", "t2@1", "old")
        herdr.record("herdr:t1@1", "t1@1", "t6@1", "other")
        self.assertEqual([r["body"] for r in herdr.request({})["notes"]], ["old"])
        with patch.dict(herdr.os.environ, HC_TERMINAL_ID="t2"):
            self.assertFalse(hc_delivery.capture(["send", "t6", "skip"]))

    def test_invalid_mirror_isolated(self):
        (self.base / ".ferret").mkdir()
        (self.base / ".ferret/binding.json").write_text("{}")
        data = herdr.request({})
        self.assertEqual(len(data["groups"]), 4)
        self.assertTrue(all(group["key"].startswith("unknown:") for group in data["groups"]))

    def disconnect(self, key, link):
        herdr.request(dict(key=key, pair=["t2@1", "t6@1"], disconnect=link))

    def deliveries(self):
        return [p for method, p in self.calls if method == "terminal.send"]

    def test_disconnect_waits_for_each_side_and_cancels_intros(self):
        key, link = self.connect()
        self.disconnect(key, link)
        self.assertTrue(peer_links.notify()["again"])
        self.assertTrue(peer_links.notify()["pending"])
        self.rows[-1]["status"]["state"] = "blocked"
        self.assertTrue(peer_links.notify()["pending"])
        self.rows[-1]["status"]["state"] = "idle"
        self.assertTrue(peer_links.notify()["again"])
        self.assertFalse(peer_links.notify()["pending"])
        self.assertEqual([m["terminal"] for m in self.deliveries()], ["t2", "t6"])
        self.assertTrue(all("自由通信已断开" in m["text"] for m in self.deliveries()))
        with patch.dict(herdr.os.environ, HC_TERMINAL_ID="t2"):
            self.assertTrue(hc_delivery.capture(["send", "t1", "result"]))

    def test_disconnect_never_targets_reused_address(self):
        key, link = self.connect()
        self.disconnect(key, link)
        self.rows[-1]["created_ms"] += 1
        self.rows[-1]["status"]["state"] = "idle"
        peer_links.notify()
        self.assertFalse(peer_links.notify()["pending"])
        self.assertEqual([m["terminal"] for m in self.deliveries()], ["t2"])

    def test_reconnect_during_farewell(self):
        key, link = self.connect()
        self.disconnect(key, link)
        def reconnect(method, params, **kwargs):
            if method == "terminal.send":
                herdr.request(dict(key=key, pair=["t2@1", "t6@1"]))
            return self.rpc(method, params, **kwargs)
        with patch.object(herdr, "_rpc", reconnect):
            peer_links.notify()
        self.assertFalse(self.deliveries())
        with self.assertRaises(ValueError):
            self.disconnect(key, link)
        self.rows[-1]["status"]["state"] = "idle"
        for _ in range(3):
            peer_links.notify()
        self.assertEqual(len(self.deliveries()), 2)
        self.assertTrue(all(link not in m["text"] for m in self.deliveries()))
        self.assertFalse(peer_links.marker().exists())

    def test_revocation_before_socket_write(self):
        def revoke(method, params, **kwargs):
            if method == "terminal.send":
                self.disconnect(key, link)
            return self.rpc(method, params, **kwargs)
        key, link = self.connect()
        with patch.object(herdr, "_rpc", revoke):
            peer_links.notify()
        self.assertFalse(self.deliveries())
        key, link = self.connect()
        self.rows[-1]["status"]["state"] = "idle"
        with patch.object(herdr, "_rpc", revoke), patch.dict(herdr.os.environ, HC_TERMINAL_ID="t2"):
            with self.assertRaises(peer_links.LinkClosed):
                peer_links.send(link, "cancel")
        self.assertFalse(self.deliveries())
        self.assertFalse(herdr.request({})["notes"])

    def test_uncertain_disconnect_receipt_never_repeated(self):
        key, link = self.connect()
        self.disconnect(key, link)
        def timeout(method, params, **kwargs):
            result = self.rpc(method, params, **kwargs)
            if method == "terminal.send":
                raise TimeoutError()
            return result
        with patch.object(herdr, "_rpc", timeout), self.assertRaises(TimeoutError):
            peer_links.notify()
        self.assertTrue(peer_links.notify()["pending"])
        self.assertEqual(len(self.deliveries()), 1)

    def test_done_is_idle_for_ui_and_delivery(self):
        self.rows[1]["status"]["state"] = "done"
        group = herdr.request({})["groups"][0]
        target = group["members"][0]
        self.assertEqual(target["state"], "idle")
        self.assertTrue(target["canSend"])
        herdr.request(dict(key=group["key"], to=target["id"], text="check"))
        self.assertEqual(len(self.deliveries()), 1)
        self.assertIsNone(self.deliveries()[0]["if"])
        for state in ("working", "blocked", "error", "unknown"):
            self.rows[1]["status"]["state"] = state
            with self.assertRaises(herdr.NotReady):
                herdr.deliver(target, "cancel")
        self.assertEqual(len(self.deliveries()), 1)

    def test_notice_waits_if_done_turns_busy(self):
        self.rows[1]["status"]["state"] = "done"
        key, link = self.connect()
        self.disconnect(key, link)
        def change(method, params, **kwargs):
            if method == "terminal.get":
                self.rows[1]["status"]["state"] = "working"
            return self.rpc(method, params, **kwargs)
        with patch.object(herdr, "_rpc", change):
            self.assertTrue(peer_links.notify()["pending"])
        self.assertFalse(self.deliveries())
        self.rows[1]["status"]["state"] = "done"
        self.assertTrue(peer_links.notify()["again"])
        self.assertEqual(len(self.deliveries()), 1)

    def test_discovery_normalizes_done(self):
        from codex_switch import sessions
        def runner(args):
            if args[1] == "ls":
                return [dict(agent="codex", address="t1", state="live")]
            return dict(status=dict(state="done", app="codex"), foreground=dict(pid=101))
        result = sessions.discover_sessions(runner, self.base)
        self.assertEqual(result["sessions"][0]["state"], "idle")
