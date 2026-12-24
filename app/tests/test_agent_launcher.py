"""Exercise the real supervisor with inert executables and a private home."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from codex_switch import agent_launcher as launcher

SKILL = ROOT / "docs/skills/herdr-helper"
spec = importlib.util.spec_from_file_location("install_herdr", SKILL / "scripts/install.py")
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)


class AgentLaunchTests(unittest.TestCase):
    def test_supervisor(self):
        with tempfile.TemporaryDirectory(dir="/private/tmp" if sys.platform=="darwin" else None) as tmp:
            home = Path(tmp).resolve()
            env = dict(HOME=str(home), PATH=tmp + ":/usr/bin:/bin",
                       HC_TERMINAL_ID="t42", FERRET_CODEX_INSTANCE_ID="external")
            for agent in ("agy", "mcode"):
                binary = home / agent
                binary.write_text("""#!/usr/bin/python3
import json, os, sys
print(json.dumps([os.getcwd(), sys.argv[1:], os.getenv("FERRET_CODEX_INSTANCE_ID")]), flush=True)
input()
sys.exit(13)
""")
                binary.chmod(0o700)
                args = ["--model", "two words", "literal;$HOME"]
                with patch.dict(os.environ, env, clear=True), subprocess.Popen(
                        [sys.executable, "-I", "-B", launcher.__file__, agent, *args],
                        cwd=home, stdin=-1, stdout=-1, text=True, env=env) as proc:
                    try:
                        self.assertEqual(json.loads(proc.stdout.readline()), [str(home), args, None])
                        self.assertTrue(launcher.registered(agent, "t42", proc.pid))
                        self.assertFalse(launcher.registered(agent, "t42", os.getpid()))
                        self.assertFalse(launcher.registered(agent, "t99", proc.pid))
                        self.assertFalse(launcher.registered("codex", "t42", proc.pid))
                        self.assertNotIn("literal", launcher.registry().read_text())
                    finally:
                        proc.communicate("\n", timeout=5)
                    self.assertEqual(proc.returncode, 13)
                    self.assertEqual(json.loads(launcher.registry().read_text()), {})

    def test_sandboxed_herdr_snapshot(self):
        record = dict(agent="agy", state="running", herdrAddress="t42", launcherPid=421, childPid=422)
        with patch.object(launcher, "registry"), patch.object(launcher.sessions, "_load", return_value={"a": record}):
            with patch.object(os, "kill", side_effect=PermissionError):
                self.assertTrue(launcher.registered("agy", "t42", 421))
                self.assertFalse(launcher.registered("agy", "t42", 423))
                self.assertFalse(launcher.registered("agy", "t43", 421))
                record["helperOptions"] = dict(require_mcp=["ferret-remote"], mcp_scope="one")
                self.assertFalse(launcher.registered("agy", "t42", 421, {}))
                other = dict(record["helperOptions"], mcp_scope="two")
                self.assertFalse(launcher.registered("agy", "t42", 421, other))
                self.assertTrue(launcher.registered("agy", "t42", 421, record["helperOptions"]))
            with patch.object(os, "kill", side_effect=ProcessLookupError):
                self.assertFalse(launcher.registered("agy", "t42", 421))

    def test_template_options(self):
        for agent, settings, args in (
            ("agy", dict(model="example", effort="max"), ["--model", "example", "--effort", "max"]),
            ("mcode", dict(model="provider/model-high"), ["--model", "provider/model-high"]),
        ):
            row = dict(address="t42", template=agent, labels={"ferret."+k: v for k,v in settings.items()})
            with patch.dict(os.environ, HC_TERMINAL_ID="t42"), patch.object(launcher.sessions, "_hc", return_value=row), \
                    patch.object(launcher, "supervise") as supervise:
                launcher.main([agent, "--herdr-template"])
                supervise.assert_called_once_with(agent, args, settings)

    def test_dispatch(self):
        with patch.object(launcher, "Launcher") as codex:
            launcher.main(["codex", "--model", "example"])
            codex.return_value.run.assert_called_once_with(["--model", "example"])
            with self.assertRaises(SystemExit):
                launcher.main(["unknown"])

    def test_herdr_setup(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            menu = home / ".config/herdr-app/programs.json"
            menu.parent.mkdir(parents=True)
            menu.write_text('{"programs":{"other":{"run":["other"]},"mcode":{"name":"custom"}}}')
            with patch.object(Path, "is_file", return_value=True):
                self.assertEqual(installer.install(home), 4)
                self.assertEqual(installer.install(home), 0)
            programs = json.loads(menu.read_text())["programs"]
            self.assertEqual(programs["other"]["run"], ["other"])
            self.assertEqual(programs["mcode"]["name"], "custom")
            for key, agent in installer.PROGRAMS.items():
                template = home / ".config/herdr-core/templates" / (agent + ".md")
                self.assertIn("command: " + " ".join(programs[key]["run"]), template.read_text())
