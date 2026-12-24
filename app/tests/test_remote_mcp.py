"""Remote mirror behavior with SSH replaced by a local helper subprocess."""

import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))
from remote_mcp import binding, cache_ops, mirror_docs, remote_ops, server, ssh_pool, workspace_cli


def run_helper(host, command, stdin_bytes=b"", timeout=30, retryable=True):
    argv = shlex.split(command)
    return subprocess.run([sys.executable, "-B", *argv[1:]], input=stdin_bytes,
                          capture_output=True, timeout=timeout)


class MirrorFixture(unittest.TestCase):
    def setUp(self):
        state = REPO / ".cache"
        state.mkdir(exist_ok=True)
        session = tempfile.TemporaryDirectory(dir=state, prefix="remote-mcp-test-")
        self.addCleanup(session.cleanup)
        self.state = Path(session.name).resolve()
        self.home = self.state / "home"
        self.home.mkdir()
        self.config = self.home / "Library/Application Support/Ferret/config.json"
        environment = patch.dict(os.environ, {"HOME": str(self.home), "CFFIXED_USER_HOME": str(self.home)})
        environment.start()
        self.addCleanup(environment.stop)
        for key in ("CODEX_HOME", "DSH_HOME", "MINIMAX_DATA_DIR", "MAVIS_DATA_DIR"):
            os.environ.pop(key, None)
        self.root = self.state / "mirrors"
        self.remote = self.state / "server" / "repo"
        self.remote.mkdir(parents=True)
        self.ssh = patch.object(ssh_pool, "run_ssh", side_effect=run_helper)
        self.preview = patch.object(remote_ops, "_preview_enabled", return_value=True)
        self.preview.start()
        self.addCleanup(self.preview.stop)
        self.ssh.start()
        self.addCleanup(self.ssh.stop)

    def create(self, *, remote=None, host="probe", sandbox="workspace-write", name="Research Server"):
        result = workspace_cli.create_mirror(self.root, name, host,
                                             str(remote or self.remote), sandbox=sandbox, config_path=self.config)
        self.assertNotIn("docsError", result)
        return binding.load_binding(result["mirrorPath"])

    def cli(self, *args, cwd=None):
        response = subprocess.run(
            [sys.executable, "-B", str(REPO / "scripts/remote_mcp/workspace_cli.py"), *map(str, args)],
            cwd=cwd or REPO, capture_output=True, text=True, check=False,
        )
        self.assertEqual(len(response.stdout.splitlines()), 1, response.stderr)
        return response.returncode, json.loads(response.stdout)


