"""Project-local instructions are independent of global skills and SSH."""
from unittest.mock import patch

from test_remote_mcp import MirrorFixture, REPO
from remote_mcp import mirror_docs, remote_ops


class MirrorSkillTests(MirrorFixture):
    def test_create_and_refresh(self):
        workspace = self.create()
        target = workspace.mirror_dir / ".agents/skills/ferret-remote/SKILL.md"
        source = REPO / "docs/skills/ferret-remote/SKILL.md"
        self.assertEqual(target.read_bytes(), source.read_bytes())
        self.assertFalse((self.home / ".agents/skills/ferret-remote").exists())
        target.unlink()
        with patch.object(remote_ops, "documents", side_effect=OSError("offline")):
            with self.assertRaises(OSError):
                mirror_docs.refresh_docs(workspace)
        self.assertEqual(target.read_bytes(), source.read_bytes())
        target.write_text("custom")
        self.assertIn("docsError", mirror_docs.refresh_docs(workspace))
        self.assertEqual(target.read_text(), "custom")

    def test_symlink_protected(self):
        workspace = self.create()
        folder = workspace.mirror_dir / ".agents"
        folder.rename(workspace.mirror_dir / "original")
        folder.symlink_to(self.home)
        self.assertIn("docsError", mirror_docs.refresh_docs(workspace))
        self.assertFalse((self.home / "skills").exists())
