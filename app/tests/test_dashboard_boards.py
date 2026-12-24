"""Dashboard reads one board, with no join between same-workspace supervisors."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import uuid

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from codex_mcp import board, dashboard, herdr, herdr_board
from codex_mcp.archive import detach
from codex_mcp.pool import Project


class DashboardBoards(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=ROOT / ".cache")
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        env = patch.dict(os.environ, HOME=str(self.base), CODEX_HOME=str(self.base / ".codex"))
        env.start()
        self.addCleanup(env.stop)

    def test_desktop_same_team_different_owners(self):
        ids = []
        for i in range(2):
            project = Project(self.base, f"private-owner-{i}")
            helper = str(uuid.uuid4())
            ids.append(helper)
            project.save(dict(id=helper, project=str(self.base), name=f"成员{i}", state="ready",
                              supervisor=project.supervisor, team="shared"))
            board.desktop(project, "shared", helper, f"内容{i}")
        self.assertIsNone(dashboard.request({}).get("board"))
        first = dashboard.request(dict(board="", focus=ids[1]))
        selected = first["board"]
        self.assertEqual(len(selected["choices"]), 2)
        self.assertEqual(selected["notes"][0]["name"], "成员1")
        self.assertNotIn("内容0", json.dumps(first, ensure_ascii=False))
        self.assertNotIn("private-owner", json.dumps(first))
        other = next(c["id"] for c in selected["choices"] if c["id"] != selected["selected"])
        second = dashboard.request(dict(board=other, key=first["key"], focus=ids[1]))
        self.assertEqual([n["body"] for n in second["board"]["notes"]], ["内容0"])
        self.assertEqual(second["notes"], [])
        detach(project, ids[0])
        after = dashboard.request(dict(board=other, key=first["key"]))
        self.assertNotIn("内容0", json.dumps(after, ensure_ascii=False))
        self.assertEqual(len(after["board"]["choices"]), 1)

    def test_herdr_two_supervisors_and_helper(self):
        rows = [dict(address=f"t{i}", created_ms=i, state="live", name=f"会话{i}",
                     parent=parent, cwd=str(self.base), foreground=dict(name="codex", pid=200+i))
                for i, parent in enumerate([None, "t1", None, "t2"], 1)]
        managed = {r["address"]: (f'private-{r["address"]}', r["foreground"]["pid"]) for r in rows}
        with patch.object(herdr, "_rpc", return_value=dict(terminals=rows)) as rpc, \
                patch.object(herdr_board, "verified", return_value=managed), \
                patch.object(herdr, "resume_ids", return_value=set()):
            first = herdr.request(dict(board="", focus="t2@2"))
            self.assertEqual(rpc.call_count, 1)
            self.assertFalse((herdr.support() / "boards").exists())
            self.assertEqual(len(first["board"]["choices"]), 2)
            self.assertEqual(first["board"]["notes"], [])
            self.assertEqual(first["board"]["limit"], 5000)
            agents = herdr.agents_online()
            scope = herdr_board.scope_for(agents, managed, "t1")
            board.access(herdr.support(), scope, "supervisor", "主会话进度")
            written = board.access(herdr.support(), scope, "t2@2", "子进度")
            result = herdr.request(dict(board=first["board"]["selected"], focus="t3@3"))
            self.assertEqual(result["board"]["bytes"], written["bytes"])
            self.assertEqual([n["name"] for n in result["board"]["notes"]], ["主 Agent", "会话2"])
            self.assertFalse(result["notes"])
            self.assertNotIn("private-t1", json.dumps(result))
            self.assertFalse(herdr.request(dict(board="", focus="t3@3"))["board"]["notes"])
            self.assertIsNone(herdr.request({}).get("board"))
            path, = (herdr.support() / "boards").glob("*.json")
            path.write_bytes(b"bad")
            error = herdr.request(dict(board="", focus="t1@1"))
            self.assertIn("error", error["board"])
            self.assertEqual(len(error["groups"]), 1)
            self.assertEqual(path.read_bytes(), b"bad")
            managed.clear()
            self.assertEqual(herdr.request(dict(board=""))["board"]["choices"], [])