class BindingTests(MirrorFixture):
    def test_creation_reuse_and_disambiguation(self):
        workspace = self.create()
        repeated = self.create(remote=str(self.remote) + "/./", name="Renamed")
        second_path = self.state / "other" / "repo"
        second_path.mkdir(parents=True)
        second = self.create(remote=second_path)
        self.assertEqual(workspace, repeated)
        self.assertEqual(workspace.name, "remote-Research-Server-repo")
        self.assertRegex(second.name, re.escape(workspace.name) + "-[a-f0-9]{6}$")
        self.assertNotEqual(workspace.id, second.id)
        self.assertEqual(self.create(remote=second_path), second)
        meta = workspace.mirror_dir / ".ferret" / "meta.json"
        self.assertEqual(json.loads(meta.read_text()), {
            "version": 1, "id": workspace.id, "name": workspace.name,
            "probeHost": "probe", "serverName": "Research Server", "sandbox": "workspace-write",
            "remotePath": str(self.remote), "createdAt": workspace.created_at,
        })
        self.assertTrue((workspace.mirror_dir / ".ferret" / "audit.log").is_file())
        self.assertEqual(meta.read_bytes(), meta.with_name("binding.json").read_bytes())
        self.assertFalse((workspace.mirror_dir / ".agents/hooks.json").exists())
        self.assertTrue((workspace.mirror_dir / ".ferret" / "tmp").is_dir())
        self.assertTrue(workspace.cache_dir.is_dir())

    def test_binding_resolution_precedence_and_guard(self):
        explicit = self.create(host="explicit")
        root = self.create(host="root")
        cwd = self.create(host="cwd")
        roots = [{"uri": root.cache_dir.as_uri()}]
        self.assertEqual(binding.resolve_binding(str(explicit.mirror_dir), roots, cwd.cache_dir), explicit)
        self.assertEqual(binding.resolve_binding(explicit.id, roots, cwd.cache_dir, mirror_root=self.root), explicit)
        self.assertEqual(binding.resolve_binding(roots=roots, cwd=cwd.cache_dir), root)
        self.assertEqual(binding.resolve_binding(cwd=cwd.cache_dir), cwd)
        with self.assertRaisesRegex(binding.NotRemoteMirrorError, "local directory"):
            binding.resolve_binding(str(self.state), roots, cwd.cache_dir)
        with self.assertRaisesRegex(binding.NotRemoteMirrorError, "local directory"):
            binding.resolve_binding(cwd=self.state)
        with self.assertRaisesRegex(binding.NotRemoteMirrorError, "Multiple MCP roots"):
            binding.resolve_binding(roots=roots + [{"uri": cwd.mirror_dir.as_uri()}])
        deep = cwd.mirror_dir.joinpath(*(["dir"] * 13))
        deep.mkdir(parents=True)
        self.assertIsNone(binding.find_mirror(deep))

    def test_sandbox_modes_and_path_segments(self):
        root = "/srv/repo"
        binding.check_sandbox("read-only", "read", "/etc/hosts", root)
        for operation in ("write", "exec", "fs_op"):
            with self.subTest(operation=operation), self.assertRaises(PermissionError):
                binding.check_sandbox("read-only", operation, root, root)
        with self.assertRaises(PermissionError):
            binding.check_sandbox("workspace-write", "exec", root, root)
        binding.check_sandbox("workspace-write", "write", "a/../file", root)
        for path in ("/srv/repo-neighbor/file", "../repo/file", "/srv/repo/../../elsewhere"):
            with self.subTest(path=path), self.assertRaises(PermissionError):
                binding.check_sandbox("workspace-write", "fs_op", path, root)
        binding.check_sandbox("full-access", "write", "../outside", root)

    def test_remote_mutations_reject_symlink_escape(self):
        workspace = self.create()
        outside = self.state / "outside"
        outside.mkdir()
        (self.remote / "link").symlink_to(outside)
        with self.assertRaisesRegex(ValueError, "resolves outside"):
            remote_ops.remote_write(workspace, "link/new/nested/fresh.txt", "test")
        (self.remote / "file-link").symlink_to(outside / "fresh.txt")
        with self.assertRaisesRegex(ValueError, "resolves outside"):
            remote_ops.remote_write(workspace, "file-link", "test")
        (self.remote / "safe.txt").write_text("inside")
        with self.assertRaisesRegex(ValueError, "resolves outside"):
            remote_ops.remote_fs_op(workspace, "move", "safe.txt", "link/moved.txt")
        self.assertFalse(list(outside.iterdir()))

    def test_remote_write_creates_parents_within_workspace(self):
        workspace = self.create()
        path = "new/nested/file.txt"
        text = "新文件\n"
        info = remote_ops.remote_write(workspace, path, text)
        self.assertEqual(info["size"], len(text.encode("utf-8")))
        self.assertEqual((self.remote / path).read_bytes(), text.encode("utf-8"))
        for path in ("../outside/new/file.txt", str(self.state / "outside/new/file.txt")):
            with self.subTest(path=path), self.assertRaises(PermissionError):
                remote_ops.remote_write(workspace, path, text)
        self.assertFalse((self.remote.parent / "outside").exists())
        self.assertFalse((self.state / "outside").exists())


