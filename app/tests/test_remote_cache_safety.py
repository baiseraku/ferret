"""Regression tests for cache path safety, corruption and write races."""

import json
import os
import stat
from unittest.mock import patch

from test_remote_mcp import REPO, MirrorFixture
from remote_mcp import cache_ops, cache_store, mirror_fs, remote_helper, remote_ops, server


class CacheCommitSafetyTests(MirrorFixture):
    def test_dirfd_commit_rejects_symlinked_parent_and_leaf(self):
        workspace = self.create()
        victim = self.state / "victim"
        victim.mkdir()
        (workspace.cache_dir / "link").symlink_to(victim, target_is_directory=True)
        with self.assertRaises(ValueError):
            with mirror_fs.staged_file(workspace.mirror_dir, b"evil") as staged:
                cache_store.commit_cached_file(workspace.mirror_dir, "link/escape.txt", staged)
        self.assertEqual(list(victim.iterdir()), [])

        (workspace.cache_dir / "leaf").symlink_to(victim / "outside.txt")
        with self.assertRaises(ValueError):
            with mirror_fs.staged_file(workspace.mirror_dir, b"evil") as staged:
                cache_store.commit_cached_file(workspace.mirror_dir, "leaf", staged)
        self.assertEqual(list(victim.iterdir()), [])

        for bad in ("../escape.txt", "/tmp/escape.txt", ""):
            with self.subTest(path=bad), self.assertRaises(ValueError):
                with mirror_fs.staged_file(workspace.mirror_dir, b"evil") as staged:
                    cache_store.commit_cached_file(workspace.mirror_dir, bad, staged)

        real = workspace.cache_dir.with_name("cache-real")
        workspace.cache_dir.rename(real)
        workspace.cache_dir.symlink_to(real, target_is_directory=True)
        with self.assertRaises(ValueError):
            with mirror_fs.staged_file(workspace.mirror_dir, b"evil") as staged:
                cache_store.commit_cached_file(workspace.mirror_dir, "file.txt", staged)
        self.assertFalse((real / "file.txt").exists())

    def test_commit_replaces_regular_file_in_new_directories(self):
        workspace = self.create()
        with mirror_fs.staged_file(workspace.mirror_dir, b"first") as staged:
            cache_store.commit_cached_file(workspace.mirror_dir, "nested/a.txt", staged)
        with mirror_fs.staged_file(workspace.mirror_dir, b"second") as staged:
            cache_store.commit_cached_file(workspace.mirror_dir, "nested/a.txt", staged)
        self.assertEqual((workspace.cache_dir / "nested/a.txt").read_bytes(), b"second")


class CacheIndexCorruptionTests(MirrorFixture):
    def write_index(self, workspace, payload):
        path = workspace.mirror_dir / ".ferret" / "cache-index.json"
        path.write_text(json.dumps(payload))

    def test_invalid_entries_raise_value_error_not_key_error(self):
        workspace = self.create()
        control = workspace.mirror_dir / ".ferret"
        for payload in ({"file.txt": {}}, {"file.txt": {"size": "3", "mtime": 1.0}},
                        {"file.txt": {"size": 3, "mtime": True}}, []):
            with self.subTest(payload=payload):
                self.write_index(workspace, payload)
                with self.assertRaises(ValueError):
                    cache_ops._index(control)

    def test_corrupt_index_never_fails_remote_write_or_edit(self):
        (self.remote / "broken.txt").write_text("old\n")
        workspace = self.create()
        self.write_index(workspace, {"broken.txt": {}})
        written = remote_ops.remote_write(workspace, "broken.txt", "new\n")
        self.assertEqual(written["size"], len("new\n"))
        self.assertNotIn("localPath", written)
        self.assertNotIn("cacheConsistent", written)
        self.assertEqual((self.remote / "broken.txt").read_text(), "new\n")

        edited = remote_ops.remote_edit(workspace, "broken.txt", "new", "newer")
        self.assertEqual(edited["replacements"], 1)
        self.assertNotIn("localPath", edited)
        self.assertEqual((self.remote / "broken.txt").read_text(), "newer\n")
        self.assertFalse((workspace.cache_dir / "broken.txt").exists())

    def test_malformed_sha256_is_rejected_and_isolated(self):
        workspace = self.create()
        control = workspace.mirror_dir / ".ferret"
        self.assertFalse(cache_store.valid_entry({"size": 4, "mtime": 1.0, "sha256": "bad"}))
        self.assertTrue(cache_store.valid_entry({"size": 4, "mtime": 1.0}))
        self.assertTrue(cache_store.valid_entry({"size": 4, "mtime": 1.0, "sha256": "0" * 64}))
        self.write_index(workspace, {"file.txt": {"size": 4, "mtime": 1.0, "sha256": "bad"}})
        with self.assertRaises(ValueError):
            cache_ops._index(control)

        (self.remote / "file.txt").write_text("old\n")
        written = remote_ops.remote_write(workspace, "file.txt", "new\n")
        self.assertEqual(written["size"], len("new\n"))
        self.assertNotIn("localPath", written)
        self.assertFalse((workspace.cache_dir / "file.txt").exists())

        edited = remote_ops.remote_edit(workspace, "file.txt", "new", "newer")
        self.assertEqual(edited["replacements"], 1)
        self.assertNotIn("localPath", edited)
        self.assertEqual((self.remote / "file.txt").read_text(), "newer\n")
        self.assertFalse((workspace.cache_dir / "file.txt").exists())

    def test_non_regular_and_oversized_index_are_rejected(self):
        workspace = self.create()
        control = workspace.mirror_dir / ".ferret"
        index_path = control / "cache-index.json"
        index_path.unlink()
        index_path.mkdir()
        with self.assertRaises(ValueError):
            cache_ops._index(control)
        index_path.rmdir()

        index_path.write_bytes(b"[" * (cache_ops.MAX_INDEX_BYTES + 1))
        with self.assertRaises(ValueError):
            cache_ops._index(control)

        target = control / "real-index.json"
        target.write_text("{}")
        index_path.unlink()
        index_path.symlink_to(target)
        with self.assertRaises(ValueError):
            cache_ops._index(control)

    def test_deeply_nested_index_is_a_clean_value_error(self):
        workspace = self.create()
        control = workspace.mirror_dir / ".ferret"
        (control / "cache-index.json").write_text("[" * 10000 + "]" * 10000)
        with self.assertRaises(ValueError):
            cache_ops._index(control)
        result = server.tool_result({"name": "remote_cache_pull", "arguments": {
            "workspace": str(workspace.mirror_dir), "paths": ["file.txt"]}})
        self.assertTrue(result["isError"])
        self.assertIn("Invalid cache index", result["content"][0]["text"])


