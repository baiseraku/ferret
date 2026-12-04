import fcntl
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import session_fixtures as fx


class SessionManagerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ferret-session-test-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def path(self, *parts):
        return os.path.join(self.tmp, *parts)

    def delete(self, items, *roots, expect=0):
        return fx.run_cli("delete", "--items-json", json.dumps(items), *roots, expect=expect)
    def inspect(self, source, uuid, *roots):
        return fx.run_cli("inspect", "--source", source, "--id", uuid, *roots)

    # ---------------- Codex ----------------

    def test_codex_discovery_preview_and_zero_side_effects(self):
        fixture = fx.make_codex(self.tmp)
        database = os.path.join(fixture["home"], "state_5.sqlite")
        before = os.stat(database).st_mtime_ns
        _, listing = fx.run_cli("list", "--source", "codex", "--codex-home", fixture["home"])
        self.assertEqual(sorted(item["id"] for item in listing["items"]), [fx.U1, fx.U2])
        self.assertEqual({item["id"]: item["title"] for item in listing["items"]}[fx.U1], "title one")
        self.assertGreater(listing["items"][0]["bytes"], 0)
        self.assertFalse(listing["items"][0]["isActive"])
        _, detail = self.inspect("codex", fx.U1, "--codex-home", fixture["home"])
        self.assertTrue(detail["canDelete"])
        self.assertEqual(sorted(entry["kind"] for entry in detail["files"]),
                         ["rollout", "shell-snapshot", "tui-reference"])
        self.assertEqual(detail["preview"], ["question one", "answer one"])
        tables = {record["table"] for record in detail["records"]}
        self.assertTrue({"threads", "thread_turns", "logs"} <= tables)
        self.assertEqual(os.stat(database).st_mtime_ns, before)
        self.assertFalse(os.path.exists(database + "-wal") or os.path.exists(database + "-shm"))

    def test_codex_delete_removes_exactly_one_session(self):
        fixture = fx.make_codex(self.tmp)
        _, detail = self.inspect("codex", fx.U1, "--codex-home", fixture["home"])
        _, result = self.delete(
            [{"source": "codex", "id": fx.U1, "identity": fx.identity_map(detail)}],
            "--codex-home", fixture["home"], "--allow-direct-for-test")
        item = result["items"][0]
        self.assertEqual(item["status"], "deleted")
        self.assertTrue(item["prunedRecords"])
        self.assertFalse(os.path.exists(fixture["rollouts"][fx.U1]))
        self.assertTrue(os.path.exists(fixture["rollouts"][fx.U2]))
        self.assertTrue(os.path.exists(os.path.join(fixture["home"], "attachments", "shared",
                                                    "payload")))
        connection = sqlite3.connect(os.path.join(fixture["home"], "state_5.sqlite"))
        try:
            self.assertEqual([row[0] for row in connection.execute("SELECT id FROM threads")],
                             [fx.U2])
            self.assertEqual(connection.execute(
                "SELECT COUNT(*) FROM thread_spawn_edges").fetchone()[0], 0)
        finally:
            connection.close()
        logs = sqlite3.connect(os.path.join(fixture["home"], "logs_2.sqlite"))
        try:
            self.assertEqual(sorted((row[0] for row in logs.execute("SELECT thread_id FROM logs")),
                                key=str), [fx.U2, None])
        finally:
            logs.close()
        with open(os.path.join(fixture["home"], "session_index.jsonl")) as handle:
            self.assertEqual([json.loads(line)["id"] for line in handle], [fx.U2])
        with open(os.path.join(fixture["home"], "history.jsonl")) as handle:
            self.assertEqual([json.loads(line)["session_id"] for line in handle], [fx.U2])

    def test_codex_active_writer_blocks(self):
        fixture = fx.make_codex(self.tmp)
        handle = os.open(fixture["rollouts"][fx.U1], os.O_RDONLY)
        try:
            _, result = self.delete([{"source": "codex", "id": fx.U1}],
                                    "--codex-home", fixture["home"], "--allow-direct-for-test")
        finally:
            os.close(handle)
        self.assertEqual(result["items"][0]["status"], "blocked")
        self.assertIn("活跃", result["items"][0]["error"])
        self.assertTrue(os.path.exists(fixture["rollouts"][fx.U1]))

    def test_native_codex_delete_isolated(self):
        binary = "/opt/homebrew/bin/codex"
        real = os.path.expanduser("~/.codex/state_5.sqlite")
        if not os.path.isfile(binary) or not os.path.isfile(real):
            self.skipTest("native codex unavailable")
        home = self.path("native-codex")
        os.makedirs(home)
        shutil.copyfile(real, os.path.join(home, "state_5.sqlite"))
        connection = sqlite3.connect(os.path.join(home, "state_5.sqlite"))
        try:
            uuid, rollout = connection.execute(
                "SELECT id, rollout_path FROM threads ORDER BY updated_at DESC LIMIT 1").fetchone()
            folder = os.path.join(home, "sessions", "2026", "12", "03")
            os.makedirs(folder)
            copied = os.path.join(folder, os.path.basename(rollout))
            shutil.copyfile(rollout, copied)
            connection.execute("UPDATE threads SET rollout_path=? WHERE id=?", (copied, uuid))
            connection.commit()
        finally:
            connection.close()
        _, detail = self.inspect("codex", uuid, "--codex-home", home)
        _, result = self.delete(
            [{"source": "codex", "id": uuid, "identity": fx.identity_map(detail)}],
            "--codex-home", home)
        self.assertIn(result["items"][0]["status"], ("deleted", "partial"))
        self.assertFalse(os.path.exists(copied))
        connection = sqlite3.connect(os.path.join(home, "state_5.sqlite"))
        try:
            self.assertEqual(connection.execute(
                "SELECT COUNT(*) FROM threads WHERE id=?", (uuid,)).fetchone()[0], 0)
            self.assertGreater(connection.execute("SELECT COUNT(*) FROM threads").fetchone()[0], 0)
        finally:
            connection.close()

    # ---------------- Antigravity ----------------

    def test_agy_discovery_inspect_and_delete(self):
        fixture = fx.make_agy(self.tmp, "cli-root")
        summaries = os.path.join(fixture["root"], "conversation_summaries.db")
        before = os.stat(summaries).st_mtime_ns
        _, listing = fx.run_cli("list", "--source", "agy", "--agy-cli-home", fixture["root"],
                                "--agy-desktop-home", self.path("missing-desktop"))
        self.assertEqual(len(listing["items"]), 2)
        self.assertEqual(listing["items"][0]["title"], "agy one")
        self.assertEqual(os.stat(summaries).st_mtime_ns, before)
        _, detail = self.inspect("agy-cli", fx.U1, "--agy-cli-home", fixture["root"])
        self.assertTrue(detail["canDelete"])
        kinds = {entry["kind"] for entry in detail["files"]}
        self.assertTrue({"session-db", "brain-artifacts", "presence-lock"} <= kinds)
        self.assertIn("conversations_fts", {record["table"] for record in detail["records"]})
        _, result = self.delete(
            [{"source": "agy-cli", "id": fx.U1, "identity": fx.identity_map(detail)}],
            "--agy-cli-home", fixture["root"], "--allow-direct-for-test")
        self.assertEqual(result["items"][0]["status"], "deleted")
        for relative in ("conversations/%s.db" % fx.U1, "conversations_precompact/%s.db" % fx.U1,
                         "annotations/%s.pbtxt" % fx.U1, "presence/%s.lock" % fx.U1,
                         "brain/%s" % fx.U1):
            self.assertFalse(os.path.exists(os.path.join(fixture["root"], relative)), relative)
        for relative in ("conversations/%s.db" % fx.U2, "brain/%s" % fx.U2, "implicit/keep.pb"):
            self.assertTrue(os.path.exists(os.path.join(fixture["root"], relative)), relative)
        connection = sqlite3.connect(summaries)
        try:
            self.assertEqual([row[0] for row in connection.execute(
                "SELECT conversation_id FROM conversation_summaries")], [fx.U2])
            self.assertEqual([row[0] for row in connection.execute(
                "SELECT conversation_id FROM conversations_fts")], [fx.U2])
        finally:
            connection.close()
        with open(os.path.join(fixture["root"], "history.jsonl")) as handle:
            self.assertEqual([json.loads(line)["conversationId"] for line in handle], [fx.U2])

    def test_agy_cross_root_projection_is_not_a_conversation(self):
        fixture = fx.make_agy(self.tmp, "cli-root")
        desktop = os.path.join(self.tmp, "antigravity")
        os.makedirs(os.path.join(desktop, "conversations"))
        os.makedirs(os.path.join(desktop, "brain", fx.U1, "scratch"))
        with open(os.path.join(desktop, "brain", fx.U1, "scratch", "note"), "w") as handle:
            handle.write("orphan")
        fx.sqlite(os.path.join(desktop, "conversation_summaries.db"), [
            "CREATE TABLE conversation_summaries (conversation_id TEXT PRIMARY KEY, title TEXT, "
            "preview TEXT, workspace_uris TEXT, last_modified_time TEXT, parent_conversation_id TEXT)",
        ], [("INSERT INTO conversation_summaries VALUES (?,?,?,?,?,?)",
             (fx.U1, "cross", "", "[]", "2026-12-03 00:00:00+00:00", ""))])
        _, listing = fx.run_cli("list", "--source", "agy", "--agy-cli-home", fixture["root"],
                                "--agy-desktop-home", desktop)
        desktop_items = [item for item in listing["items"] if item["source"] == "agy-desktop"]
        self.assertEqual([(item["id"], item["kind"]) for item in desktop_items],
                         [(fx.U1, "orphan_brain")])
        _, result = self.delete([{"source": "agy-desktop", "id": fx.U1}],
                                "--agy-desktop-home", desktop, "--include-artifacts", "false")
        self.assertEqual(result["items"][0]["status"], "deleted")
        self.assertTrue(os.path.exists(os.path.join(desktop, "brain", fx.U1)))
        connection = sqlite3.connect(os.path.join(desktop, "conversation_summaries.db"))
        try:
            self.assertEqual(connection.execute(
                "SELECT COUNT(*) FROM conversation_summaries WHERE conversation_id=?",
                (fx.U1,)).fetchone()[0], 0)
        finally:
            connection.close()
        _, result = self.delete([{"source": "agy-desktop", "id": fx.U1}],
                                "--agy-desktop-home", desktop, "--include-artifacts", "true")
        self.assertEqual(result["items"][0]["status"], "deleted")
        self.assertFalse(os.path.exists(os.path.join(desktop, "brain", fx.U1)))
        self.assertTrue(os.path.exists(os.path.join(fixture["root"], "conversations", fx.U1 + ".db")))

    # ---------------- DSH ----------------

    def test_dsh_discovery_inspect_and_delete(self):
        fixture = fx.make_dsh(self.tmp)
        roots = ("--dsh-home", fixture["dsh"], "--dsh-tui-home", fixture["tui"])
        _, listing = fx.run_cli("list", "--source", "dsh", *roots)
        self.assertEqual(len(listing["items"]), 2)
        self.assertEqual(listing["items"][0]["title"], "dsh 1111")
        self.assertEqual(listing["items"][0]["model"], "deepseek-flash")
        self.assertFalse(listing["items"][0]["isActive"])
        _, detail = self.inspect("dsh", fx.U1, *roots)
        self.assertTrue(detail["canDelete"])
        _, result = self.delete(
            [{"source": "dsh", "id": fx.U1, "identity": fx.identity_map(detail)}], *roots)
        self.assertEqual(result["items"][0]["status"], "deleted")
        self.assertFalse(os.path.exists(fixture["dir"](fx.U1)))
        self.assertTrue(os.path.exists(fixture["dir"](fx.U2)))
        self.assertTrue(os.path.exists(os.path.join(
            fixture["dsh"], "attachments", "v1", "objects", "aa", "blob")))
        self.assertFalse(os.path.exists(os.path.join(
            fixture["dsh"], "storages", "session_projcache", "sessions", fx.U1 + ".json")))
        with open(os.path.join(fixture["dsh"], "storages", "workspace.json")) as handle:
            workspace = json.load(handle)
        self.assertNotIn(fx.U1, workspace["tables"]["workspaces"]["w1"]["sessionIds"])
        self.assertEqual(workspace["global"]["archivedSessionIds"], [])
        with open(os.path.join(fixture["tui"], "resume.txt")) as handle:
            self.assertEqual(handle.read(), "")
        with open(os.path.join(fixture["tui"], "session-index.json")) as handle:
            self.assertNotIn(fx.U1, json.load(handle)["entries"])
        with open(os.path.join(fixture["tui"], "session-lists", "list.json")) as handle:
            self.assertEqual([row["id"] for row in json.load(handle)["rows"]], [fx.U2])

    def test_dsh_flock_mount_and_retry(self):
        fixture = fx.make_dsh(self.tmp)
        roots = ("--dsh-home", fixture["dsh"], "--dsh-tui-home", fixture["tui"])
        lock = os.path.join(fixture["dir"](fx.U1), "session.lock")
        handle = os.open(lock, os.O_RDONLY)
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            _, result = self.delete([{"source": "dsh", "id": fx.U1}], *roots)
            self.assertEqual(result["items"][0]["status"], "blocked")
            self.assertTrue(os.path.exists(lock))
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)
            os.close(handle)
        mounts = os.path.join(fixture["tui"], "session-mounts.json")
        with open(mounts, "w") as stream:
            json.dump({"version": 1, "owners": [{"pid": os.getpid(),
                                                 "sessionIds": [fx.U1]}]}, stream)
        _, result = self.delete([{"source": "dsh", "id": fx.U1}], *roots)
        self.assertEqual(result["items"][0]["status"], "blocked")
        with open(mounts, "w") as stream:
            json.dump({"version": 1, "owners": []}, stream)
        _, result = self.delete([{"source": "dsh", "id": fx.U1}], *roots)
        self.assertEqual(result["items"][0]["status"], "deleted")

    def test_batch_reports_blocked_and_deleted_separately(self):
        codex = fx.make_codex(self.tmp)
        dsh = fx.make_dsh(self.tmp)
        handle = os.open(codex["rollouts"][fx.U1], os.O_RDONLY)
        try:
            _, result = self.delete(
                [{"source": "codex", "id": fx.U1}, {"source": "dsh", "id": fx.U2}],
                "--codex-home", codex["home"], "--dsh-home", dsh["dsh"],
                "--dsh-tui-home", dsh["tui"], "--allow-direct-for-test")
        finally:
            os.close(handle)
        statuses = {item["id"]: item["status"] for item in result["items"]}
        self.assertEqual(statuses, {fx.U1: "blocked", fx.U2: "deleted"})
        self.assertEqual(result["summary"]["blocked"], 1)
        self.assertEqual(result["summary"]["deleted"], 1)
        self.assertFalse(os.path.exists(dsh["dir"](fx.U2)))

    def test_cli_validation_and_query(self):
        fixture = fx.make_codex(self.tmp)
        _, listing = fx.run_cli("list", "--source", "codex", "--codex-home", fixture["home"],
                                "--query", "two")
        self.assertEqual([item["id"] for item in listing["items"]], [fx.U2])
        code, error = fx.run_cli("list", "--source", "bogus", expect=None)
        self.assertNotEqual(code, 0)
        code, error = fx.run_cli("delete", "--items-json", "not-json", expect=None)
        self.assertEqual(code, 2)
        self.assertIn("JSON", error["error"])
        code, error = fx.run_cli("delete", "--items-json", json.dumps(
            [{"source": "codex", "id": "bad"}]), expect=None)
        self.assertEqual(code, 2)
        self.assertIn("UUID", error["error"])
        code, error = fx.run_cli("delete", "--items-json", json.dumps(
            [{"source": "other", "id": fx.U1}]), expect=None)
        self.assertEqual(code, 2)
        self.assertIn("来源", error["error"])
