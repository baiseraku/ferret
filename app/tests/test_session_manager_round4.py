"""Round 4 regressions: DB failure, snapshot-only audit, JSONL types, progress."""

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
from session_manager import (agy_cleanup, agy_store, agy_support, codex_cleanup,
                             codex_store, common, dsh_store, fs_safe)


class SessionManagerRound4Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ferret-session-round4-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def path(self, *parts):
        return os.path.join(self.tmp, *parts)

    def delete(self, items, *roots, expect=0):
        return fx.run_cli("delete", "--items-json", json.dumps(items), *roots, expect=expect)

    def inspect(self, source, uuid, *roots, expect=0, extra=()):
        return fx.run_cli("inspect", "--source", source, "--id", uuid, *roots, *extra,
                          expect=expect)

    # ---------------- primary database failures ----------------

    def test_codex_primary_db_failure_blocks_cleanup(self):
        fixture = fx.make_codex(self.tmp)
        _, detail = self.inspect("codex", fx.U1, "--codex-home", fixture["home"])
        identity = fx.identity_map(detail)
        state = os.path.join(fixture["home"], "state_5.sqlite")
        os.rename(state, self.path("state-backup.sqlite"))
        os.symlink(self.path("missing-state.sqlite"), state)
        code, result = self.inspect("codex", fx.U1, "--codex-home", fixture["home"],
                                    expect=None,
                                    extra=("--allow-missing",
                                           "--identity-json", json.dumps(identity)))
        self.assertEqual(code, 0)
        self.assertFalse(result["canDelete"])
        self.assertIn("主库不可验证", result["blockedReason"])
        _, deleted = self.delete(
            [{"source": "codex", "id": fx.U1, "identity": identity}],
            "--codex-home", fixture["home"], "--allow-direct-for-test")
        self.assertEqual(deleted["items"][0]["status"], "failed")
        self.assertIn("主库不可验证", deleted["items"][0]["error"])
        self.assertTrue(os.path.exists(fixture["rollouts"][fx.U1]))
        connection = sqlite3.connect(os.path.join(fixture["home"], "logs_2.sqlite"))
        try:
            self.assertGreater(connection.execute(
                "SELECT COUNT(*) FROM logs WHERE thread_id=?", (fx.U1,)).fetchone()[0], 0)
        finally:
            connection.close()

    def test_codex_audit_never_opens_live_database(self):
        fixture = fx.make_codex(self.tmp)
        real = os.path.realpath(os.path.join(fixture["home"], "state_5.sqlite"))
        seen = []
        real_connect = common.sqlite3.connect

        def wrapper(path, *args, **kwargs):
            seen.append(os.path.realpath(str(path)))
            return real_connect(path, *args, **kwargs)

        with mock.patch.object(common.sqlite3, "connect", side_effect=wrapper):
            codex_cleanup.audit_records(fixture["home"], fx.U1)
        self.assertTrue(seen)
        self.assertNotIn(real, seen)
        self.assertTrue(all("ferret-session-db-" in path for path in seen))
        connection = sqlite3.connect(os.path.join(fixture["home"], "state_5.sqlite"))
        connection.execute("DELETE FROM threads WHERE id=?", (fx.U1,))
        connection.commit()
        connection.close()
        seen.clear()
        with mock.patch.object(common.sqlite3, "connect", side_effect=wrapper):
            codex_store.inspect_session(fixture["home"], fx.U1, True, {})
        self.assertTrue(seen)
        self.assertNotIn(real, seen)

    # ---------------- JSONL non-object rows ----------------

    def test_jsonl_non_object_rows_are_preserved(self):
        fixture = fx.make_codex(self.tmp)
        for name, key in (("history.jsonl", "session_id"),
                          ("session_index.jsonl", "id")):
            path = os.path.join(fixture["home"], name)
            with open(path, "a") as handle:
                handle.write("null\n123\n[]\n\"str\"\n")
        _, result = self.delete([{"source": "codex", "id": fx.U1}],
                                "--codex-home", fixture["home"], "--allow-direct-for-test")
        self.assertEqual(result["items"][0]["status"], "deleted")
        for name, key in (("history.jsonl", "session_id"),
                          ("session_index.jsonl", "id")):
            with open(os.path.join(fixture["home"], name)) as stream:
                lines = stream.read().splitlines()
            self.assertIn("null", lines)
            self.assertIn("123", lines)
            self.assertIn("[]", lines)
            self.assertNotIn(json.dumps({key: fx.U1}), lines)
            self.assertTrue(any(json.loads(line).get(key) == fx.U2
                                for line in lines if line.startswith("{")))

    def test_agy_history_non_object_rows_are_preserved(self):
        fixture = fx.make_agy(self.tmp, "agy-root")
        history = os.path.join(fixture["root"], "history.jsonl")
        with open(history, "a") as handle:
            handle.write("null\n123\n[]\n\"str\"\n")
        _, result = self.delete([{"source": "agy-cli", "id": fx.U1}],
                                "--agy-cli-home", fixture["root"], "--allow-direct-for-test",
                                "--include-artifacts", "true")
        self.assertEqual(result["items"][0]["status"], "deleted")
        with open(history) as stream:
            lines = stream.read().splitlines()
        self.assertIn("null", lines)
        self.assertIn("123", lines)
        self.assertFalse(any(line.startswith("{") and "conversationId" in line
                             and fx.U1 in line for line in lines))

    # ---------------- DSH metadata and progress ----------------

    def test_dsh_meta_handles_non_object_list_rows(self):
        fixture = fx.make_dsh(self.tmp)
        index = os.path.join(fixture["tui"], "session-index.json")
        with open(index, "w") as handle:
            json.dump({"entries": {fx.U1: {"derived": {}}}}, handle)
        projcache = os.path.join(fixture["dsh"], "storages", "session_projcache",
                                 "sessions", fx.U1 + ".json")
        with open(projcache, "w") as handle:
            json.dump({"record": {"rows": {}, "identity": {}}}, handle)
        lists = os.path.join(fixture["tui"], "session-lists", "list.json")
        with open(lists, "w") as handle:
            json.dump({"version": 1,
                       "source": json.dumps(["session-persistence-jsonl",
                                             fixture["root"], "zstd"]),
                       "rows": [None, 1, "str", {"id": fx.U1, "title": "fallback"}]}, handle)
        meta = dsh_store._meta(fixture["dsh"], fixture["tui"], fx.U1)
        self.assertEqual(meta["title"], "fallback")

    def test_remove_tree_session_error_keeps_progress(self):
        root = self.path("tree-progress")
        outer = os.path.join(root, "outer")
        victim = os.path.join(root, "victim")
        os.makedirs(os.path.join(outer, "zdir"))
        os.makedirs(victim)
        with open(os.path.join(outer, "a.bin"), "w") as handle:
            handle.write("12345")
        os.symlink(victim, os.path.join(outer, "zdir", "link"))
        with self.assertRaises(fs_safe.PartialTreeError) as caught:
            fs_safe.remove_tree(root, ["outer"])
        self.assertTrue(any(path.endswith("a.bin") for path in caught.exception.removed))
        self.assertEqual(caught.exception.freed, 5)
        self.assertTrue(os.path.isdir(victim))
        self.assertTrue(os.path.isdir(os.path.join(outer, "zdir")))

    def test_dsh_delete_keeps_progress_on_session_error(self):
        fixture = fx.make_dsh(self.tmp)
        victim = self.path("victim-dir")
        os.makedirs(victim)
        target = fixture["dir"](fx.U1)
        with open(os.path.join(target, "aaa.bin"), "w") as handle:
            handle.write("12345")
        os.makedirs(os.path.join(target, "zzz"))
        os.symlink(victim, os.path.join(target, "zzz", "link"))
        result = dsh_store.delete_session(fixture["dsh"], fixture["tui"], fx.U1)
        self.assertEqual(result["status"], "partial")
        self.assertTrue(any(path.endswith("aaa.bin") for path in result["removedPaths"]))
        self.assertGreaterEqual(result["freedBytes"], 5)
        self.assertTrue(os.path.isdir(target))

    # ---------------- identity changes ----------------

    def test_inspect_reports_identity_changes(self):
        fixture = fx.make_codex(self.tmp)
        _, detail = self.inspect("codex", fx.U1, "--codex-home", fixture["home"])
        identity = fx.identity_map(detail)
        rollout = fixture["rollouts"][fx.U1]
        os.rename(rollout, self.path("old-rollout"))
        with open(rollout, "w") as handle:
            handle.write("{}\n")
        _, result = self.inspect("codex", fx.U1, "--codex-home", fixture["home"],
                                 extra=("--allow-missing",
                                        "--identity-json", json.dumps(identity)))
        self.assertIn(rollout, result["identityChanges"])
        agy = fx.make_agy(self.tmp, "agy-root")
        _, detail = self.inspect("agy-cli", fx.U1, "--agy-cli-home", agy["root"])
        identity = fx.identity_map(detail)
        annotation = os.path.join(agy["root"], "annotations", fx.U1 + ".pbtxt")
        os.rename(annotation, self.path("old-annotation"))
        with open(annotation, "w") as handle:
            handle.write("new inode")
        _, result = self.inspect("agy-cli", fx.U1, "--agy-cli-home", agy["root"],
                                 extra=("--allow-missing",
                                        "--identity-json", json.dumps(identity)))
        self.assertIn(annotation, result["identityChanges"])

    def test_dsh_residual_projcache_identity_and_swap_check(self):
        fixture = fx.make_dsh(self.tmp)
        _, initial = self.inspect("dsh", fx.U1, "--dsh-home", fixture["dsh"],
                                  "--dsh-tui-home", fixture["tui"])
        old_identity = fx.identity_map(initial)
        projcache = os.path.join(fixture["dsh"], "storages", "session_projcache",
                                 "sessions", fx.U1 + ".json")
        self.assertIn(projcache, old_identity)
        shutil.rmtree(fixture["dir"](fx.U1))
        os.rename(projcache, self.path("old-projcache.json"))
        with open(projcache, "w", encoding="utf-8") as handle:
            handle.write('{"record":{"rows":{"title":{"val":"swapped"}}}}\n')
        _, preview = self.inspect(
            "dsh", fx.U1, "--dsh-home", fixture["dsh"], "--dsh-tui-home", fixture["tui"],
            extra=("--allow-missing", "--identity-json", json.dumps(old_identity)))
        self.assertIn(projcache, preview["identityChanges"])
        new_identity = fx.identity_map(preview)
        self.assertIn(projcache, new_identity)
        self.assertNotEqual(new_identity[projcache], old_identity[projcache])
        self.assertGreater(preview["totalBytes"], 0)
        _, stale = self.delete(
            [{"source": "dsh", "id": fx.U1, "identity": old_identity}],
            "--dsh-home", fixture["dsh"], "--dsh-tui-home", fixture["tui"])
        self.assertEqual(stale["items"][0]["status"], "failed")
        self.assertTrue(os.path.isfile(projcache))
        _, confirmed = self.delete(
            [{"source": "dsh", "id": fx.U1, "identity": new_identity}],
            "--dsh-home", fixture["dsh"], "--dsh-tui-home", fixture["tui"])
        self.assertEqual(confirmed["items"][0]["status"], "deleted")
        self.assertFalse(os.path.lexists(projcache))

    def test_held_empty_shared_dbs_do_not_report_false_partial(self):
        codex = fx.make_codex(self.tmp)
        _, detail = self.inspect("codex", fx.U1, "--codex-home", codex["home"])
        res = codex_store.delete_session(codex["home"], fx.U1, fx.identity_map(detail), True)
        self.assertEqual(res["status"], "deleted")
        busy = {"processes": [{"pid": 99999, "command": "codex", "path": "x"}], "error": None}
        pruned, residuals = [], []
        with mock.patch.object(common, "open_holders", return_value=busy):
            codex_cleanup.cleanup_records(codex["home"], fx.U1, pruned, residuals)
        self.assertEqual(residuals, [])

        agy = fx.make_agy(self.tmp, "agy-empty-held")
        _, adetail = self.inspect("agy-cli", fx.U1, "--agy-cli-home", agy["root"])
        ares = agy_store.delete_session(agy["root"], fx.U1, fx.identity_map(adetail), True, True)
        self.assertEqual(ares["status"], "deleted")
        apruned, aresiduals = [], []
        with mock.patch.object(common, "open_holders", return_value=busy):
            agy_support.prune_summaries(agy["root"], fx.U1, apruned, aresiduals)
            agy_cleanup.cleanup_history(agy["root"], fx.U1, apruned, aresiduals)
        self.assertEqual(aresiduals, [])


if __name__ == "__main__":
    unittest.main()
