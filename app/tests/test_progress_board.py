"""Board protocol, process contention, byte accounting and membership boundaries."""
from concurrent.futures import ThreadPoolExecutor
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import uuid

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from codex_mcp import board, herdr, herdr_board
from codex_mcp.archive import detach
from codex_mcp.mail import Mailbox
from codex_mcp.pool import Project
from codex_mcp.server import Server
from codex_mcp.teams import owner
from codex_switch import vault
from manage_mcp import server as manage


class Boards(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=ROOT / ".cache")
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        env = patch.dict(os.environ, HOME=str(self.base / "home"), CODEX_HOME=str(self.base / ".codex"),
                         FERRET_HELPER_CHILD="", FERRET_CODEX_INSTANCE_ID="")
        env.start()
        self.addCleanup(env.stop)

    def test_byte_boundary_rotation_and_rejection(self):
        def submit(text=None):
            return board.access(self.base, ["first"], "supervisor", text)

        with patch.object(vault, "now", return_value="2026-12-24T01:02:03+00:00"):
            self.assertEqual(submit()["notes"], [])
            sample = '进度😀"\n\\'
            used = submit(sample)["bytes"]
            full = sample + "x" * (5000 - used)
            self.assertEqual(submit(full), dict(posted=True, bytes=5000, limit=5000, dropped=1))
            path, = (self.base / "boards").glob("*.json")
            self.assertEqual(path.stat().st_size, 5000)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            before = path.read_bytes()
            for invalid in (full + "x", "好" * 1700, " ", 1, False, "x\x00", "\ud801"):
                with self.assertRaises(ValueError):
                    submit(invalid)
                self.assertEqual(path.read_bytes(), before)
            self.assertEqual(submit("甲")["dropped"], 1)
            submit("乙")
            submit("丙")
            self.assertEqual(submit(full[:-100])["dropped"], 2)
            self.assertEqual([n["text"] for n in submit()["notes"]], ["丙", full[:-100]])
            self.assertEqual(submit()["bytes"], path.stat().st_size)
            self.assertLessEqual(path.stat().st_size, 5000)

    def test_concurrent_processes(self):
        # Each interpreter must be ready before any of them can append.
        source = """
import sys
from pathlib import Path
from codex_mcp.board import access
print('ready', flush=True)
sys.stdin.readline()
print(access(Path(sys.argv[1]), ['shared'], sys.argv[2], '进度')['dropped'])
"""
        writers = []
        for i in range(16):
            proc = subprocess.Popen([sys.executable, "-B", "-c", source, str(self.base), str(i)],
                                    cwd=ROOT / "scripts", stdin=-1, stdout=-1, text=True)
            self.addCleanup(proc.__exit__, None, None, None)
            writers.append(proc)
        for proc in writers:
            self.assertEqual(proc.stdout.readline().strip(), "ready")
        for proc in writers:
            proc.stdin.write("go\n")
            proc.stdin.flush()
        for proc in writers:
            self.assertEqual(proc.communicate(timeout=10)[0].strip(), "0")
            self.assertEqual(proc.returncode, 0)
        result = board.access(self.base, ["shared"], "supervisor")
        self.assertCountEqual([n["sender"] for n in result["notes"]], map(str, range(16)))
        self.assertLessEqual(result["bytes"], 5000)

    def test_different_boards_do_not_block(self):
        board.access(self.base, ["one"], "a", "private")
        lock, = (self.base / "boards").glob("*.lock")
        with ThreadPoolExecutor(1) as pool, vault.locked(lock):
            future = pool.submit(board.access, self.base, ["two"], "b", "other")
            self.assertTrue(future.result(timeout=3)["posted"])
        self.assertEqual(board.access(self.base, ["one"], "a")["notes"][0]["text"], "private")

    def test_mixed_readers_and_writers_at_capacity(self):
        def task(i):
            result = board.access(self.base, ["race"], str(i), "进度" * 50 if i % 5 == 0 else None)
            self.assertLessEqual(result["bytes"], 5000)
            if "notes" in result:
                self.assertEqual(len(board.encode(result["notes"])), result["bytes"])
            return result.get("dropped", 0)

        with ThreadPoolExecutor(12) as pool:
            removed = sum(pool.map(task, range(750)))
        remaining = board.access(self.base, ["race"], "supervisor")["notes"]
        self.assertEqual(removed + len(remaining), 150)
        self.assertEqual(len(remaining), len({n["sender"] for n in remaining}))

    def test_unsafe_or_corrupt_snapshot_is_not_overwritten(self):
        board.access(self.base, ["a"], "s", "ok")
        path, = (self.base / "boards").glob("*.json")
        path.write_bytes(b"bad")
        with self.assertRaises(ValueError):
            board.access(self.base, ["a"], "s", "changed")
        self.assertEqual(path.read_bytes(), b"bad")
        other = path.rename(self.base / "other")
        path.symlink_to(other)
        for text in (None, "new"):
            with self.assertRaises(ValueError):
                board.access(self.base, ["a"], "s", text)

    def test_current_supervisor_is_not_the_public_team_name(self):
        server = Server(io.StringIO(), cwd=self.base)
        self.addCleanup(server.close)
        def call(who, team="shared", **args):
            result = server.execute_tool(dict(name="codex_board", arguments=dict(team=team, **args),
                                              _meta=dict(threadId=who)), [])
            self.assertFalse(result["isError"], result)
            return json.loads(result["content"][0]["text"])

        call("owner", text="接口稳定")
        self.assertFalse(call("other")["notes"])
        self.assertFalse(call("owner", "another")["notes"])
        with self.assertRaises(ValueError):
            call("other", supervisor="owner")
        key = owner(dict(_meta=dict(threadId="owner")), "")
        project = Project(self.base, key)
        tid = str(uuid.uuid4())
        project.save(dict(id=tid, project=str(self.base), team="shared", supervisor=key, state="ready"))
        box = Mailbox(project)
        def helper(box, thread=tid, **args):
            return box.dispatch(tid, dict(threadId=thread, tool="ferret_board", arguments=args))

        self.assertTrue(helper(box, text="测试通过")["success"])
        notes = call("owner")["notes"]
        self.assertEqual([n["sender"] for n in notes], ["supervisor", tid])
        self.assertEqual(json.loads(helper(box)["contentItems"][0]["text"])["notes"], notes)
        self.assertEqual(box.inbox(None)["messages"], [])
        for attack in [dict(team="another"), dict(sender="supervisor"), dict(thread="fake"), dict(text=None)]:
            self.assertFalse(helper(box, **attack)["success"])
        self.assertFalse(helper(Mailbox(Project(self.base, "other")))["success"])
        self.assertFalse(board.desktop(Project(self.base / "other", key), "shared")["notes"])
        detach(project, tid)
        self.assertFalse(helper(box)["success"])

    def test_missing_metadata_separates_connections(self):
        def call(server, **args):
            reply = server.execute_tool(dict(name="codex_board", arguments=dict(team="shared", **args)), [])
            return json.loads(reply["content"][0]["text"])
        first, second = [Server(io.StringIO(), cwd=self.base) for _ in range(2)]
        self.addCleanup(first.close)
        self.addCleanup(second.close)
        call(first, text="private")
        self.assertFalse(call(second)["notes"])
        self.assertEqual(len(call(first)["notes"]), 1)