class FullAccessSymlinkTests(MirrorFixture):
    def test_symlink_outside_workspace_writes_but_never_caches(self):
        remote_root = self.state / "full" / "repo"
        remote_root.mkdir(parents=True)
        outside = self.state / "outside"
        outside.mkdir()
        (remote_root / "escape").symlink_to(outside, target_is_directory=True)
        (remote_root / "file-link").symlink_to(outside / "target.txt")
        workspace = self.create(remote=remote_root, sandbox="full-access")

        written = remote_ops.remote_write(workspace, "escape/new.txt", "one\n")
        self.assertEqual((outside / "new.txt").read_text(), "one\n")
        self.assertNotIn("localPath", written)
        self.assertNotIn("resolvedInsideWorkspace", written)
        self.assertNotIn("cacheConsistent", written)
        self.assertFalse((workspace.cache_dir / "escape" / "new.txt").exists())

        (outside / "target.txt").write_text("old\n")
        edited = remote_ops.remote_edit(workspace, "file-link", "old", "new")
        self.assertEqual((outside / "target.txt").read_text(), "new\n")
        self.assertNotIn("localPath", edited)
        self.assertFalse((workspace.cache_dir / "file-link").exists())

        inside = remote_ops.remote_write(workspace, "inside.txt", "ok\n")
        self.assertEqual(inside["localPath"], str(workspace.cache_dir / "inside.txt"))


class ConcurrentWriteTests(MirrorFixture):
    def test_size_mismatch_skips_auto_cache(self):
        workspace = self.create()
        original = remote_ops._request

        def drifted(host, program, action, arguments, **kwargs):
            result = original(host, program, action, arguments, **kwargs)
            if isinstance(result, dict) and "cacheConsistent" in result:
                result = {**result, "size": result["size"] + 1}
            return result

        with patch.object(remote_ops, "_request", side_effect=drifted):
            written = remote_ops.remote_write(workspace, "race.md", "data\n")
        self.assertEqual((self.remote / "race.md").read_text(), "data\n")
        self.assertEqual(written["size"], len("data\n") + 1)
        self.assertNotIn("localPath", written)
        self.assertFalse((workspace.cache_dir / "race.md").exists())

    def test_inconsistent_replace_skips_auto_cache(self):
        workspace = self.create()
        original = remote_ops._request

        def inconsistent(host, program, action, arguments, **kwargs):
            result = original(host, program, action, arguments, **kwargs)
            if isinstance(result, dict) and "cacheConsistent" in result:
                result = {**result, "cacheConsistent": False}
            return result

        with patch.object(remote_ops, "_request", side_effect=inconsistent):
            written = remote_ops.remote_write(workspace, "race2.md", "data\n")
        self.assertEqual((self.remote / "race2.md").read_text(), "data\n")
        self.assertNotIn("localPath", written)
        self.assertNotIn("cacheConsistent", written)
        self.assertFalse((workspace.cache_dir / "race2.md").exists())

    def test_helper_reports_mismatch_after_concurrent_replace(self):
        target = self.state / "atomic.txt"
        target.write_text("old")
        real_replace = os.replace

        def racing(src, dst, **kwargs):
            real_replace(src, dst, **kwargs)
            now = os.stat(dst).st_mtime_ns + 1_000_000
            os.utime(dst, ns=(now, now))

        with patch.object(remote_helper.os, "replace", side_effect=racing):
            info = remote_helper.atomic_write(target, b"data", workspace_root=self.state)
        self.assertFalse(info["cacheConsistent"])
        self.assertTrue(info["resolvedInsideWorkspace"])
        self.assertEqual(target.read_bytes(), b"data")

        inside = self.state / "inside"
        inside.mkdir()
        elsewhere = self.state / "elsewhere"
        elsewhere.mkdir()
        info = remote_helper.atomic_write(elsewhere / "x.txt", b"x", workspace_root=inside)
        self.assertTrue(info["cacheConsistent"])
        self.assertFalse(info["resolvedInsideWorkspace"])


