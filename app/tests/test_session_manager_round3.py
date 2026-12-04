"""Round 3 regressions: residual inspect, native scope, partial deletes, errors."""

import errno
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import session_fixtures as fx

sys.path.insert(0, os.path.join(fx.PROJECT, "scripts"))
from session_manager import (agy_store, agy_support, codex_cleanup, codex_store,
                             common, dsh_store, fs_safe)


class SessionManagerRound3Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ferret-session-round3-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def path(self, *parts):
        return os.path.join(self.tmp, *parts)

    def delete(self, items, *roots, expect=0):
        return fx.run_cli("delete", "--items-json", json.dumps(items), *roots, expect=expect)

    def inspect(self, source, uuid, *roots, expect=0, extra=()):
        return fx.run_cli("inspect", "--source", source, "--id", uuid, *roots, *extra,
                          expect=expect)

    # ---------------- residual inspect ----------------

    def test_inspect_allow_missing_codex_residual(self):
        fixture = fx.make_codex(self.tmp)
        self.delete([{"source": "codex", "id": fx.U1}],
                    "--codex-home", fixture["home"], "--allow-direct-for-test")
        fx.sqlite(os.path.join(fixture["home"], "state_5.sqlite"), rows=[
            ("INSERT INTO thread_read_receipts VALUES (?)", (fx.U1,))])
        code, result = self.inspect("codex", fx.U1, "--codex-home", fixture["home"],
                                    expect=None, extra=("--allow-missing",))
        self.assertEqual(code, 0)
        self.assertEqual(result["item"]["kind"], "residual")
        self.assertTrue(result["canDelete"])
        self.assertTrue(result["records"])
        code, _ = self.inspect("codex", fx.U1, "--codex-home", fixture["home"], expect=None)
        self.assertEqual(code, 2)

    def test_codex_rollout_reused_from_identity(self):
        fixture = fx.make_codex(self.tmp)
        _, detail = self.inspect("codex", fx.U1, "--codex-home", fixture["home"])
        identity = fx.identity_map(detail)
        connection = sqlite3.connect(os.path.join(fixture["home"], "state_5.sqlite"))
        connection.execute("DELETE FROM threads WHERE id=?", (fx.U1,))
        connection.commit()
        connection.close()
        code, result = self.inspect("codex", fx.U1, "--codex-home", fixture["home"],
                                    expect=None,
                                    extra=("--allow-missing",
                                           "--identity-json", json.dumps(identity)))
        self.assertEqual(code, 0)
        self.assertIn(fixture["rollouts"][fx.U1],
                      [entry["path"] for entry in result["files"]])
        _, deleted = self.delete(
            [{"source": "codex", "id": fx.U1, "identity": identity}],
            "--codex-home", fixture["home"], "--allow-direct-for-test")
        self.assertEqual(deleted["items"][0]["status"], "deleted")
        self.assertFalse(os.path.exists(fixture["rollouts"][fx.U1]))

    def test_inspect_allow_missing_dsh_and_agy(self):
        dsh = fx.make_dsh(self.tmp)
        shutil.rmtree(dsh["dir"](fx.U1))
        code, result = self.inspect("dsh", fx.U1, "--dsh-home", dsh["dsh"],
                                    "--dsh-tui-home", dsh["tui"], expect=None,
                                    extra=("--allow-missing",))
        self.assertEqual(code, 0)
        self.assertEqual(result["item"]["kind"], "residual")
        self.assertTrue(result["records"])
        agy = fx.make_agy(self.tmp, "agy-root")
        self.delete([{"source": "agy-cli", "id": fx.U1}],
                    "--agy-cli-home", agy["root"], "--allow-direct-for-test",
                    "--include-artifacts", "true")
        with open(os.path.join(agy["root"], "annotations", fx.U1 + ".pbtxt"), "w") as handle:
            handle.write("again")
        with open(os.path.join(agy["root"], "history.jsonl"), "a") as handle:
            handle.write(json.dumps({"conversationId": fx.U1}) + "\n")
        fx.sqlite(agy["summaries"], rows=[
            ("INSERT INTO conversation_summaries VALUES (?,?,?,?,?,?)",
             (fx.U1, "again", "", "[]", "", ""))])
        code, result = self.inspect("agy-cli", fx.U1, "--agy-cli-home", agy["root"],
                                    expect=None, extra=("--allow-missing",))
        self.assertEqual(code, 0)
        self.assertEqual(result["item"]["kind"], "residual")
        self.assertIn(os.path.join(agy["root"], "annotations", fx.U1 + ".pbtxt"),
                      [entry["path"] for entry in result["files"]])

    # ---------------- Codex JSONL audit ----------------

    def test_codex_audit_skips_missing_columns(self):
        fixture = fx.make_codex(self.tmp)
        connection = sqlite3.connect(os.path.join(fixture["home"], "state_5.sqlite"))
        connection.execute("DROP TABLE thread_spawn_edges")
        connection.execute("CREATE TABLE thread_spawn_edges (parent_thread_id TEXT)")
        connection.commit()
        connection.close()
        _, result = self.delete([{"source": "codex", "id": fx.U1}],
                                "--codex-home", fixture["home"], "--allow-direct-for-test")
        self.assertEqual(result["items"][0]["status"], "deleted")

    def test_codex_failed_transaction_does_not_report_pruned(self):
        fixture = fx.make_codex(self.tmp)
        path = os.path.join(fixture["home"], "state_5.sqlite")
        real = sqlite3.connect(path)

        class FailingCommit:
            def execute(self, *args, **kwargs):
                return real.execute(*args, **kwargs)

            def __enter__(self):
                real.__enter__()
                return self

            def __exit__(self, *exc):
                real.rollback()
                raise sqlite3.OperationalError("commit failed")

            def close(self):
                real.close()

        with mock.patch.object(codex_cleanup.sqlite3, "connect",
                               return_value=FailingCommit()):
            pruned, residuals = codex_cleanup.prune_database(fixture["home"], path, fx.U1)
        self.assertEqual(pruned, [])
        self.assertTrue(residuals)
        connection = sqlite3.connect(path)
        try:
            self.assertEqual(connection.execute(
                "SELECT COUNT(*) FROM thread_read_receipts WHERE thread_id=?",
                (fx.U1,)).fetchone()[0], 1)
        finally:
            connection.close()

    def test_codex_jsonl_symlink_returns_partial(self):
        fixture = fx.make_codex(self.tmp)
        outside = self.path("outside-history")
        with open(outside, "w") as handle:
            handle.write("outside")
        history = os.path.join(fixture["home"], "history.jsonl")
        os.unlink(history)
        os.symlink(outside, history)
        _, result = self.delete([{"source": "codex", "id": fx.U1}],
                                "--codex-home", fixture["home"], "--allow-direct-for-test")
        item = result["items"][0]
        self.assertEqual(item["status"], "partial")
        self.assertTrue(any("JSONL" in residual["reason"] or "软链接" in residual["reason"]
                            for residual in item["residuals"]))
        with open(outside) as handle:
            self.assertEqual(handle.read(), "outside")

    def test_agy_missing_conversations_dir_is_unverifiable(self):
        fixture = fx.make_agy(self.tmp, "agy-root")
        shutil.rmtree(os.path.join(fixture["root"], "conversations"))
        _, result = self.delete([{"source": "agy-cli", "id": fx.U1}],
                                "--agy-cli-home", fixture["root"], "--allow-direct-for-test",
                                "--include-artifacts", "true")
        self.assertEqual(result["items"][0]["status"], "failed")
        self.assertIn("无法安全验证", result["items"][0]["error"])
        self.assertTrue(os.path.isdir(os.path.join(fixture["root"], "brain", fx.U1)))

    # ---------------- AGY continuation and native scope ----------------

    def test_agy_keeps_brain_and_cleans_non_artifacts(self):
        fixture = fx.make_agy(self.tmp, "agy-root")
        os.unlink(os.path.join(fixture["root"], "conversations", fx.U1 + ".db"))
        with open(os.path.join(fixture["root"], "history.jsonl"), "a") as handle:
            handle.write(json.dumps({"conversationId": fx.U1}) + "\n")
        _, result = self.delete([{"source": "agy-cli", "id": fx.U1}],
                                "--agy-cli-home", fixture["root"], "--allow-direct-for-test",
                                "--include-artifacts", "false")
        self.assertEqual(result["items"][0]["status"], "deleted")
        self.assertTrue(os.path.isdir(os.path.join(fixture["root"], "brain", fx.U1)))
        with open(os.path.join(fixture["root"], "history.jsonl")) as handle:
            self.assertNotIn(fx.U1, [json.loads(line).get("conversationId") for line in handle])
        connection = sqlite3.connect(fixture["summaries"])
        try:
            self.assertEqual(connection.execute(
                "SELECT COUNT(*) FROM conversation_summaries WHERE conversation_id=?",
                (fx.U1,)).fetchone()[0], 0)
        finally:
            connection.close()

    def test_agy_precompact_and_annotation_writers_block(self):
        fixture = fx.make_agy(self.tmp, "agy-root")
        precompact = os.path.join(fixture["root"], "conversations_precompact", fx.U1 + ".db")
        handle = os.open(precompact, os.O_RDONLY)
        try:
            _, result = self.delete([{"source": "agy-cli", "id": fx.U1}],
                                    "--agy-cli-home", fixture["root"],
                                    "--allow-direct-for-test", "--include-artifacts", "true")
        finally:
            os.close(handle)
        self.assertEqual(result["items"][0]["status"], "blocked")
        annotation = os.path.join(fixture["root"], "annotations", fx.U1 + ".pbtxt")
        handle = os.open(annotation, os.O_RDONLY)
        try:
            _, result = self.delete([{"source": "agy-cli", "id": fx.U1}],
                                    "--agy-cli-home", fixture["root"],
                                    "--allow-direct-for-test", "--include-artifacts", "true")
        finally:
            os.close(handle)
        self.assertEqual(result["items"][0]["status"], "blocked")

    def test_agy_expected_native_scope_mismatch_blocks(self):
        fixture = fx.make_agy(self.tmp, "agy-root")
        with mock.patch.object(agy_store, "is_default_root", return_value=True), \
                mock.patch.object(agy_store.common, "find_binary", return_value="/bin/true"), \
                mock.patch.object(agy_store, "_probe", return_value={
                    "available": True, "ok": True, "matched": [fx.U2]}):
            result = agy_store.delete_session(
                fixture["root"], fx.U1, include_artifacts=True,
                expected_native_matched=[fx.U1])
        self.assertEqual(result["status"], "blocked")
        self.assertIn("范围", result["error"])
        self.assertTrue(agy_store._scope_changed([fx.U1], [fx.U2]))
        self.assertFalse(agy_store._scope_changed([fx.U1], [fx.U1]))

    # ---------------- DSH unverifiable paths and partial progress ----------------

    def test_dsh_symlink_resume_and_list_return_partial(self):
        fixture = fx.make_dsh(self.tmp)
        roots = ("--dsh-home", fixture["dsh"], "--dsh-tui-home", fixture["tui"])
        resume = os.path.join(fixture["tui"], "resume.txt")
        os.unlink(resume)
        os.symlink(self.path("missing-resume"), resume)
        broken = os.path.join(fixture["tui"], "session-lists", "broken.json")
        os.symlink(self.path("missing-list.json"), broken)
        _, result = self.delete([{"source": "dsh", "id": fx.U1}], *roots)
        item = result["items"][0]
        self.assertEqual(item["status"], "partial")
        self.assertTrue(any(resume in residual["path"] for residual in item["residuals"]))
        self.assertTrue(any(broken in residual["path"] for residual in item["residuals"]))
        self.assertTrue(os.path.islink(resume))

    def test_dsh_non_object_rows_and_partial_tree(self):
        fixture = fx.make_dsh(self.tmp)
        lists = os.path.join(fixture["tui"], "session-lists", "list.json")
        with open(lists, "w") as handle:
            json.dump({"version": 1, "rows": [1, "x", {"id": fx.U2}]}, handle)
        self.assertEqual(dsh_store._children(fixture["tui"], fx.U1), [])
        target = fixture["dir"](fx.U1)
        with open(os.path.join(target, "aaa.bin"), "w") as handle:
            handle.write("12345")
        real_unlink = os.unlink
        calls = {"n": 0}

        def failing(path, *args, **kwargs):
            calls["n"] += 1
            if calls["n"] == 2:
                raise OSError(errno.EIO, "injected")
            return real_unlink(path, *args, **kwargs)

        with mock.patch.object(fs_safe.os, "unlink", side_effect=failing):
            result = dsh_store.delete_session(fixture["dsh"], fixture["tui"], fx.U1)
        self.assertEqual(result["status"], "partial")
        self.assertTrue(any(path.endswith("aaa.bin") for path in result["removedPaths"]))
        self.assertGreaterEqual(result["freedBytes"], 5)
        self.assertTrue(os.path.isdir(target))

    # ---------------- SQLite failure isolation ----------------

    def test_sqlite_connect_failure_is_recorded(self):
        fixture = fx.make_codex(self.tmp)
        path = os.path.join(fixture["home"], "state_5.sqlite")
        with mock.patch.object(codex_cleanup.sqlite3, "connect",
                               side_effect=sqlite3.OperationalError("boom")):
            pruned, residuals = codex_cleanup.prune_database(fixture["home"], path, fx.U1)
        self.assertEqual(pruned, [])
        self.assertTrue(residuals)
        agy = fx.make_agy(self.tmp, "agy-root")
        with mock.patch.object(agy_support.sqlite3, "connect",
                               side_effect=sqlite3.OperationalError("boom")):
            pruned, residuals = [], []
            agy_support.prune_summaries(agy["root"], fx.U1, pruned, residuals)
        self.assertEqual(pruned, [])
        self.assertTrue(residuals)

    def test_corrupt_shared_db_does_not_abort_batch(self):
        fixture = fx.make_codex(self.tmp)
        with open(os.path.join(fixture["home"], "logs_2.sqlite"), "wb") as handle:
            handle.write(b"not a database")
        dsh = fx.make_dsh(self.tmp)
        _, result = self.delete(
            [{"source": "codex", "id": fx.U1}, {"source": "dsh", "id": fx.U2}],
            "--codex-home", fixture["home"], "--dsh-home", dsh["dsh"],
            "--dsh-tui-home", dsh["tui"], "--allow-direct-for-test")
        statuses = {item["id"]: item["status"] for item in result["items"]}
        self.assertEqual(statuses, {fx.U1: "partial", fx.U2: "deleted"})
        self.assertEqual(result["summary"]["total"], 2)

    # ---------------- default-root guard without a body ----------------

    def test_default_root_guard_without_body(self):
        fixture = fx.make_codex(self.tmp)
        connection = sqlite3.connect(os.path.join(fixture["home"], "state_5.sqlite"))
        connection.execute("DELETE FROM threads WHERE id=?", (fx.U1,))
        connection.commit()
        connection.close()
        with mock.patch.object(codex_store, "default_root", return_value=fixture["home"]):
            with self.assertRaises(common.SessionError):
                codex_store.delete_session(fixture["home"], fx.U1,
                                           allow_direct_for_test=True)
        agy = fx.make_agy(self.tmp, "agy-root")
        os.unlink(os.path.join(agy["root"], "conversations", fx.U1 + ".db"))
        with mock.patch.object(agy_store, "is_default_root", return_value=True):
            with self.assertRaises(common.SessionError):
                agy_store.delete_session(agy["root"], fx.U1, allow_direct_for_test=True)


if __name__ == "__main__":
    unittest.main()
