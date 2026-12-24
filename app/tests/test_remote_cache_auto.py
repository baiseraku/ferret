"""Auto-mirroring edge cases for clickable local cache paths."""

from unittest.mock import patch

from test_remote_mcp import MirrorFixture
from remote_mcp import cache_ops, remote_ops


class CacheAutoMirrorTests(MirrorFixture):
    def test_pull_local_paths_include_fresh_and_up_to_date_only(self):
        folder = self.remote / "docs"
        folder.mkdir()
        (folder / "small.md").write_text("ok")
        (folder / "big.md").write_text("too large")
        (self.remote / ".ferret-secret").write_text("hidden")
        (self.remote / "conflict.txt").write_text("baseline")
        workspace = self.create()
        local = workspace.cache_dir / "docs" / "small.md"

        first = cache_ops.cache_pull(workspace, ["docs", ".ferret-secret"], max_file_bytes=2)
        self.assertEqual(first["pulled"], ["docs/small.md"])
        self.assertEqual(first["localPaths"], {"docs/small.md": str(local)})
        self.assertIn("docs/big.md", first["skipped"])
        self.assertIn(".ferret-secret", first["skipped"])

        second = cache_ops.cache_pull(workspace, ["docs/small.md"], max_file_bytes=2)
        self.assertEqual(second["pulled"], [])
        self.assertEqual(second["skipped"], ["docs/small.md"])
        self.assertEqual(second["localPaths"], {"docs/small.md": str(local)})
        self.assertEqual(local.read_text(), "ok")

        cache_ops.cache_pull(workspace, ["conflict.txt"])
        (self.remote / "conflict.txt").write_text("remote change")
        (workspace.cache_dir / "conflict.txt").write_text("local change")
        conflicted = cache_ops.cache_pull(workspace, ["conflict.txt"])
        self.assertEqual(conflicted["conflicts"],
                         [{"path": "conflict.txt", "reason": "both-changed"}])
        self.assertEqual(conflicted["localPaths"], {})

    def test_write_skips_oversized_outside_reserved_and_symlink(self):
        workspace = self.create()
        oversized = "x" * (cache_ops.AUTO_CACHE_MAX_BYTES + 1)
        result = remote_ops.remote_write(workspace, "large.bin", oversized)
        self.assertNotIn("localPath", result)
        self.assertFalse((workspace.cache_dir / "large.bin").exists())
        self.assertEqual((self.remote / "large.bin").stat().st_size, len(oversized))

        reserved = remote_ops.remote_write(workspace, ".ferret-note.txt", "secret")
        self.assertNotIn("localPath", reserved)
        self.assertFalse((workspace.cache_dir / ".ferret-note.txt").exists())

        (workspace.cache_dir / "linked").symlink_to(self.state)
        linked = remote_ops.remote_write(workspace, "linked/file.txt", "inside link")
        self.assertNotIn("localPath", linked)
        self.assertEqual((self.remote / "linked/file.txt").read_text(), "inside link")
        self.assertFalse((self.state / "file.txt").exists())

        remote_root = self.state / "full" / "repo"
        remote_root.mkdir(parents=True)
        full = self.create(remote=remote_root, sandbox="full-access")
        outside = self.state / "outside.txt"
        outside_write = remote_ops.remote_write(full, str(outside), "outside")
        self.assertNotIn("localPath", outside_write)
        self.assertEqual(outside.read_text(), "outside")
        self.assertFalse((full.cache_dir / "outside.txt").exists())

    def test_edit_fetches_when_cache_is_absent(self):
        (self.remote / "fresh.md").write_text("old\n")
        workspace = self.create()
        with patch.object(remote_ops, "fetch_blob", wraps=remote_ops.fetch_blob) as fetch:
            result = remote_ops.remote_edit(workspace, "fresh.md", "old", "new")
        self.assertTrue(fetch.called)
        local = workspace.cache_dir / "fresh.md"
        self.assertEqual(result["localPath"], str(local))
        self.assertEqual(local.read_text(), "new\n")

    def test_dirty_or_untracked_cache_is_never_overwritten(self):
        workspace = self.create()
        remote_ops.remote_write(workspace, "tracked.md", "one\n")
        local = workspace.cache_dir / "tracked.md"
        local.write_text("dirty local\n")
        with patch.object(remote_ops, "fetch_blob", wraps=remote_ops.fetch_blob) as fetch:
            edited = remote_ops.remote_edit(workspace, "tracked.md", "one", "two")
        self.assertNotIn("localPath", edited)
        self.assertFalse(fetch.called)
        self.assertEqual(local.read_text(), "dirty local\n")
        self.assertEqual((self.remote / "tracked.md").read_text(), "two\n")

        untracked = workspace.cache_dir / "untracked.md"
        untracked.write_text("local only\n")
        written = remote_ops.remote_write(workspace, "untracked.md", "remote only\n")
        self.assertNotIn("localPath", written)
        self.assertEqual(untracked.read_text(), "local only\n")
        self.assertEqual((self.remote / "untracked.md").read_text(), "remote only\n")

    def test_local_cache_failure_does_not_fail_remote_write(self):
        workspace = self.create()
        with patch("remote_mcp.cache_store.os.replace", side_effect=OSError("disk full")):
            written = remote_ops.remote_write(workspace, "notes.md", "data\n")
        self.assertNotIn("localPath", written)
        self.assertEqual(written["size"], len("data\n"))
        self.assertEqual((self.remote / "notes.md").read_text(), "data\n")

    def test_preview_toggle_controls_automatic_cache_only(self):
        import json
        self.preview.stop()
        workspace = self.create()
        self.config.parent.mkdir(parents=True, exist_ok=True)

        def switch(enabled):
            self.config.write_text(json.dumps({
                "agentFeatures": {"preview": {"codex": {"enabled": enabled}}}
            }))

        switch(False)
        local = workspace.cache_dir / "demo.txt"
        with patch.object(remote_ops, "fetch_blob") as fetch:
            written = remote_ops.remote_write(workspace, "demo.txt", "before")
            edited = remote_ops.remote_edit(workspace, "demo.txt", "before", "after")
            self.assertNotIn("localPath", written)
            self.assertNotIn("localPath", edited)
            fetch.assert_not_called()
            self.assertFalse(local.exists())
        self.assertEqual(cache_ops.cache_pull(workspace, ["demo.txt"])["pulled"], ["demo.txt"])
        self.assertEqual(local.read_text(), "after")
        switch(True)
        remote_ops.remote_edit(workspace, "demo.txt", "after", "enabled")
        self.assertEqual(local.read_text(), "enabled")
        switch(False)
        remote_ops.remote_edit(workspace, "demo.txt", "enabled", "disabled")
        self.assertEqual(local.read_text(), "enabled")
        self.assertEqual((self.remote / "demo.txt").read_text(), "disabled")
