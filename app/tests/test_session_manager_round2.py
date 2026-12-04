"""Round 2 regression checks: identity, SQLite, retries, writers, booleans."""

import json
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import session_fixtures as fx

sys.path.insert(0, os.path.join(fx.PROJECT, "scripts"))
from session_manager import agy_cleanup, agy_support, cli, common


class SessionManagerRound2Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ferret-session-round2-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def path(self, *parts):
        return os.path.join(self.tmp, *parts)

    def delete(self, items, *roots, expect=0):
        return fx.run_cli("delete", "--items-json", json.dumps(items), *roots, expect=expect)

    def inspect(self, source, uuid, *roots):
        return fx.run_cli("inspect", "--source", source, "--id", uuid, *roots)

    # ---------------- atomic writes and boolean parsing ----------------

    def test_parse_items_rejects_numeric_booleans_before_dedup(self):
        for value in (0, 1, 1.0, None):
            with self.assertRaises(common.SessionError):
                cli._parse_items(json.dumps(
                    [{"source": "agy-cli", "id": fx.U1, "includeArtifacts": value}]), True)
        duplicate = [
            {"source": "agy-cli", "id": fx.U1, "includeArtifacts": False},
            {"source": "agy-cli", "id": fx.U1, "includeArtifacts": "maybe"},
        ]
        with self.assertRaises(common.SessionError):
            cli._parse_items(json.dumps(duplicate), True)

    # ---------------- SQLite roots, sidecars and snapshots ----------------

    def test_sqlite_root_symlink_is_rejected(self):
        fixture = fx.make_codex(self.tmp)
        link = self.path("codex-link")
        os.symlink(fixture["home"], link)
        code, error = fx.run_cli("inspect", "--source", "codex", "--id", fx.U1,
                                 "--codex-home", link, expect=None)
        self.assertEqual(code, 2)
        self.assertIn("软链接", error["error"])
        _, result = self.delete([{"source": "codex", "id": fx.U1}],
                                "--codex-home", link, "--allow-direct-for-test")
        self.assertEqual(result["items"][0]["status"], "failed")
        self.assertTrue(os.path.exists(fixture["rollouts"][fx.U1]))

    def test_agy_root_symlink_is_rejected(self):
        fixture = fx.make_agy(self.tmp, "cli-root")
        link = self.path("agy-link")
        os.symlink(fixture["root"], link)
        database = os.path.join(fixture["root"], "conversations", fx.U1 + ".db")
        _, result = self.delete([{"source": "agy-cli", "id": fx.U1}],
                                "--agy-cli-home", link, "--allow-direct-for-test")
        self.assertEqual(result["items"][0]["status"], "failed")
        self.assertTrue(os.path.exists(database))

    def test_codex_sidecar_symlink_blocks_prune(self):
        fixture = fx.make_codex(self.tmp)
        outside = self.path("outside-wal")
        with open(outside, "w") as handle:
            handle.write("outside")
        os.symlink(outside, os.path.join(fixture["home"], "logs_2.sqlite-wal"))
        _, result = self.delete([{"source": "codex", "id": fx.U1}],
                                "--codex-home", fixture["home"], "--allow-direct-for-test")
        item = result["items"][0]
        self.assertEqual(item["status"], "partial")
        self.assertTrue(any("伴随" in residual["reason"] or "软链接" in residual["reason"]
                            for residual in item["residuals"]))
        with open(outside) as handle:
            self.assertEqual(handle.read(), "outside")

    def test_agy_summary_db_symlink_is_rejected(self):
        fixture = fx.make_agy(self.tmp, "cli-root")
        outside = self.path("outside-summary.db")
        fx.sqlite(outside, [
            "CREATE TABLE conversation_summaries (conversation_id TEXT PRIMARY KEY, title TEXT, "
            "preview TEXT, workspace_uris TEXT, last_modified_time TEXT, parent_conversation_id TEXT)",
        ], [("INSERT INTO conversation_summaries VALUES (?,?,?,?,?,?)",
             (fx.U1, "outside", "", "[]", "", ""))])
        os.unlink(fixture["summaries"])
        os.symlink(outside, fixture["summaries"])
        _, result = self.delete([{"source": "agy-cli", "id": fx.U1}],
                                "--agy-cli-home", fixture["root"], "--allow-direct-for-test")
        item = result["items"][0]
        self.assertEqual(item["status"], "failed")
        self.assertIn("软链接", item["error"])
        residuals = []
        agy_support.prune_summaries(fixture["root"], fx.U1, [], residuals)
        self.assertTrue(any("软链接" in residual["reason"] for residual in residuals))
        connection = sqlite3.connect(outside)
        try:
            self.assertEqual(connection.execute(
                "SELECT COUNT(*) FROM conversation_summaries").fetchone()[0], 1)
        finally:
            connection.close()

    def test_agy_summary_sidecar_symlink_is_rejected(self):
        fixture = fx.make_agy(self.tmp, "cli-root")
        outside = self.path("outside-summary-wal")
        with open(outside, "w") as handle:
            handle.write("outside")
        os.symlink(outside, fixture["summaries"] + "-wal")
        _, result = self.delete([{"source": "agy-cli", "id": fx.U1}],
                                "--agy-cli-home", fixture["root"], "--allow-direct-for-test")
        item = result["items"][0]
        self.assertEqual(item["status"], "failed")
        self.assertIn("伴随", item["error"])
        residuals = []
        agy_support.prune_summaries(fixture["root"], fx.U1, [], residuals)
        self.assertTrue(any("伴随" in residual["reason"] for residual in residuals))
        with open(outside) as handle:
            self.assertEqual(handle.read(), "outside")

    def test_sqlite_component_symlink_is_rejected(self):
        root = self.path("nested-root")
        os.makedirs(root)
        real = self.path("outside-dir")
        os.makedirs(real)
        fx.sqlite(os.path.join(real, "db.sqlite"), [
            "CREATE TABLE t (x TEXT)",
        ], [("INSERT INTO t VALUES (?)", ("value",))])
        os.symlink(real, os.path.join(root, "storages"))
        with self.assertRaises(common.SessionError):
            common.sqlite_rows(os.path.join(root, "storages", "db.sqlite"),
                               [("SELECT * FROM t", ())], root)
        connection = sqlite3.connect(os.path.join(real, "db.sqlite"))
        try:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM t").fetchone()[0], 1)
        finally:
            connection.close()

    # ---------------- AGY unverifiable/suspect paths ----------------

    def test_agy_dangling_body_symlink_does_not_become_orphan(self):
        fixture = fx.make_agy(self.tmp, "cli-root")
        database = os.path.join(fixture["root"], "conversations", fx.U1 + ".db")
        os.unlink(database)
        os.symlink(self.path("missing-target.db"), database)
        _, result = self.delete([{"source": "agy-cli", "id": fx.U1}],
                                "--agy-cli-home", fixture["root"], "--allow-direct-for-test",
                                "--include-artifacts", "true")
        item = result["items"][0]
        self.assertEqual(item["status"], "failed")
        self.assertIn("无法安全验证", item["error"])
        self.assertTrue(os.path.isdir(os.path.join(fixture["root"], "brain", fx.U1)))

    def test_agy_conversations_symlink_does_not_become_orphan(self):
        fixture = fx.make_agy(self.tmp, "cli-root")
        outside = self.path("outside-conversations")
        os.makedirs(outside)
        os.rename(os.path.join(fixture["root"], "conversations"),
                  os.path.join(fixture["root"], "conversations-real"))
        os.symlink(outside, os.path.join(fixture["root"], "conversations"))
        _, result = self.delete([{"source": "agy-cli", "id": fx.U1}],
                                "--agy-cli-home", fixture["root"], "--allow-direct-for-test",
                                "--include-artifacts", "true")
        self.assertEqual(result["items"][0]["status"], "failed")
        self.assertTrue(os.path.isdir(os.path.join(fixture["root"], "brain", fx.U1)))

    def test_agy_preview_identity_reaches_final_delete(self):
        fixture = fx.make_agy(self.tmp, "cli-root")
        database = os.path.join(fixture["root"], "conversations", fx.U1 + ".db")
        identity = {entry["path"]: "0:0"
                    for entry in agy_cleanup.files(fixture["root"], fx.U1)}
        residuals = []
        removed, _ = agy_cleanup.remove_files(
            fixture["root"], fx.U1, identity, True, residuals)
        self.assertEqual(removed, [])
        self.assertTrue(residuals)
        self.assertTrue(os.path.exists(database))

    def test_codex_native_precheck_rejects_unsafe_shared_db(self):
        binary = "/opt/homebrew/bin/codex"
        if not os.path.isfile(binary):
            self.skipTest("native codex unavailable")
        fixture = fx.make_codex(self.tmp)
        outside = self.path("outside-native-wal")
        with open(outside, "w") as handle:
            handle.write("outside")
        os.symlink(outside, os.path.join(fixture["home"], "logs_2.sqlite-wal"))
        _, result = self.delete([{"source": "codex", "id": fx.U1}],
                                "--codex-home", fixture["home"])
        item = result["items"][0]
        self.assertEqual(item["status"], "failed")
        self.assertIn("伴随", item["error"])
        self.assertTrue(os.path.exists(fixture["rollouts"][fx.U1]))
        with open(outside) as handle:
            self.assertEqual(handle.read(), "outside")

    def test_dsh_directory_symlink_returns_partial(self):
        fixture = fx.make_dsh(self.tmp)
        roots = ("--dsh-home", fixture["dsh"], "--dsh-tui-home", fixture["tui"])
        victim = self.path("victim-dir")
        os.makedirs(victim)
        os.symlink(victim, os.path.join(fixture["dir"](fx.U1), "link"))
        _, result = self.delete([{"source": "dsh", "id": fx.U1}], *roots)
        item = result["items"][0]
        self.assertEqual(item["status"], "partial")
        self.assertTrue(any("软链接" in residual["reason"] for residual in item["residuals"]))
        self.assertTrue(os.path.isdir(victim))
        self.assertTrue(os.path.isdir(fixture["dir"](fx.U1)))

    # ---------------- Codex retry after the body is gone ----------------

    def _seed_codex_shared_rows(self, home):
        fx.sqlite(os.path.join(home, "state_5.sqlite"), rows=[
            ("INSERT INTO thread_read_receipts VALUES (?)", (fx.U1,)),
            ("INSERT INTO thread_spawn_edges VALUES (?,?)", (fx.U1, fx.U2)),
            ("INSERT INTO session_model_ids VALUES (?)", (fx.U1,)),
        ])
        fx.sqlite(os.path.join(home, "logs_2.sqlite"), rows=[
            ("INSERT INTO logs (thread_id, body) VALUES (?,?)", (fx.U1, "x")),
        ])
        for name, key in (("history.jsonl", "session_id"), ("session_index.jsonl", "id")):
            with open(os.path.join(home, name), "a") as handle:
                handle.write(json.dumps({key: fx.U1}) + "\n")

    def test_codex_retry_cleans_shared_records_without_body(self):
        fixture = fx.make_codex(self.tmp)
        _, first = self.delete([{"source": "codex", "id": fx.U1}],
                               "--codex-home", fixture["home"], "--allow-direct-for-test")
        self.assertEqual(first["items"][0]["status"], "deleted")
        self._seed_codex_shared_rows(fixture["home"])
        _, result = self.delete([{"source": "codex", "id": fx.U1}],
                                "--codex-home", fixture["home"], "--allow-direct-for-test")
        item = result["items"][0]
        self.assertEqual(item["status"], "deleted")
        connection = sqlite3.connect(os.path.join(fixture["home"], "state_5.sqlite"))
        try:
            self.assertEqual(connection.execute(
                "SELECT COUNT(*) FROM thread_read_receipts WHERE thread_id=?",
                (fx.U1,)).fetchone()[0], 0)
        finally:
            connection.close()
        for name, key in (("history.jsonl", "session_id"), ("session_index.jsonl", "id")):
            with open(os.path.join(fixture["home"], name)) as handle:
                self.assertNotIn(fx.U1, [json.loads(line).get(key) for line in handle])

    def test_codex_held_shared_record_retries_to_deleted(self):
        fixture = fx.make_codex(self.tmp)
        self.delete([{"source": "codex", "id": fx.U1}],
                    "--codex-home", fixture["home"], "--allow-direct-for-test")
        self._seed_codex_shared_rows(fixture["home"])
        history = os.path.join(fixture["home"], "history.jsonl")
        handle = os.open(history, os.O_RDONLY)
        try:
            _, first = self.delete([{"source": "codex", "id": fx.U1}],
                                   "--codex-home", fixture["home"], "--allow-direct-for-test")
        finally:
            os.close(handle)
        self.assertEqual(first["items"][0]["status"], "partial")
        _, result = self.delete([{"source": "codex", "id": fx.U1}],
                                "--codex-home", fixture["home"], "--allow-direct-for-test")
        self.assertEqual(result["items"][0]["status"], "deleted")
        with open(history) as stream:
            ids = [json.loads(line).get("session_id") for line in stream]
        self.assertNotIn(fx.U1, ids)
        self.assertIn(fx.U2, ids)

    # ---------------- AGY retry after the body is gone ----------------

    def test_agy_retry_cleans_orphan_records(self):
        fixture = fx.make_agy(self.tmp, "cli-root")
        _, first = self.delete([{"source": "agy-cli", "id": fx.U1}],
                               "--agy-cli-home", fixture["root"], "--allow-direct-for-test",
                               "--include-artifacts", "true")
        self.assertEqual(first["items"][0]["status"], "deleted")
        brain = os.path.join(fixture["root"], "brain", fx.U1)
        os.makedirs(brain)
        for relative in ("annotations/%s.pbtxt" % fx.U1, "presence/%s.lock" % fx.U1):
            with open(os.path.join(fixture["root"], relative), "w") as handle:
                handle.write("again")
        fx.sqlite(fixture["summaries"], rows=[
            ("INSERT INTO conversation_summaries VALUES (?,?,?,?,?,?)",
             (fx.U1, "again", "", "[]", "", ""))])
        with open(os.path.join(fixture["root"], "history.jsonl"), "a") as handle:
            handle.write(json.dumps({"conversationId": fx.U1}) + "\n")
        _, result = self.delete([{"source": "agy-cli", "id": fx.U1}],
                                "--agy-cli-home", fixture["root"], "--allow-direct-for-test",
                                "--include-artifacts", "true")
        self.assertEqual(result["items"][0]["status"], "deleted")
        self.assertFalse(os.path.exists(brain))
        connection = sqlite3.connect(fixture["summaries"])
        try:
            self.assertEqual(connection.execute(
                "SELECT COUNT(*) FROM conversation_summaries WHERE conversation_id=?",
                (fx.U1,)).fetchone()[0], 0)
        finally:
            connection.close()

    def test_agy_held_history_retries_to_deleted(self):
        fixture = fx.make_agy(self.tmp, "cli-root")
        history = os.path.join(fixture["root"], "history.jsonl")
        handle = os.open(history, os.O_RDONLY)
        try:
            _, first = self.delete([{"source": "agy-cli", "id": fx.U1}],
                                   "--agy-cli-home", fixture["root"], "--allow-direct-for-test",
                                   "--include-artifacts", "true")
        finally:
            os.close(handle)
        self.assertEqual(first["items"][0]["status"], "partial")
        _, result = self.delete([{"source": "agy-cli", "id": fx.U1}],
                                "--agy-cli-home", fixture["root"], "--allow-direct-for-test",
                                "--include-artifacts", "true")
        self.assertEqual(result["items"][0]["status"], "deleted")
        with open(history) as stream:
            ids = [json.loads(line).get("conversationId") for line in stream]
        self.assertNotIn(fx.U1, ids)
        self.assertIn(fx.U2, ids)

    # ---------------- DSH writers, orphan directories and retries ----------------

    def test_dsh_session_list_writer_blocks(self):
        fixture = fx.make_dsh(self.tmp)
        roots = ("--dsh-home", fixture["dsh"], "--dsh-tui-home", fixture["tui"])
        lists = os.path.join(fixture["tui"], "session-lists", "list.json")
        handle = os.open(lists, os.O_RDONLY)
        try:
            _, result = self.delete([{"source": "dsh", "id": fx.U1}], *roots)
        finally:
            os.close(handle)
        self.assertEqual(result["items"][0]["status"], "blocked")
        with open(lists) as stream:
            self.assertIn(fx.U1, [row["id"] for row in json.load(stream)["rows"]])

    def test_dsh_directory_without_body_is_cleaned(self):
        fixture = fx.make_dsh(self.tmp)
        roots = ("--dsh-home", fixture["dsh"], "--dsh-tui-home", fixture["tui"])
        body = os.path.join(fixture["dir"](fx.U1), "session.v4.jsonl.zstd")
        os.unlink(body)
        _, result = self.delete([{"source": "dsh", "id": fx.U1}], *roots)
        self.assertEqual(result["items"][0]["status"], "deleted")
        self.assertFalse(os.path.exists(fixture["dir"](fx.U1)))

    def test_dsh_partial_then_retry_becomes_deleted(self):
        fixture = fx.make_dsh(self.tmp)
        roots = ("--dsh-home", fixture["dsh"], "--dsh-tui-home", fixture["tui"])
        agent = os.path.join(fixture["tui"], "agent-view-sessions.json")
        with open(agent, "w") as handle:
            handle.write("{broken")
        _, first = self.delete([{"source": "dsh", "id": fx.U1}], *roots)
        self.assertEqual(first["items"][0]["status"], "partial")
        self.assertTrue(any("agent-view" in residual["path"]
                            for residual in first["items"][0]["residuals"]))
        self.assertFalse(os.path.exists(fixture["dir"](fx.U1)))
        with open(agent, "w") as handle:
            json.dump({}, handle)
        _, second = self.delete([{"source": "dsh", "id": fx.U1}], *roots)
        self.assertEqual(second["items"][0]["status"], "deleted")

    def test_dsh_other_root_session_list_is_ignored(self):
        fixture = fx.make_dsh(self.tmp)
        roots = ("--dsh-home", fixture["dsh"], "--dsh-tui-home", fixture["tui"])
        other = self.path("other-root")
        os.makedirs(other)
        extra = os.path.join(fixture["tui"], "session-lists", "other.json")
        with open(extra, "w") as handle:
            json.dump({"version": 1,
                       "source": json.dumps(["session-persistence-jsonl", other, "zstd"]),
                       "rows": [{"id": fx.U1}]}, handle)
        _, result = self.delete([{"source": "dsh", "id": fx.U1}], *roots)
        self.assertEqual(result["items"][0]["status"], "deleted")
        with open(extra) as handle:
            self.assertEqual([row["id"] for row in json.load(handle)["rows"]], [fx.U1])


if __name__ == "__main__":
    unittest.main()