class DocumentTests(MirrorFixture):
    def test_managed_docs_refresh_and_strip(self):
        original = "# Remote project\n\nOriginal instructions.\n"
        (self.remote / "AGENTS.md").write_text(original)
        (self.remote / ".git").mkdir()
        (self.remote / "source" / "nested").mkdir(parents=True)
        (self.remote / "source" / "main.py").touch()
        (self.remote / "source" / "nested" / "deep.py").touch()
        workspace = self.create()
        path = workspace.mirror_dir / "AGENTS.md"
        first = path.read_text()
        self.assertIn(str(workspace.cache_dir), first)
        self.assertIn(f'workspace="{workspace.mirror_dir}"', first)
        self.assertIn(workspace.id, first)
        self.assertIn("remote_cache_push", first)
        self.assertIn("remote_cache_pull", first)
        self.assertNotIn("first pull", first)
        self.assertIn("Do not pull files merely to mention them", first)
        self.assertIn("Never emit unopenable remote paths", first)
        self.assertIn("directly on the remote server", first)
        self.assertIn(original, first)
        self.assertNotIn("Remote tree preview", first)
        legacy_tree = workspace.mirror_dir / ".ferret" / "remote-tree.txt"
        self.assertFalse(legacy_tree.exists())
        self.assertEqual(mirror_docs.strip_managed_block(first), original)

        legacy_tree.write_text("stale preview\n")
        path.write_bytes(b"User prefix\r\n" + first.encode() + b"\r\nLocal notes\r\n")
        (self.remote / "AGENTS.md").write_text("# Updated upstream\n")
        mirror_docs.refresh_docs(workspace)
        self.assertFalse(legacy_tree.exists())
        updated = path.read_bytes()
        self.assertTrue(updated.startswith(b"User prefix\r\n"))
        self.assertTrue(updated.endswith(b"\r\nLocal notes\r\n"))
        self.assertEqual(updated.count(mirror_docs.BEGIN.encode()), 1)
        self.assertIn(b"# Updated upstream", updated)
        self.assertNotIn(b"Original instructions", updated)
        (self.remote / "AGENTS.md").unlink()
        mirror_docs.refresh_docs(workspace)
        self.assertNotIn("Updated upstream", path.read_text())
        self.assertIn("Local notes", path.read_text())

    def test_marker_errors_fail_closed(self):
        with self.assertRaisesRegex(ValueError, "Unbalanced"):
            mirror_docs.strip_managed_block(mirror_docs.BEGIN + "\nmanaged contents\n")


