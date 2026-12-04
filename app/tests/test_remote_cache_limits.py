"""Cache index size guard and forced-pull hashing regressions."""

import json
from unittest.mock import patch

from test_remote_mcp import MirrorFixture
from remote_mcp import cache_ops, cache_store


class IndexSizeGuardTests(MirrorFixture):
    def test_record_rejects_oversized_index_without_writing(self):
        workspace = self.create()
        control = workspace.mirror_dir / ".ferret"
        index_path = control / "cache-index.json"
        index = cache_ops._index(control)
        cache_ops._record(workspace, control, index, "kept.txt", {"size": 1, "mtime": 1.0})
        before = index_path.read_bytes()
        baseline = json.loads(before)

        limit = len(before) + 64
        with patch.object(cache_ops, "MAX_INDEX_BYTES", limit):
            with self.assertRaisesRegex(ValueError, "exceeds maximum size"):
                cache_ops._record(workspace, control, index, "x" * 1024,
                                  {"size": 2, "mtime": 2.0})
            # The on-disk index is untouched and still readable under the cap.
            self.assertEqual(index_path.read_bytes(), before)
            self.assertEqual(cache_ops._index(control), baseline)
        self.assertEqual(index, baseline)


class ForcedPullHashTests(MirrorFixture):
    def test_force_pull_skips_hashing_and_replaces_grown_local_file(self):
        (self.remote / "grow.txt").write_text("aaaa")
        workspace = self.create()
        cache_ops.cache_pull(workspace, ["grow.txt"])
        local = workspace.cache_dir / "grow.txt"
        self.assertEqual(local.read_bytes(), b"aaaa")
        local.write_bytes(b"bbbb" + b"x" * 8192)

        with patch.object(cache_store, "hash_cached_file",
                          side_effect=AssertionError("hashing must be skipped")) as hashed:
            result = cache_ops.cache_pull(workspace, ["grow.txt"], force=True)

        self.assertEqual(hashed.call_count, 0)
        self.assertEqual(result["pulled"], ["grow.txt"])
        self.assertEqual(result["conflicts"], [])
        self.assertEqual(local.read_bytes(), b"aaaa")