class ContentHashBaselineTests(MirrorFixture):
    def edit_same_fingerprint(self, path, data):
        info = path.stat()
        path.write_bytes(data)
        os.utime(path, ns=(info.st_mtime_ns, info.st_mtime_ns))

    def index(self, workspace):
        return json.loads((workspace.mirror_dir / ".ferret" / "cache-index.json").read_text())

    def test_same_size_mtime_local_edit_blocks_auto_mirror(self):
        workspace = self.create()
        first = remote_ops.remote_write(workspace, "same.txt", "aaaa")
        local = workspace.cache_dir / "same.txt"
        self.assertEqual(first["localPath"], str(local))
        self.assertIsNotNone(cache_store.valid_sha256(self.index(workspace)["same.txt"]))
        self.edit_same_fingerprint(local, b"bbbb")

        edited = remote_ops.remote_write(workspace, "same.txt", "zzzz")
        self.assertNotIn("localPath", edited)
        self.assertEqual(local.read_bytes(), b"bbbb")
        self.assertEqual((self.remote / "same.txt").read_text(), "zzzz")

    def test_same_size_mtime_local_edit_conflicts_on_pull(self):
        (self.remote / "pull.txt").write_text("aaaa")
        workspace = self.create()
        cache_ops.cache_pull(workspace, ["pull.txt"])
        local = workspace.cache_dir / "pull.txt"
        self.edit_same_fingerprint(local, b"bbbb")

        result = cache_ops.cache_pull(workspace, ["pull.txt"])
        self.assertEqual(result["conflicts"], [{"path": "pull.txt", "reason": "local-changed"}])
        self.assertEqual(result["localPaths"], {})
        self.assertEqual(local.read_bytes(), b"bbbb")

        forced = cache_ops.cache_pull(workspace, ["pull.txt"], force=True)
        self.assertEqual(forced["pulled"], ["pull.txt"])
        self.assertEqual(local.read_bytes(), b"aaaa")

    def test_same_size_mtime_local_edit_and_remote_change_conflicts_on_pull(self):
        (self.remote / "both.txt").write_text("aaaa")
        workspace = self.create()
        cache_ops.cache_pull(workspace, ["both.txt"])
        local = workspace.cache_dir / "both.txt"
        self.edit_same_fingerprint(local, b"bbbb")
        before = (self.remote / "both.txt").stat()
        (self.remote / "both.txt").write_text("zzzz")
        shifted = before.st_mtime_ns + 1_000_000_000
        os.utime(self.remote / "both.txt", ns=(shifted, shifted))

        result = cache_ops.cache_pull(workspace, ["both.txt"])
        self.assertEqual(result["conflicts"], [{"path": "both.txt", "reason": "both-changed"}])
        self.assertEqual(result["localPaths"], {})
        self.assertEqual(local.read_bytes(), b"bbbb")
        self.assertEqual((self.remote / "both.txt").read_text(), "zzzz")

    def test_same_size_mtime_local_edit_pushes(self):
        workspace = self.create()
        remote_ops.remote_write(workspace, "push.txt", "aaaa")
        local = workspace.cache_dir / "push.txt"
        self.edit_same_fingerprint(local, b"bbbb")

        result = cache_ops.cache_push(workspace, ["push.txt"])
        self.assertEqual(result["pushed"], ["push.txt"])
        self.assertEqual(result["conflicts"], [])
        self.assertEqual((self.remote / "push.txt").read_text(), "bbbb")
        self.assertEqual(local.read_bytes(), b"bbbb")

    def test_inconsistent_push_skips_cache_and_baseline(self):
        workspace = self.create()
        remote_ops.remote_write(workspace, "racy.txt", "aaaa")
        local = workspace.cache_dir / "racy.txt"
        self.edit_same_fingerprint(local, b"bbbb")
        before = local.stat()
        index_path = workspace.mirror_dir / ".ferret" / "cache-index.json"
        baseline = json.loads(index_path.read_text())
        push = remote_ops.push_blob

        def inconsistent(*args, **kwargs):
            return {**push(*args, **kwargs), "cacheConsistent": False}

        with patch.object(remote_ops, "push_blob", side_effect=inconsistent):
            result = cache_ops.cache_push(workspace, ["racy.txt"])
        self.assertEqual(result["pushed"], ["racy.txt"])
        self.assertEqual(result["conflicts"], [{"path": "racy.txt", "reason": "remote-changed"}])
        self.assertEqual((self.remote / "racy.txt").read_text(), "bbbb")
        self.assertEqual(local.read_bytes(), b"bbbb")
        self.assertEqual(local.stat().st_mtime_ns, before.st_mtime_ns)
        self.assertEqual(json.loads(index_path.read_text()), baseline)

    def test_legacy_entry_without_hash_falls_back_to_fingerprint(self):
        (self.remote / "legacy.txt").write_text("aaaa")
        workspace = self.create()
        cache_ops.cache_pull(workspace, ["legacy.txt"])
        control = workspace.mirror_dir / ".ferret"
        index = self.index(workspace)
        del index["legacy.txt"]["sha256"]
        self.assertTrue(cache_store.valid_entry(index["legacy.txt"]))
        (control / "cache-index.json").write_text(json.dumps(index))
        local = workspace.cache_dir / "legacy.txt"
        self.edit_same_fingerprint(local, b"bbbb")

        result = cache_ops.cache_pull(workspace, ["legacy.txt"])
        self.assertEqual(result["conflicts"], [])
        self.assertEqual(result["localPaths"], {"legacy.txt": str(local)})
        self.assertEqual(local.read_bytes(), b"bbbb")

        before = (self.remote / "legacy.txt").stat()
        (self.remote / "legacy.txt").write_text("cccc")
        shifted = before.st_mtime_ns + 1_000_000_000
        os.utime(self.remote / "legacy.txt", ns=(shifted, shifted))
        upgraded = cache_ops.cache_pull(workspace, ["legacy.txt"])
        self.assertEqual(upgraded["pulled"], ["legacy.txt"])
        self.assertEqual(local.read_bytes(), b"cccc")
        self.assertIsNotNone(cache_store.valid_sha256(self.index(workspace)["legacy.txt"]))