class CacheTests(MirrorFixture):
    def test_cache_conflicts_both_directions_and_staging(self):
        remote = self.remote / "file.txt"
        remote.write_text("baseline")
        workspace = self.create()
        local = workspace.cache_dir / "file.txt"
        control = workspace.mirror_dir / ".ferret"
        with patch("remote_mcp.mirror_fs.tempfile.mkstemp", wraps=tempfile.mkstemp) as stage:
            pulled = cache_ops.cache_pull(workspace, ["file.txt"])
        self.assertEqual(pulled["pulled"], ["file.txt"])
        self.assertTrue(stage.call_args_list)
        self.assertTrue(all(call.kwargs["dir"] == control / "tmp" for call in stage.call_args_list))
        self.assertFalse(list((control / "tmp").iterdir()))
        self.assertEqual(local.stat().st_mtime_ns, remote.stat().st_mtime_ns)

        remote.write_text("remote changes")
        refused = cache_ops.cache_push(workspace, ["file.txt"])
        self.assertEqual(refused["conflicts"], [{"path": "file.txt", "reason": "remote-changed"}])
        self.assertEqual(remote.read_text(), "remote changes")

        local.write_text("my local changes")
        for sync in (cache_ops.cache_pull, cache_ops.cache_push):
            refused = sync(workspace, ["file.txt"])
            self.assertEqual(refused["conflicts"], [{"path": "file.txt", "reason": "both-changed"}])
        self.assertEqual(local.read_text(), "my local changes")
        self.assertEqual(cache_ops.cache_pull(workspace, ["file.txt"], force=True)["pulled"], ["file.txt"])
        self.assertEqual(local.read_text(), "remote changes")

        local.write_text("local-only changes")
        refused = cache_ops.cache_pull(workspace, ["file.txt"])
        self.assertEqual(refused["conflicts"], [{"path": "file.txt", "reason": "local-changed"}])
        self.assertEqual(cache_ops.cache_push(workspace, ["file.txt"])["pushed"], ["file.txt"])
        self.assertEqual(remote.read_text(), local.read_text())
        index = json.loads((control / "cache-index.json").read_text())
        self.assertEqual(index["file.txt"]["size"], remote.stat().st_size)

    def test_cache_paths_docs_and_reserved_files(self):
        workspace = self.create()
        victim = self.state / "victim"
        victim.mkdir()
        (workspace.cache_dir / "symlink").symlink_to(victim)
        for bad in ("../AGENTS.md", "nested/../file", "/etc/passwd", "symlink/file"):
            with self.subTest(path=bad), self.assertRaises(ValueError):
                binding.safe_cache_path(workspace.mirror_dir, bad)
        with self.assertRaises(ValueError):
            cache_ops.cache_pull(workspace, ["../somewhere"])
        with self.assertRaises(ValueError):
            cache_ops.cache_push(workspace, ["../somewhere"])

        docs = workspace.cache_dir / "AGENTS.md"
        source = "# Actual project instructions\n"
        docs.write_text(mirror_docs.merge_document("", mirror_docs.managed_block(workspace), source))
        (workspace.cache_dir / ".ferret-private").write_text("private")
        result = cache_ops.cache_push(workspace, ["AGENTS.md", ".ferret-private"])
        self.assertEqual(result["pushed"], ["AGENTS.md"])
        self.assertEqual(result["skipped"], [".ferret-private"])
        self.assertEqual((self.remote / "AGENTS.md").read_text(), source)
        self.assertEqual(docs.read_text(), source)
        self.assertFalse((self.remote / ".ferret-private").exists())

    def test_bounded_subdirectory_pull_and_remote_size_limit(self):
        folder = self.remote / "folder"
        folder.mkdir()
        (folder / "short.txt").write_text("ok")
        (folder / "large.txt").write_text("too large")
        workspace = self.create()
        result = cache_ops.cache_pull(workspace, ["folder"], max_file_bytes=2)
        self.assertEqual(result["pulled"], ["folder/short.txt"])
        self.assertEqual(result["skipped"], ["folder/large.txt"])
        for i in range(200):
            (folder / f"file-{i}").touch()
        with self.assertRaisesRegex(ValueError, "more than 200"):
            cache_ops.cache_pull(workspace, ["folder"])

    def test_existing_remote_change_checked_again_at_write(self):
        path = self.remote / "file"
        path.write_text("initial")
        workspace = self.create()
        cache_ops.cache_pull(workspace, ["file"])
        (workspace.cache_dir / "file").write_text("local changes")
        push = remote_ops.push_blob

        def concurrent_write(*args, **kwargs):
            path.write_text("racing remote edit")
            return push(*args, **kwargs)

        with patch.object(remote_ops, "push_blob", side_effect=concurrent_write):
            with self.assertRaisesRegex(ValueError, "changed before write"):
                cache_ops.cache_push(workspace, ["file"])
        self.assertEqual(path.read_text(), "racing remote edit")

    def test_cache_pull_local_paths_and_auto_mirror(self):
        remote = self.remote / "doc.md"
        remote.write_text("v1\n")
        workspace = self.create()
        local = workspace.cache_dir / "doc.md"
        first = cache_ops.cache_pull(workspace, ["doc.md"])
        self.assertEqual(first["localPaths"], {"doc.md": str(local)})
        second = cache_ops.cache_pull(workspace, ["doc.md"])
        self.assertEqual(second["skipped"], ["doc.md"])
        self.assertEqual(second["localPaths"], {"doc.md": str(local)})

        written = remote_ops.remote_write(workspace, "doc.md", "v2\n")
        self.assertEqual(written["localPath"], str(local))
        self.assertEqual(local.read_text(), "v2\n")
        edited = remote_ops.remote_edit(workspace, "doc.md", "v2", "v3")
        self.assertEqual(edited["localPath"], str(local))
        self.assertEqual(local.read_text(), "v3\n")
        index = json.loads((workspace.mirror_dir / ".ferret" / "cache-index.json").read_text())
        self.assertEqual(index["doc.md"]["size"], len("v3\n"))
        self.assertEqual(local.stat().st_mtime_ns, remote.stat().st_mtime_ns)
        self.assertEqual(cache_ops.cache_pull(workspace, ["doc.md"])["conflicts"], [])
        self.assertEqual(cache_ops.cache_push(workspace, ["doc.md"])["conflicts"], [])

    def test_auto_mirror_preserves_dirty_cache(self):
        workspace = self.create()
        remote_ops.remote_write(workspace, "notes.md", "remote\n")
        local = workspace.cache_dir / "notes.md"
        local.write_text("local\n")
        result = remote_ops.remote_write(workspace, "notes.md", "new remote\n")
        self.assertNotIn("localPath", result)
        self.assertEqual(local.read_text(), "local\n")
        edited = remote_ops.remote_edit(workspace, "notes.md", "new", "newest")
        self.assertNotIn("localPath", edited)
        self.assertEqual(local.read_text(), "local\n")
        self.assertEqual((self.remote / "notes.md").read_text(), "newest remote\n")


