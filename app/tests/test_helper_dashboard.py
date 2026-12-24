"""Exercise local dashboard and cleanup in disposable project storage."""
import fcntl
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from codex_mcp import dashboard, desktop, maintenance
from codex_mcp.mail import Mailbox
from codex_mcp.pool import Project
from codex_mcp.server import Server


class DashboardTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[2] / ".cache")
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        for module in ("desktop", "dashboard", "pool"):
            stub = patch("codex_mcp." + module + ".base_dir", return_value=self.base)
            stub.start()
            self.addCleanup(stub.stop)
        self.project = Project(self.base)
        self.one, self.other = [str(uuid.uuid4()) for _ in range(2)]
        for tid, team in [(self.one, "one"), (self.other, "other")]:
            self.project.save(dict(id=tid, project=str(self.base), team=team, state="completed", name="work"))
        self.key = next(g["key"] for g in dashboard.request({})["groups"] if g["team"] == "one")

    def test_group_messages(self):
        server = Mock(connection_team="one")
        for to in ("agy", self.one):
            dashboard.request(dict(key=self.key, to=to, text="收到请回复"))
        box = Mailbox(self.project)
        self.assertEqual(box.inbox(self.one)["messages"][0]["sender"], "user:one")
        for team, expected in [("one", 1), ("other", 0)]:
            inbox = Server.call(server, "codex_messages", dict(team=team), self.project)
            self.assertEqual(len(inbox["messages"]), expected)
        Server.call(server, "codex_message", dict(team="one", to="user", text="ok"), self.project)
        box.send(self.one, "user", "回复")
        box.send(self.other, "agy", "private")
        result = dashboard.request(dict(key=self.key))
        self.assertEqual([r["body"] for r in result["notes"]], ["收到请回复"] * 2 + ["ok", "回复"])
        with self.assertRaises(ValueError):
            dashboard.request(dict(key=self.key, to=self.other, text="wrong group"))
        with self.assertRaises(ValueError):
            dashboard.request(dict(key="missing", to="agy", text="stale"))

    def test_opt_in(self):
        with patch.object(desktop, "_open") as launch:
            self.assertEqual(desktop.ensure_running(), "disabled")
            launch.assert_not_called()
            self.assertTrue(dashboard.request(dict(launch=True))["launch"])
            desktop.ensure_running()
            launch.assert_called_once_with()
            self.assertFalse(dashboard.request(dict(launch=False))["launch"])

    def test_locks_and_links(self):
        stage = self.base / ".ferret/tmp"
        stage.mkdir(parents=True)
        file = stage / "stage-12345678"
        file.touch()
        keep = stage / "stage-87654321"
        keep.symlink_to(file)
        temp = self.project.path / "tmp_1234567"
        temp.touch()
        self.assertEqual(maintenance.prune(stage, "stage-.*", time.time() - 86400), 0)
        with temp.open() as stream:
            fcntl.flock(stream, fcntl.LOCK_EX)
            self.assertEqual(maintenance.clean(self.base, [self.base], time.time() + 90000), 1)
            self.assertFalse(file.exists())
            self.assertTrue(keep.is_symlink())
            self.assertTrue(temp.exists())
        self.assertTrue(self.project.file(self.one).is_file())
