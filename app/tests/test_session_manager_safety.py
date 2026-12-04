"""Safety and regression checks for the local session manager (isolated homes)."""

import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import session_fixtures as fx

sys.path.insert(0, os.path.join(fx.PROJECT, "scripts"))
from session_manager import cli, codex_store, common, dsh_store, fs_safe


class SessionManagerSafetyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ferret-session-safety-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def path(self, *parts):
        return os.path.join(self.tmp, *parts)

    def delete(self, items, *roots, expect=0):
        return fx.run_cli("delete", "--items-json", json.dumps(items), *roots, expect=expect)

    def inspect(self, source, uuid, *roots):
        return fx.run_cli("inspect", "--source", source, "--id", uuid, *roots)

    # ---------------- descriptor and pattern hygiene ----------------

    def test_open_parts_releases_descriptors(self):
        root = self.path("fd-root")
        os.makedirs(os.path.join(root, "deep", "nested"))
        with open(os.path.join(root, "deep", "nested", "file.jsonl"), "w") as handle:
            handle.write("{}\n")
        before = len(os.listdir("/dev/fd"))
        for _ in range(25):
            self.assertGreater(common.tree_stat(root, ["deep", "nested"])[0], 0)
            removable = os.path.join(root, "removable")
            os.makedirs(removable)
            with open(os.path.join(removable, "item"), "w") as handle:
                handle.write("x")
            common.remove_tree(root, ["removable"])
        after = len(os.listdir("/dev/fd"))
        self.assertLessEqual(after, before)

    def test_regexes_reject_trailing_newline(self):
        self.assertTrue(common.is_uuid(fx.U1))
        self.assertFalse(common.is_uuid(fx.U1 + "\n"))
        self.assertFalse(common.is_uuid(fx.U1 + "\r\n"))
        shell = re.compile(codex_store.SHELL_RE % re.escape(fx.U1))
        self.assertTrue(shell.match(fx.U1 + ".123.sh"))
        self.assertIsNone(shell.match(fx.U1 + ".123.sh\n"))
        self.assertTrue(dsh_store.SESSION_FILE_RE.match("session.v4.jsonl.zstd"))
        self.assertIsNone(dsh_store.SESSION_FILE_RE.match("session.v4.jsonl\n"))
        self.assertIsNone(dsh_store.SESSION_FILE_RE.match("session.jsonl.zstd\n"))

    def test_parse_items_requires_real_booleans(self):
        raw = json.dumps([{"source": "agy-cli", "id": fx.U1, "includeArtifacts": "false"}])
        parsed = cli._parse_items(raw, True)
        self.assertIs(parsed[0]["includeArtifacts"], False)
        parsed = cli._parse_items(json.dumps([{"source": "agy-cli", "id": fx.U1}]), True)
        self.assertIs(parsed[0]["includeArtifacts"], True)
        with self.assertRaises(common.SessionError):
            cli._parse_items(json.dumps(
                [{"source": "agy-cli", "id": fx.U1, "includeArtifacts": "maybe"}]), True)

    # ---------------- symlink and identity guards ----------------

    def test_remove_tree_rejects_identity_mismatch(self):
        root = self.path("tree-root")
        target = os.path.join(root, "victim")
        os.makedirs(os.path.join(target, "sub"))
        with open(os.path.join(target, "sub", "keep.txt"), "w") as handle:
            handle.write("keep")
        with self.assertRaises(common.SessionError):
            common.remove_tree(root, ["victim"], expected="0:0")
        self.assertTrue(os.path.isfile(os.path.join(target, "sub", "keep.txt")))
        size, paths = common.remove_tree(root, ["victim"])
        self.assertGreater(size, 0)
        self.assertTrue(paths)
        self.assertFalse(os.path.exists(target))

    def test_codex_sqlite_symlink_is_rejected(self):
        fixture = fx.make_codex(self.tmp)
        outside = self.path("outside-logs.sqlite")
        fx.sqlite(outside, [
            "CREATE TABLE logs (id INTEGER PRIMARY KEY, thread_id TEXT, body TEXT)",
        ], [("INSERT INTO logs (thread_id, body) VALUES (?,?)", (fx.U1, "outside"))])
        victim = os.path.join(fixture["home"], "logs_2.sqlite")
        os.unlink(victim)
        os.symlink(outside, victim)
        size = os.stat(outside).st_size
        _, result = self.delete([{"source": "codex", "id": fx.U1}],
                                "--codex-home", fixture["home"], "--allow-direct-for-test")
        item = result["items"][0]
        self.assertEqual(item["status"], "partial")
        self.assertTrue(any("软链接" in residual["reason"] for residual in item["residuals"]))
        self.assertEqual(os.stat(outside).st_size, size)
        connection = sqlite3.connect(outside)
        try:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM logs").fetchone()[0], 1)
        finally:
            connection.close()
        main = os.path.join(fixture["home"], "state_5.sqlite")
        os.unlink(main)
        os.symlink(outside, main)
        code, error = fx.run_cli("inspect", "--source", "codex", "--id", fx.U1,
                                 "--codex-home", fixture["home"], expect=None)
        self.assertEqual(code, 2)
        self.assertIn("软链接", error["error"])

    def test_agy_sqlite_symlink_is_rejected(self):
        fixture = fx.make_agy(self.tmp, "cli-root")
        outside = self.path("outside-conversation.db")
        fx.sqlite(outside, [
            "CREATE TABLE trajectory_meta (trajectory_id TEXT, cascade_id TEXT)",
        ], [("INSERT INTO trajectory_meta VALUES (?,?)", ("traj", fx.U1))])
        victim = os.path.join(fixture["root"], "conversations", fx.U1 + ".db")
        os.unlink(victim)
        os.symlink(outside, victim)
        _, result = self.delete([{"source": "agy-cli", "id": fx.U1}],
                                "--agy-cli-home", fixture["root"], "--allow-direct-for-test")
        item = result["items"][0]
        self.assertEqual(item["status"], "failed")
        self.assertIn("软链接", item["error"])
        connection = sqlite3.connect(outside)
        try:
            self.assertEqual(connection.execute(
                "SELECT COUNT(*) FROM trajectory_meta").fetchone()[0], 1)
        finally:
            connection.close()
        self.assertTrue(os.path.exists(os.path.join(fixture["root"], "brain", fx.U1)))

    def test_agy_delete_requires_own_cascade(self):
        fixture = fx.make_agy(self.tmp, "cli-root")
        database = os.path.join(fixture["root"], "conversations", fx.U3 + ".db")
        fx.sqlite(database, [
            "CREATE TABLE trajectory_meta (trajectory_id TEXT, cascade_id TEXT)",
        ], [("INSERT INTO trajectory_meta VALUES (?,?)", ("traj", fx.U2))])
        brain = os.path.join(fixture["root"], "brain", fx.U3)
        os.makedirs(brain)
        with open(os.path.join(brain, "note.txt"), "w") as handle:
            handle.write("keep")
        _, result = self.delete([{"source": "agy-cli", "id": fx.U3}],
                                "--agy-cli-home", fixture["root"], "--allow-direct-for-test")
        item = result["items"][0]
        self.assertEqual(item["status"], "failed")
        self.assertIn("归属", item["error"])
        self.assertTrue(os.path.isfile(database))
        self.assertTrue(os.path.isfile(os.path.join(brain, "note.txt")))

    def test_dsh_inject_and_last_used_failures_are_residuals(self):
        fixture = fx.make_dsh(self.tmp)
        roots = ("--dsh-home", fixture["dsh"], "--dsh-tui-home", fixture["tui"])
        inject = os.path.join(fixture["tui"], "inject", "servers.json")
        last = os.path.join(fixture["tui"], "last-used.json")
        for path in (inject, last):
            with open(path, "w") as handle:
                handle.write("{broken")
        _, first = self.delete([{"source": "dsh", "id": fx.U1}], *roots)
        item = first["items"][0]
        self.assertEqual(item["status"], "partial")
        self.assertTrue(any("inject" in residual["path"] or "servers.json" in residual["path"]
                            or "inject" in residual["reason"] for residual in item["residuals"]))
        self.assertTrue(any("last-used" in residual["path"]
                            for residual in item["residuals"]))
        with open(inject, "w") as handle:
            json.dump([], handle)
        with open(last, "w") as handle:
            json.dump({}, handle)
        _, second = self.delete([{"source": "dsh", "id": fx.U1}], *roots)
        self.assertEqual(second["items"][0]["status"], "deleted")

    # ---------------- moved cross-cutting safety cases ----------------

    def test_preview_identity_swap_rejected(self):
        fixture = fx.make_codex(self.tmp)
        _, detail = self.inspect("codex", fx.U1, "--codex-home", fixture["home"])
        victim = self.path("victim.txt")
        with open(victim, "w") as handle:
            handle.write("keep me")
        snapshot = os.path.join(fixture["home"], "shell_snapshots", fx.U1 + ".123.sh")
        os.unlink(snapshot)
        os.symlink(victim, snapshot)
        _, result = self.delete(
            [{"source": "codex", "id": fx.U1, "identity": fx.identity_map(detail)}],
            "--codex-home", fixture["home"], "--allow-direct-for-test")
        self.assertEqual(result["items"][0]["status"], "failed")
        self.assertIn("软链接", result["items"][0]["error"])
        with open(victim) as handle:
            self.assertEqual(handle.read(), "keep me")
        self.assertTrue(os.path.exists(fixture["rollouts"][fx.U1]))

    def test_codex_rejects_wide_paths_and_bad_ids(self):
        fixture = fx.make_codex(self.tmp)
        outside = self.path("outside.jsonl")
        with open(outside, "w") as handle:
            handle.write("outside")
        os.symlink(outside, os.path.join(fixture["home"], "shell_snapshots", fx.U2 + ".zsh"))
        connection = sqlite3.connect(os.path.join(fixture["home"], "state_5.sqlite"))
        connection.execute("INSERT INTO threads VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                           (fx.U3, outside, 1, 2, "cli", "openai", "/tmp", "outside", 0, 0,
                            "", "", "", "", 0, 0, None))
        connection.commit()
        connection.close()
        _, listing = fx.run_cli("list", "--source", "codex", "--codex-home", fixture["home"])
        item = [entry for entry in listing["items"] if entry["id"] == fx.U3][0]
        self.assertEqual(item["fileCount"], 0)
        _, result = self.delete([{"source": "codex", "id": fx.U3}],
                                "--codex-home", fixture["home"], "--allow-direct-for-test")
        self.assertEqual(result["items"][0]["status"], "deleted")
        self.assertTrue(os.path.exists(outside))
        code, error = fx.run_cli("inspect", "--source", "codex", "--id", "not-a-uuid",
                                 "--codex-home", fixture["home"], expect=None)
        self.assertEqual(code, 2)
        self.assertIn("UUID", error["error"])

    def test_agy_cascade_mismatch_skipped(self):
        fixture = fx.make_agy(self.tmp, "cli-root")
        fx.sqlite(os.path.join(fixture["root"], "conversations", fx.U3 + ".db"), [
            "CREATE TABLE trajectory_meta (trajectory_id TEXT, cascade_id TEXT)",
        ], [("INSERT INTO trajectory_meta VALUES (?,?)", ("x", fx.U2))])
        _, listing = fx.run_cli("list", "--source", "agy", "--agy-cli-home", fixture["root"],
                                "--agy-desktop-home", self.path("none"))
        self.assertNotIn(fx.U3, [item["id"] for item in listing["items"]])
        self.assertTrue(any("归属不匹配" in note for note in listing["notes"]))

    def test_agy_active_handle_blocks(self):
        fixture = fx.make_agy(self.tmp, "cli-root")
        database = os.path.join(fixture["root"], "conversations", fx.U1 + ".db")
        handle = os.open(database, os.O_RDONLY)
        try:
            _, result = self.delete([{"source": "agy-cli", "id": fx.U1}],
                                    "--agy-cli-home", fixture["root"], "--allow-direct-for-test")
        finally:
            os.close(handle)
        self.assertEqual(result["items"][0]["status"], "blocked")
        self.assertTrue(os.path.exists(database))

    def test_dsh_identity_swap_rejected(self):
        fixture = fx.make_dsh(self.tmp)
        roots = ("--dsh-home", fixture["dsh"], "--dsh-tui-home", fixture["tui"])
        _, detail = self.inspect("dsh", fx.U1, *roots)
        victim = self.path("victim-dir")
        os.makedirs(victim)
        session = fixture["dir"](fx.U1)
        os.rename(session, self.path("moved-session"))
        os.symlink(victim, session)
        _, result = self.delete(
            [{"source": "dsh", "id": fx.U1, "identity": fx.identity_map(detail)}], *roots)
        self.assertEqual(result["items"][0]["status"], "failed")
        self.assertIn("软链接", result["items"][0]["error"])
        self.assertTrue(os.path.isdir(victim))

    # ---------------- DSH retry consistency ----------------

    def test_dsh_children_follow_index_parent(self):
        fixture = fx.make_dsh(self.tmp)
        index = os.path.join(fixture["tui"], "session-index.json")
        with open(index, "w") as handle:
            json.dump({"version": 4, "entries": {
                fx.U1: {"derived": {"title": "one"}},
                fx.U2: {"derived": {"title": "two", "parentId": fx.U1}},
                fx.U3: {"derived": {"title": "three", "parentSessionId": fx.U1}},
            }}, handle)
        self.assertEqual(dsh_store._children(fixture["tui"], fx.U1), [fx.U2, fx.U3])
        self.assertEqual(dsh_store._children(fixture["tui"], fx.U2), [])

    def test_dsh_residual_retry_cleans_registry(self):
        fixture = fx.make_dsh(self.tmp)
        roots = ("--dsh-home", fixture["dsh"], "--dsh-tui-home", fixture["tui"])
        shutil.rmtree(fixture["dir"](fx.U1))
        _, result = self.delete([{"source": "dsh", "id": fx.U1}], *roots)
        item = result["items"][0]
        self.assertEqual(item["status"], "deleted")
        self.assertTrue(item["prunedRecords"])
        self.assertFalse(os.path.exists(os.path.join(
            fixture["dsh"], "storages", "session_projcache", "sessions", fx.U1 + ".json")))
        with open(os.path.join(fixture["dsh"], "storages", "workspace.json")) as handle:
            workspace = json.load(handle)
        self.assertNotIn(fx.U1, workspace["tables"]["workspaces"]["w1"]["sessionIds"])
        self.assertEqual(workspace["global"]["archivedSessionIds"], [])
        with open(os.path.join(fixture["tui"], "session-index.json")) as handle:
            self.assertNotIn(fx.U1, json.load(handle)["entries"])
        with open(os.path.join(fixture["tui"], "session-lists", "list.json")) as handle:
            self.assertEqual([row["id"] for row in json.load(handle)["rows"]], [fx.U2])
        with open(os.path.join(fixture["tui"], "resume.txt")) as handle:
            self.assertEqual(handle.read(), "")

    def test_dsh_residual_retry_blocked_by_writer(self):
        fixture = fx.make_dsh(self.tmp)
        roots = ("--dsh-home", fixture["dsh"], "--dsh-tui-home", fixture["tui"])
        shutil.rmtree(fixture["dir"](fx.U1))
        resume = os.path.join(fixture["tui"], "resume.txt")
        handle = os.open(resume, os.O_RDONLY)
        try:
            _, result = self.delete([{"source": "dsh", "id": fx.U1}], *roots)
        finally:
            os.close(handle)
        self.assertEqual(result["items"][0]["status"], "blocked")
        with open(resume) as stream:
            self.assertEqual(stream.read(), fx.U1)


    def test_atomic_write_invalid_component_does_not_leak_fd(self):
        root = self.path("atomic-root")
        os.makedirs(root)
        before = len(os.listdir("/dev/fd"))
        for _ in range(25):
            with self.assertRaises(common.SessionError):
                common.atomic_write_at(root, [".."], b"x")
        self.assertLessEqual(len(os.listdir("/dev/fd")), before)
        self.assertEqual(os.listdir(root), [])


    def test_atomic_write_only_cleans_its_own_temporary(self):
        root = self.path("atomic-temp")
        os.makedirs(root)
        name = "value.json"
        original = fs_safe.secrets.token_hex
        fs_safe.secrets.token_hex = lambda size: "deadbeef"
        temporary = ".ferret-tmp-%d-deadbeef-%s" % (os.getpid(), name[:32])
        victim = os.path.join(root, temporary)
        with open(victim, "w") as handle:
            handle.write("victim")
        try:
            with self.assertRaises(common.SessionError):
                common.atomic_write_at(root, [name], b"new")
        finally:
            fs_safe.secrets.token_hex = original
        with open(victim) as handle:
            self.assertEqual(handle.read(), "victim")
        self.assertFalse(os.path.exists(os.path.join(root, name)))


    def test_remove_tree_rejects_regular_file(self):
        root = self.path("tree-file")
        os.makedirs(root)
        target = os.path.join(root, "single.txt")
        with open(target, "w") as handle:
            handle.write("keep")
        with self.assertRaises(common.SessionError):
            common.remove_tree(root, ["single.txt"])
        with open(target) as handle:
            self.assertEqual(handle.read(), "keep")


    def test_remove_entry_checks_child_identity(self):
        root = self.path("child-identity")
        os.makedirs(os.path.join(root, "outer", "sub"))
        with open(os.path.join(root, "outer", "sub", "keep.txt"), "w") as handle:
            handle.write("keep")
        parent = fs_safe.open_dir(os.path.join(root, "outer"))
        try:
            with self.assertRaises(common.SessionError):
                fs_safe._remove_entry(root, parent, "sub", ["outer", "sub"], "0:0", [], [0])
        finally:
            os.close(parent)
        self.assertTrue(os.path.isfile(os.path.join(root, "outer", "sub", "keep.txt")))


if __name__ == "__main__":
    unittest.main()