class WorkspaceCLITests(MirrorFixture):
    def test_stats_clear_and_full_local_delete(self):
        remote_file = self.remote / "keep.txt"
        remote_file.write_text("keep on remote")
        workspace = self.create()
        cache_ops.cache_pull(workspace, ["keep.txt"])
        mirror = workspace.mirror_dir
        hidden = mirror / ".ferret"
        (hidden / "tmp" / "stage").write_bytes(b"abc")
        (workspace.cache_dir / "hidden-link").symlink_to(self.remote)
        code, stats = self.cli("stats", "--mirror", mirror)
        self.assertEqual(code, 0)
        self.assertTrue(stats["exists"])
        self.assertEqual(stats["cacheBytes"], remote_file.stat().st_size)
        self.assertEqual(stats["cacheFileCount"], 1)
        self.assertGreater(stats["metaBytes"], 0)
        self.assertGreater(stats["allocatedBytes"], 0)
        code, all_stats = self.cli("stats-all", "--mirrors-json", json.dumps([str(mirror), str(mirror / "missing")]))
        self.assertEqual(code, 0)
        self.assertEqual(all_stats[0], stats)
        self.assertFalse(all_stats[1]["exists"])

        code, cleared = self.cli("clear-cache", "--mirror", mirror)
        self.assertEqual(code, 0)
        self.assertGreater(cleared["freedBytes"], 0)
        self.assertEqual(list(workspace.cache_dir.iterdir()), [])
        self.assertEqual(list((hidden / "tmp").iterdir()), [])
        self.assertEqual(json.loads((hidden / "cache-index.json").read_text()), {})
        self.assertTrue((hidden / "meta.json").exists())
        self.assertEqual(remote_file.read_text(), "keep on remote")

        arbitrary = self.state / "arbitrary"
        arbitrary.mkdir()
        self.assertEqual(self.cli("delete", "--mirror", arbitrary)[0], 1)
        self.assertTrue(arbitrary.is_dir())
        (workspace.cache_dir / "local.txt").touch()
        code, deleted = self.cli("delete", "--mirror", mirror)
        self.assertEqual(code, 0)
        self.assertGreater(deleted["freedBytes"], 0)
        self.assertFalse(mirror.exists())
        self.assertFalse(hidden.exists())
        self.assertFalse(workspace.cache_dir.exists())
        self.assertEqual(remote_file.read_text(), "keep on remote")


class ToolDescriptionTests(unittest.TestCase):
    def test_local_fields_are_named_exactly_per_tool(self):
        descriptions = {name: schema["description"] for name, (schema, _) in server.TOOLS.items()}
        self.assertIn("localPaths", descriptions["remote_cache_pull"])
        self.assertIsNone(re.search(r"localPath(?!s)", descriptions["remote_cache_pull"]))
        for name in ("remote_write", "remote_edit"):
            with self.subTest(tool=name):
                self.assertIn("localPath", descriptions[name])
                self.assertNotIn("localPaths", descriptions[name])
