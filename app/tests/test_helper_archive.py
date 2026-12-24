"""Archive detection, retained history, and background app startup."""
from contextlib import closing
from pathlib import Path
import sqlite3
import subprocess
import sys
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import test_codex_mcp
from codex_mcp.archive import Detached
from codex_mcp.desktop import ensure_running
from codex_mcp.mail import Mailbox
from codex_mcp.pool import Jobs, Project
from codex_mcp.server import Server


class HelperArchiveTests(unittest.TestCase):
    setUp = test_codex_mcp.CodexMCPTests.setUp

    def member(self, project):
        tid = str(uuid.uuid4())
        project.save(dict(id=tid, name="worker", state="completed", access="read-only",
                          project=str(self.root), team="one"))
        return tid

    def test_archive_watch_stops_worker_releases_writer_and_preserves_history(self):
        project = Project(self.root)
        first, second, third = [self.member(project) for _ in range(3)]
        mail = Mailbox(project)
        mail.send(first, second, "keep")
        jobs = Jobs()
        self.addCleanup(jobs.close)
        stop = threading.Event()
        jobs.active[first] = (stop, Mock())
        idle = Mock(__exit__=Mock())
        jobs.warm.idle[project.path, second] = (idle, Mock(), ())
        old = project.load(first)
        with closing(sqlite3.connect(self.codex / "state_5.sqlite")) as db:
            db.execute("CREATE TABLE threads(id TEXT PRIMARY KEY, archived INTEGER)")
            db.executemany("INSERT INTO threads VALUES (?,1)", [(first,), (second,)])
            db.commit()
            jobs.archives.scan(project)
            self.assertTrue(stop.is_set())
            self.assertFalse(jobs.warm.idle)
            self.assertEqual([r["id"] for r in project.list()], [third])
            db.execute("UPDATE threads SET archived=0")
            db.commit()
        project.save(old)
        with self.assertRaises(Detached):
            jobs.send(project, first, "should not run")
        with self.assertRaises(Detached):
            mail.send("agy", second, "wake")
        with self.assertRaises(Detached):
            mail.send(first, "agy", "late")
        self.assertEqual(mail.inbox(None)["messages"][0]["body"], "keep")
        self.assertFalse(project.file(first).exists())

    def test_rollout_fallback(self):
        project = Project(self.root)
        tid = self.member(project)
        folder = self.codex / "archived_sessions"
        folder.mkdir()
        (folder / ("rollout-test-" + tid + ".jsonl")).touch()
        self.assertEqual(project.list(), [])
        with self.assertRaises(Detached):
            project.status(tid)

    def test_desktop_launch_has_no_thread_url(self):
        self.assertEqual(ensure_running(), "disabled")
        launch = patch("codex_mcp.desktop.enabled", return_value=True)
        launch.start()
        self.addCleanup(launch.stop)
        self.assertEqual(ensure_running(), "separate_home")
        with patch("codex_mcp.desktop.pwd.getpwuid", return_value=SimpleNamespace(pw_dir=str(self.home))), \
                patch("codex_mcp.desktop.subprocess.run") as run:
            run.return_value.stdout = b""
            self.assertEqual(ensure_running(), "launch_requested")
            self.assertEqual(run.call_args.args[0], ["/usr/bin/open", "-g", "-b", "com.openai.codex"])
            run.return_value.stdout = b"ASN:ChatGPT"
            self.assertEqual(ensure_running(), "running")
            self.assertEqual(run.call_count, 3)
            run.side_effect = subprocess.TimeoutExpired("open", 2)
            self.assertEqual(ensure_running(), "unavailable")

    def test_only_explicit_actions_launch_desktop(self):
        project = Project(self.root)
        tid = self.member(project)
        server = Server(sys.stdout)
        self.addCleanup(server.close)
        with patch("codex_mcp.server.ensure_running", return_value="running") as launch, \
                patch.object(project, "create", return_value=dict(created=[dict(id=tid)])), \
                patch.object(server.jobs, "send", return_value=dict(id=tid)):
            server.call("codex_list", dict(team="one"), project)
            with self.assertRaisesRegex(ValueError, "协作组"):
                server.call("codex_message", dict(team="other", to=tid, text="note", wake=False), project)
            server.call("codex_message", dict(team="one", to=tid, text="note", wake=False), project)
            launch.assert_not_called()
            server.call("codex_create", dict(team="one"), project)
            server.call("codex_send", dict(id=tid, prompt="work"), project)
            self.assertEqual(launch.call_count, 2)
