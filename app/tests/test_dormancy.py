"""Private sockets, real supervising processes and simulated Herdr snapshots."""
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import uuid

from scripts.codex_switch import dormancy as d, sessions, agent_history as history, mcode_session

ROOT = Path(__file__).resolve().parents[2]
MOCK = """#!/usr/bin/python3
from pathlib import Path
import os, sys, json, time, subprocess
agent=Path(sys.argv[0]).name
if agent=="agy":
    lock=open(os.environ["LOCK"],"a")
if agent=="mcode" and "--session" not in sys.argv:
    time.sleep(.2)
    subprocess.run([sys.executable,"-I","-B",os.environ["HOOK"]],input=json.dumps(
       dict(cwd=os.getcwd(),session_id=os.environ["SID"],hook_event_name="SessionStart")),text=True)
if agent=="codex":
    subprocess.run([sys.executable,"-B",os.environ["FERRET_CODEX_REGISTER_CLI"],"sessions","register",
        "--instance",os.environ["FERRET_CODEX_INSTANCE_ID"],"--session",os.environ["SID"]],stdout=-3)
with open("calls","a") as f:
    print(json.dumps([os.getpid(),sys.argv[1:]]),file=f)
if Path("fail").exists():
    sys.exit(1)
while True:time.sleep(.05)
"""


