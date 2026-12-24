"""Project boundaries, mailbox routing and actual Codex stdio with a loopback model fixture."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
import uuid

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from codex_mcp.client import Client, executable
from codex_mcp.mail import Mailbox
from codex_mcp.pool import Jobs, Project
from codex_mcp.server import Server, arguments, project_path


class Provider(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_POST(self):
        data = self.rfile.read(int(self.headers["Content-Length"]))
        self.server.saw_tools |= b"ferret_message" in data
        self.server.saw_board |= b"ferret_board" in data
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        item = dict(type="message", role="assistant", id="msg_1", status="completed",
                    content=[dict(type="output_text", text="fixture complete")])
        if self.server.board_note:
            item = dict(type="function_call", name="ferret_board", call_id="callBoard", id="fcBoard",
                        arguments=json.dumps(dict(text=self.server.board_note)))
            self.server.board_note = None
        elif self.server.recipient:
            item = dict(type="function_call", name="ferret_message", call_id="call1", id="fc1",
                        arguments=json.dumps(dict(to=self.server.recipient, text="hello")))
            self.server.recipient = None
        for event in [dict(type="response.created", response=dict(id="resp_1")),
                      dict(type="response.output_item.done", output_index=0, item=item),
                      dict(type="response.completed", response=dict(id="resp_1", status="completed", output=[item]))]:
            self.wfile.write(("event: " + event["type"] + "\ndata: " + json.dumps(event) + "\n\n").encode())


class CodexMCPTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name).resolve()
        self.root = self.home / "project"
        self.root.mkdir()
        self.codex = self.home / ".codex"
        self.codex.mkdir()
        env = patch.dict(os.environ, HOME=str(self.home), CODEX_HOME=str(self.codex))
        env.start()
        self.addCleanup(env.stop)

    def test_lean_preserves_required_mcp(self):
        client = Client(self.root)
        cfg = dict(mcp_servers={"node_repl": {}, "anysearch": {"required": True}, "custom": {}},
                   plugins={"browser@openai-bundled": {}, "custom": {}})
        with patch.object(client, "rpc", return_value={"config": cfg}):
            self.assertEqual(client.lean_config(), {"mcp_servers.node_repl.enabled": False,
                                                    "plugins.browser@openai-bundled.enabled": False})

    def test_team_recovery_and_mail(self):
        project = Project(self.root)
        roots = [{"uri": self.root.as_uri()}]
        server = Server(sys.stdout)
        self.addCleanup(server.close)

        def call(tool, conversation, **args):
            reply = server.execute_tool(dict(name="codex_" + tool, arguments=args,
                                             _meta=dict(conversationId=conversation)), roots)
            self.assertFalse(reply["isError"], reply)
            return json.loads(reply["content"][0]["text"])

        a, b = [call("list", chat)["team"] for chat in ("first", "second")]
        self.assertNotEqual(a, b)
        ids = []
        for key in (a, b, None):
            row = dict(id=str(uuid.uuid4()), name="review", project=str(self.root), state="ready")
            if key:
                row["team"] = key
            project.save(row)
            ids.append(row["id"])
            params = dict(threadId=row["id"], tool="ferret_message",
                          arguments=dict(to="supervisor", text="report"))
            self.assertTrue(Mailbox(project).dispatch(row["id"], params)["success"])
        self.assertEqual(call("list", "first")["chats"][0]["id"], ids[0])
        self.assertEqual(len(call("list", "second")["chats"]), 1)
        self.assertEqual(len(call("list", "", scope="teams")["teams"]), 3)
        self.assertEqual(len(call("list", "", scope="project")["chats"]), 3)
        self.assertEqual(call("list", "", team="legacy")["chats"][0]["id"], ids[2])
        self.assertEqual(call("list", "", team=a)["chats"][0]["id"], ids[0])
        note, = call("messages", "second")["messages"]
        self.assertEqual(note["sender"], ids[1])
        with self.assertRaises(ValueError):
            Mailbox(project).send(ids[0], ids[1], "wrong group")

    def test_retired_agy_cannot_call_tools(self):
        for name in ("agy", "Antigravity CLI"):
            server = Server(io.StringIO(), cwd=self.root)
            self.addCleanup(server.close)
            server.receive(dict(id=1, jsonrpc="2.0", method="initialize", params=dict(clientInfo=dict(name=name))))
            self.assertEqual(server.list_tools(), [])
            with self.assertRaisesRegex(ValueError, "仅支持 Codex"):
                server.execute_tool(dict(name="codex_create", arguments={}), [])

    def test_boundaries(self):
        roots = [{"uri": self.root.as_uri()}]
        self.assertEqual(project_path(roots, "/", None), self.root)
        with self.assertRaises(ValueError):
            project_path(roots, "/", str(self.codex))
        with self.assertRaises(ValueError):
            project_path([], "/", str(self.root))
        for args in [dict(count=9), dict(count=True), dict(access="invalid"), dict(foo=1)]:
            with self.assertRaises(ValueError):
                arguments("codex_create", args)
        path = self.home / ".gemini/config/projects"
        path.mkdir(parents=True)
        (path / "one.json").write_text(json.dumps(dict(projectResources=dict(
            resources=[dict(folderUri=self.root.as_uri())]))))
        with self.assertRaises(ValueError):
            project_path([], "/", str(self.root))

    def test_no_cross_project_or_spoofing(self):
        project = Project(self.root)
        tid = str(uuid.uuid4())
        project.save(dict(id=tid, project=str(self.root), state="ready"))
        with self.assertRaises(ValueError):
            Project(self.codex).load(tid)
        with project.acquire(tid), self.assertRaises(ValueError):
            project.acquire(tid)
        mail = Mailbox(project)
        self.assertFalse(mail.dispatch(tid, dict(threadId="other", tool="ferret_message",
                         arguments=dict(to="agy", text="forged")))["success"])
        self.assertFalse(mail.inbox("agy")["messages"])

    def test_budget_shared_between_windows(self):
        project = Project(self.root)
        with patch("codex_mcp.mail.time.time", return_value=1000) as clock:
            for i in range(6):
                self.assertIsNone(Mailbox(project).reserve(str(i)))
            self.assertEqual(Mailbox(project).reserve("0"), "cooldown")
            clock.return_value += 60
            self.assertEqual(Mailbox(project).reserve("0"), "project_limit")
            clock.return_value += 540
            self.assertIsNone(Mailbox(project).reserve("0"))

    def test_auto_reply_cannot_chain(self):
        project = Project(self.root)
        jobs = Jobs()
        ids = [str(uuid.uuid4()) for _ in range(4)]
        for tid in ids:
            project.save(dict(id=tid, project=str(self.root), state="completed",
                              access="workspace-write", answer="previous", turn="original"))
        runs = []
        replies = []

        def run(client, row, prompt, stop, started):
            runs.append(row["access"])
            response = client.peer(dict(threadId=row["id"], tool="ferret_message",
                                        arguments=dict(to=ids[0], text="reply", wake=True)))
            replies.append(json.loads(response["contentItems"][0]["text"])["wakeStatus"])
            return "completed", "auto"

        with patch.object(Client, "__enter__", lambda client: client), patch.object(Client, "__exit__"), \
                patch.object(Client, "run", run):
            mail = jobs.mailbox(project)
            self.assertFalse(mail.send(ids[0], ids[1], "FYI", wake=False)["wakesRecipient"])
            with project.acquire(ids[1]):
                self.assertFalse(mail.send(ids[0], ids[1], "busy")["wakesRecipient"])
            for dest in ids[1:3]:
                self.assertTrue(mail.send(ids[0], dest, "review")["wakesRecipient"])
            self.assertEqual(mail.send(ids[0], ids[3], "limit")["wakeStatus"], "turn_limit")
            jobs.close()
        self.assertEqual(runs, ["read-only"] * 2)
        self.assertEqual(replies, ["auto_reply"] * 2)
        self.assertEqual(project.load(ids[1])["access"], "workspace-write")
        self.assertEqual(project.load(ids[1])["lastTask"]["answer"], "previous")
        self.assertNotIn("lastTask", project.list()[0])
        self.assertEqual(len(mail.inbox(ids[0])["messages"]), 2)
        self.assertEqual(mail.inbox("agy")["messages"], [])

    def test_desktop_reveal_after_release(self):
        project = Project(self.root)
        tid = str(uuid.uuid4())
        project.save(dict(id=tid, project=str(self.root), state="ready", access="read-only"))
        events = []

        def reveal(thread):
            events.append(("open", thread))
            return "requested"

        def exit_client(*args):
            events.append("released")

        with patch.object(Client, "__enter__", lambda client: client), patch.object(Client, "__exit__", exit_client), \
                patch.object(Client, "run", return_value=("completed", "ok")), \
                patch("codex_mcp.pool.reveal", reveal):
            for flag in (None, None, True, False):
                jobs = Jobs()
                jobs.send(project, tid, "test", show_desktop=flag)
                with jobs.lock:
                    workers = list(jobs.active.values())
                for _, worker in workers:
                    worker.join(3)
                jobs.close()
        self.assertEqual(events, ["released", "released", "released", ("open", tid), "released"])

    def test_codex_stdio_round_trip(self):
        try:
            executable()
        except ValueError:
            self.skipTest("Codex not installed")
        service = ThreadingHTTPServer(("127.0.0.1", 0), Provider)
        service.saw_tools = False
        service.saw_board = False
        service.board_note = None
        service.recipient = None
        threading.Thread(target=service.serve_forever, daemon=True).start()
        self.addCleanup(service.server_close)
        self.addCleanup(service.shutdown)
        # Keep first-run project registration from changing the warm client fingerprint.
        (self.root / ".git").mkdir()
        (self.codex / "config.toml").write_text(
            'model_provider="local_fixture"\n[model_providers.local_fixture]\nname="Local Test"\n'
            f'base_url="http://127.0.0.1:{service.server_port}/v1"\n'
            'wire_api="responses"\nrequest_max_retries=0\nstream_max_retries=0\n'
            f'[projects.{json.dumps(str(self.root))}]\ntrust_level="trusted"\n')
        proc = subprocess.Popen([sys.executable, "-B", str(SCRIPTS / "codex_mcp/server.py")],
                                stdin=-1, stdout=-1, text=True, cwd=self.root)

        def rpc(method, params):
            proc.stdin.write(json.dumps(dict(jsonrpc="2.0", id=str(uuid.uuid4()), method=method, params=params))+"\n")
            proc.stdin.flush()
            reply = json.loads(proc.stdout.readline())
            self.assertNotIn("error", reply)
            return reply["result"]

        def tool(key, **kwargs):
            result = rpc("tools/call", dict(name="codex_"+key, arguments=kwargs))
            self.assertFalse(result["isError"], result)
            return json.loads(result["content"][0]["text"])

        try:
            self.assertEqual(rpc("initialize", {})["serverInfo"]["name"], "ferret-helpers")
            self.assertIn("codex_board", {t["name"] for t in rpc("tools/list", {})["tools"]})
            model = tool("models")["models"][0]
            a, b = tool("create", count=2, access="danger-full-access", model=model["model"], effort=model["effort"])["created"]
            self.assertEqual(len(tool("list")["chats"]), 2)
            self.assertEqual(a["state"], "ready")
            self.assertEqual(a["access"], "danger-full-access")
            for source, dest in [(a, b), (b, a)]:
                service.recipient = dest["id"]
                tool("send", id=source["id"], prompt="Send your peer a test greeting.")
                status = tool("status", id=source["id"], wait_seconds=15)
                self.assertEqual(status["answer"], "fixture complete", status)
                # A starts warm. B was last woken read-only and must reopen for full access.
                self.assertEqual(status["reused"], source["id"] == a["id"], status)
                note, = tool("messages", recipient=dest["id"])["messages"]
                self.assertEqual((note["sender"], note["body"]), (source["id"], "hello"))
                woke = tool("status", id=dest["id"], wait_seconds=15)
                self.assertEqual(woke["wakeSeq"], note["seq"])
                self.assertFalse(woke["reused"], woke)
                self.assertEqual(woke["answer"], "fixture complete", woke)
            self.assertEqual(tool("messages")["messages"], [])
            self.assertEqual(len(tool("messages", recipient="all")["messages"]), 2)
            self.assertEqual(tool("status", id=a["id"], last_task=True)["answer"], "fixture complete")
            self.assertEqual(tool("message", to=a["id"], text="FYI", wake=False)["wakeStatus"], "silent")
            self.assertEqual(tool("message", to=a["id"], text="again")["wakeStatus"], "cooldown")
            self.assertTrue(service.saw_tools)
            self.assertTrue(service.saw_board)
            service.board_note = "检查完毕"
            group = tool("create", team="new", prompt="one step")
            c, = group["created"]
            self.assertEqual(c["access"], "read-only")
            self.assertEqual(len(tool("list")["chats"]), 2)
            self.assertEqual(tool("list", team=group["team"])["chats"][0]["id"], c["id"])
            self.assertEqual(c["state"], "starting")
            self.assertTrue(tool("status", id=c["id"], wait_seconds=15)["reused"])
            note, = tool("board", team=group["team"])["notes"]
            self.assertEqual((note["sender"], note["text"]), (c["id"], "检查完毕"))
            self.assertEqual(tool("board")["notes"], [])
            self.assertEqual(tool("release", id=c["id"])["desktopStatus"], "silent")
            for profile, reused in [("lean", False), ("lean", True), ("full", False)]:
                tool("send", id=c["id"], profile=profile, prompt="next")
                result = tool("status", id=c["id"], wait_seconds=15)
                self.assertEqual(result["state"], "completed", result)
                self.assertEqual(result["reused"], reused)
            with Client(self.root) as client:
                visible = {row["id"] for row in client.rpc("thread/list", limit=10)["data"]}
                self.assertTrue({a["id"], b["id"]}.issubset(visible))
                tool("release", id=c["id"])
                client.rpc("thread/archive", threadId=c["id"])
                self.assertEqual(tool("list", team=group["team"])["chats"], [])
                self.assertEqual(len(tool("list", scope="project")["chats"]), 2)
        finally:
            proc.stdin.close()
            proc.wait(timeout=10)
            proc.stdout.close()