class HerdrBoards(unittest.TestCase):
    setUp = Boards.setUp

    def test_family_only(self):
        rows, records = [], []
        for i, parent in enumerate([None, "t1", "t1", None, "t4", "t2", "t9"], 1):
            address = f"t{i}"
            pid = os.getppid() if i == 1 else 1000 + i
            rows.append(dict(address=address, created_ms=i, state="live", parent=parent,
                             cwd=str(self.base), foreground=dict(name="codex", pid=pid)))
            records.append((f"instance{i}", dict(herdrAddress=address, childPid=pid, launcherPid=5000+i)))

        def act(i, text=None, instance=None):
            with patch.dict(os.environ, HC_TERMINAL_ID=f"t{i}",
                            FERRET_CODEX_INSTANCE_ID=f"instance{instance or i}"):
                return herdr_board.access(text)

        with patch.object(herdr, "_rpc", return_value=dict(terminals=rows)) as rpc, \
                patch.object(herdr_board, "registrations", return_value=records), \
                patch.object(herdr_board.agent_launcher, "not_exited", return_value=True):
            act(1, "分工")
            act(2, "已查")
            self.assertEqual([n["sender"] for n in act(3)["notes"]], ["supervisor", "t2@2"])
            self.assertFalse(act(4)["notes"])
            self.assertFalse(act(5)["notes"])
            self.assertEqual(manage.run("ferret_herdr_board", {})["notes"], act(1)["notes"])
            with self.assertRaises(ValueError):
                manage.validate("ferret_herdr_board", {"sender": "t1"})
            with self.assertRaises(ValueError):
                act(1, instance=2)
            for i in (6, 7):
                with self.assertRaises(ValueError):
                    act(i)
            self.assertTrue(all(c.args[0] == "terminal.list" for c in rpc.call_args_list))
            self.assertEqual(manage.run("ferret_herdr_board", {"text": "喵" * 2000})["errorCode"], "note_too_large")
            records[0] = ("new-instance", records[0][1])
            self.assertEqual(act(2)["notes"], [])
            records[0] = ("instance1", records[0][1])
            rows[0]["created_ms"] = 100
            self.assertFalse(act(1)["notes"])
            with self.assertRaises(ValueError):
                act(2)
            rows[0]["foreground"]["pid"] = 9999
            with self.assertRaises(ValueError):
                act(1)
            self.assertFalse(manage.run("ferret_herdr_board", {})["ok"])
            with patch.object(herdr, "active", return_value=False), self.assertRaises(ValueError):
                act(4)
