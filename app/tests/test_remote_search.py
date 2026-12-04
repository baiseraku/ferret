"""Verify search engine selection with the remote helper's executable path isolated."""

import os
from pathlib import Path
import shutil
import time
import unittest
from unittest.mock import patch

from test_remote_mcp import MirrorFixture
from remote_mcp import remote_helper, remote_ops


class SearchFallbackTests(MirrorFixture):
    def setUp(self):
        super().setUp()
        self.workspace = self.create()
        self.bin = self.state / "bin"
        self.bin.mkdir()

    def use_system_grep(self):
        grep = shutil.which("grep")
        if not grep:
            self.skipTest("grep is unavailable")
        (self.bin / "grep").symlink_to(Path(grep).resolve())

    def fake_command(self, name, script):
        executable = self.bin / name
        executable.write_text(f"#!/bin/sh\n{script}\n")
        executable.chmod(0o700)

    def search(self, pattern, **kwargs):
        with patch.dict(os.environ, {"PATH": str(self.bin)}):
            return remote_ops.remote_search(self.workspace, pattern, **kwargs)

    def test_grep_literal_and_regex_skip_ignored_binary_and_symlinks(self):
        self.use_system_grep()
        relative = "nested/colon:\nfilename.txt"
        path = self.remote / relative
        path.parent.mkdir()
        path.write_text("other\nneedle.12\nneedleX34\n", encoding="utf-8")
        for name in remote_helper.SKIP_DIRS:
            ignored = path.parent / name
            ignored.mkdir()
            (ignored / "file").write_text("needle.99\n")
        (self.remote / "binary").write_bytes(b"\x00needle.99\n")
        (self.remote / "file-link").symlink_to(path)
        outside = self.state / "outside"
        outside.mkdir()
        (outside / "file").write_text("needle.99\n")
        (self.remote / "dir-link").symlink_to(outside, target_is_directory=True)

        for pattern, literal in (("needle.12", True), (r"needle\.[0-9]+", False)):
            with self.subTest(pattern=pattern):
                self.assertEqual(self.search(pattern, literal=literal), {
                    "engine": "grep", "matches": [{"path": relative, "line": 2, "text": "needle.12"}],
                    "truncated": False, "timedOut": False,
                })
        self.assertEqual(self.search("absent", literal=True), {
            "engine": "grep", "matches": [], "truncated": False, "timedOut": False,
        })

    def test_grep_limits_single_file_matches_and_line_length(self):
        self.use_system_grep()
        file = self.remote / "-file:odd"
        content = "needle" + "𐀀" * 25000
        file.write_text(f"first\n{content}\nneedle again\n", encoding="utf-8")
        self.assertEqual(self.search("needle", path=file.name, max_matches=1), {
            "engine": "grep", "matches": [{"path": file.name, "line": 2, "text": content[:2000]}],
            "truncated": True, "timedOut": False,
        })

    def test_grep_used_after_rg_error(self):
        self.use_system_grep()
        self.fake_command("rg", "exit 2")
        self.assertEqual(self.search("absent")["engine"], "grep")

    def test_python_used_when_engines_are_missing_or_fail(self):
        (self.remote / "a.txt").write_text("needle\n")
        expected = {"engine": "python", "matches": [{"path": "a.txt", "line": 1, "text": "needle"}],
                    "truncated": False, "timedOut": False}
        self.assertEqual(self.search("needle"), expected)
        self.fake_command("grep", r"printf 'discard\0001:needle\n'; exit 2")
        self.assertEqual(self.search("needle"), expected)

    def test_grep_stops_at_deadline(self):
        self.fake_command("grep", "exec /bin/sleep 10")
        start = time.monotonic()
        self.assertEqual(self.search("absent", timeout=1), {
            "engine": "grep", "matches": [], "truncated": True, "timedOut": True,
        })
        self.assertLess(time.monotonic() - start, 5)