class CacheStoreModuleTests(MirrorFixture):
    def test_cache_store_permissions_and_safe_reads(self):
        path = REPO / "scripts" / "remote_mcp" / "cache_store.py"
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o644)

        workspace = self.create()
        victim = self.state / "victim.txt"
        victim.write_text("outside")
        (workspace.cache_dir / "linked.txt").symlink_to(victim)
        with self.assertRaises(OSError):
            cache_store.read_cached_file(workspace.mirror_dir, "linked.txt")

    def test_push_blob_hides_resolution_flag_but_keeps_consistency(self):
        workspace = self.create()
        info = remote_ops.push_blob(workspace, "blob.txt", b"data", None, force=True)
        self.assertNotIn("resolvedInsideWorkspace", info)
        self.assertIn("cacheConsistent", info)


class IndexCommitRollbackTests(MirrorFixture):
    def test_record_failure_unlinks_new_cache_file(self):
        workspace = self.create()
        with patch("remote_mcp.cache_ops._record", side_effect=OSError("index full")):
            written = remote_ops.remote_write(workspace, "new.md", "data\n")
        self.assertNotIn("localPath", written)
        self.assertEqual((self.remote / "new.md").read_text(), "data\n")
        self.assertFalse((workspace.cache_dir / "new.md").exists())
        index = json.loads((workspace.mirror_dir / ".ferret" / "cache-index.json").read_text())
        self.assertNotIn("new.md", index)

    def test_record_failure_restores_existing_clean_cache_file(self):
        workspace = self.create()
        remote_ops.remote_write(workspace, "keep.md", "first\n")
        local = workspace.cache_dir / "keep.md"
        before = local.stat()
        original = local.read_bytes()
        with patch("remote_mcp.cache_ops._record", side_effect=OSError("index full")):
            written = remote_ops.remote_write(workspace, "keep.md", "second\n")
        self.assertNotIn("localPath", written)
        self.assertEqual((self.remote / "keep.md").read_text(), "second\n")
        self.assertEqual(local.read_bytes(), original)
        after = local.stat()
        self.assertEqual(after.st_mtime_ns, before.st_mtime_ns)
        self.assertEqual(after.st_mode & 0o777, before.st_mode & 0o777)