class SleepTest(unittest.TestCase):
    def setUp(self):
        box = tempfile.TemporaryDirectory(dir="/private/tmp" if sys.platform == "darwin" else None)
        self.addCleanup(box.cleanup)
        self.home = Path(box.name).resolve()
        env = patch.dict(os.environ, dict(HOME=str(self.home), PATH=str(self.home)+":/usr/bin:/bin",
            HC_TERMINAL_ID="t42", HOOK=mcode_session.__file__, CODEX_HOME=str(self.home/".codex")),
            clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.term = dict(address="t42", state="live", created_ms=42, turn=2, reported=True,
                         status_ms=2, status=dict(app="codex", state="idle"), foreground={"pid": 23})
        self.sid = str(uuid.uuid4())

    def mini(self):
        self.sid = "mvs_" + uuid.uuid4().hex
        root = self.home/".minimax/v2"
        (root/"sqlite").mkdir(parents=True)
        path = root/"sessions/one"
        path.mkdir(parents=True)
        (path/"manifest.json").write_text(json.dumps(dict(sessionId=self.sid)))
        db = sqlite3.connect(root/"sqlite/runtime-state.sqlite")
        db.executescript("""CREATE TABLE local_runtime_sessions(session_id,title,status,
            archived,workspace_dir,history_relative_dir);
            CREATE TABLE local_runtime_background_tasks(owner_session_id,ended_at_ms,is_deleted);
            CREATE TABLE local_runtime_queue_items(session_id,status);""")
        db.execute("INSERT INTO local_runtime_sessions VALUES(?, 'Example','idle',0,?,'one')",
                   (self.sid,str(self.home)))
        db.commit()
        db.close()

    def start(self, agent):
        if agent == "mcode":
            self.mini()
        elif agent == "agy":
            root = self.home/".gemini/antigravity-cli"
            for name in ("conversations","presence"):
                (root/name).mkdir(parents=True)
            (root/"conversations"/(self.sid+".db")).write_bytes(b"db")
            os.environ["LOCK"] = str(root/"presence"/(self.sid+".lock"))
        else:
            root = self.home/".codex/sessions/2026/12/01"
            root.mkdir(parents=True)
            (root/("rollout-"+self.sid+".jsonl")).write_text("{}")
        os.environ["SID"] = self.sid
        f = self.home/agent
        f.write_text(MOCK)
        f.chmod(0o700)
        self.term["status"]["app"] = "antigravity" if agent=="agy" else agent
        p = subprocess.Popen([sys.executable, "-I", "-B", str(ROOT/"scripts/codex_switch/agent_launcher.py"),
                              agent, "--model", "example"], cwd=self.home, stdin=subprocess.DEVNULL)
        self.addCleanup(self.stop, p)
        self.term["foreground"]["pid"] = p.pid
        self.term["foreground"]["name"] = "Python"
        self.calls = self.home/"calls"
        for _ in range(100):
            if self.calls.exists() and self.calls.stat().st_size:
                break
            self.assertIsNone(p.poll())
            time.sleep(.05)
        self.assertTrue(self.calls.exists())
        self.first = json.loads(self.calls.read_text().splitlines()[0])[0]

    def stop(self, p):
        if p.poll() is None:
            p.terminate()
            p.wait(timeout=5)

    def cycle(self, agent, flag, failure=False):
        self.start(agent)
        display = {"codex":"› Ask Codex to do anything\n GPT-6 high", "agy":"────\n>\n────\n? for shortcuts",
                   "mcode":"────\n› Ask Mcode to do anything\n────\n◇ Example │ Auto"}[agent]
        screen = dict(how="screen",complete=True,text=display)
        with patch.object(d,"listing",return_value=[self.term]), patch.object(d,"background"), \
             patch.object(d.sessions,"_rpc",return_value=screen):
            self.assertFalse(d.scan()["t42"]["sleeping"])
            self.assertFalse(d.main(["sleep","t42","44"])["ok"])
            self.assertTrue(d.main(["check","t42","42"])["ok"])
            screen["text"] = display.replace("› Ask","› draft Ask").replace(">","> draft")
            self.assertFalse(d.main(["auto","t42","42"])["ok"])
            screen["text"] = display
            result = d.main(["auto","t42","42"])
            self.assertTrue(result["ok"],result)
            self.assertTrue(d.scan()["t42"]["sleeping"])
            with self.assertRaises(ProcessLookupError):
                os.kill(self.first,0)
            if agent=="codex":
                self.assertEqual(sessions.discover_sessions(lambda _: [self.term])["sessions"],[])
                self.assertFalse(sessions.control_launchers([d.records()[0]["instanceId"]],"resume")["ok"])
            if failure:
                (self.home/"fail").touch()
                self.assertFalse(d.main(["wake","t42","42"])["ok"])
                self.assertTrue(d.scan()["t42"]["sleeping"])
                (self.home/"fail").unlink()
            result = d.main(["wake","t42","42"])
            self.assertTrue(result["ok"],result)
            self.assertFalse(d.scan()["t42"]["sleeping"])
            pid, args = json.loads(self.calls.read_text().splitlines()[-1])
            self.assertNotEqual(self.first,pid)
            self.assertEqual(args[-4:],["--model","example",flag,self.sid])
            self.assertFalse(d.main(["wake","t42","42"])["ok"])

    def test_codex(self):
        self.cycle("codex","resume",True)

    def test_agy(self):
        self.cycle("agy","--conversation")

    def test_mcode(self):
        self.cycle("mcode","--session",True)

    def test_guards(self):
        row = dict(herdrAddress="t42", sessionId=self.sid, launcherPid=23, childPid=24, state="running",
                   codexHome=str(self.home/".codex"))
        with patch.object(d,"listing",return_value=[self.term]) as listing:
            for state in ("working","blocked","unknown","error"):
                self.term["status"]["state"] = state
                with self.assertRaises(d.Refused):
                    d.verify_foreground("t42",42,row,True)
            self.term["status"]["state"] = "idle"
            self.term["status_ms"] = time.time()*1000
            with self.assertRaises(d.Refused):
                d.verify_foreground("t42",42,row,True)
            listing.return_value.append(dict(parent="t42",state="live"))
            with self.assertRaises(d.Refused):
                d.verify_foreground("t42",42,row,False)
        with patch.object(subprocess,"check_output",return_value="24 23 codex\n25 24 /bin/zsh"):
            with self.assertRaises(d.Refused):
                d.tools_only(24)
        self.assertIsNone(history.resume_args("agy",["--prompt","private"],self.sid))
        prompt = "────\n›  Ask Mcode to do anything\n────\n◇ Example │ Auto"
        self.assertTrue(history.empty("mcode", prompt, "Example"))
        self.assertFalse(history.empty("mcode", prompt.replace("Ask", "draft Ask"), "Example"))
        self.assertFalse(history.empty("mcode","────\n› Ask Mcode to do anything\n────\n◇ Different │","Example"))

    def test_hook_install(self):
        script = Path(mcode_session.__file__)
        root = self.home/".minimax"
        self.assertTrue(mcode_session.install(root,script))
        self.assertFalse(mcode_session.install(root,script))
        path = root/"hooks.json"
        path.write_text('{"enabled":false}')
        with self.assertRaises(ValueError):
            mcode_session.install(root,script)
        self.assertEqual(path.read_text(),'{"enabled":false}')
