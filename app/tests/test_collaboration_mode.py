"""Exercise collaboration configuration with disposable homes only."""
import json
import os
from pathlib import Path
import sys
import subprocess
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from codex_mcp import herdr
from codex_mcp.client import Client
from remote_mcp.agents import config_io
from remote_mcp.agents.collaboration import switch
from remote_mcp.agents.manager import Manager


class CollaborationMode(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=ROOT / ".cache")
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.toml = self.home / ".codex/config.toml"
        self.toml.parent.mkdir()
        self.original = '[mcp_servers.other]\ncommand = "local"\n'
        self.toml.write_text(self.original)
        self.agy = self.home / ".gemini/config/mcp_config.json"
        self.agy.parent.mkdir(parents=True)
        self.agy.write_text('{"mcpServers":{"custom":{"args":[]}}}')
        self.native = self.home / ".agents/skills/herdr-helper/SKILL.md"
        self.desktop = self.home / ".codex/skills/ferret-helpers/SKILL.md"
        env = patch.dict(os.environ, HOME=str(self.home), CODEX_HOME=str(self.toml.parent))
        env.start()
        self.addCleanup(env.stop)
        exe = patch("codex_mcp.client.executable", return_value="codex")
        exe.start()
        self.addCleanup(exe.stop)
        self.manager = Manager()
        self.manager.adapters["antigravity"].detect = lambda: True

    def test_four_modes(self):
        self.assertEqual(herdr.selected_mode(), "herdr")
        for mode in ("desktop", "native", "herdr", "t3code", "desktop", "herdr"):
            switch(mode, self.manager)
            self.assertEqual(herdr.selected_mode(), mode)
            self.assertEqual(herdr.active(), mode == "herdr")
            self.assertEqual(self.native.exists(), mode == "herdr")
            self.assertEqual(self.desktop.exists(), mode == "desktop")
            self.assertEqual("ferret-helpers" in self.toml.read_text(), mode == "desktop")
            self.assertIn(self.original, self.toml.read_text())
            if mode in ("native", "t3code"):
                exe = [sys.executable, "-B", ROOT / "scripts/codex_mcp/dashboard.py"]
                result = json.loads(subprocess.check_output(exe, input=b"{}"))
                self.assertEqual(result["mode"], mode)
                self.assertEqual(result["groups"], [])
                self.assertNotEqual(subprocess.run(exe, input=b'{"autoKeep":true}', capture_output=True).returncode, 0)
        before = self.manager.config_path.read_bytes()
        with self.assertRaises(ValueError):
            switch("unknown", self.manager)
        self.assertEqual(before, self.manager.config_path.read_bytes())

    def test_stop_after_commit_only(self):
        calls = []
        def stop():
            calls.append(herdr.selected_mode())
            return "unconfirmed"
        self.assertEqual(switch("desktop", self.manager, stop_core=stop)["coreStop"], "unconfirmed")
        with patch.object(config_io.Transaction, "commit", side_effect=ValueError):
            with self.assertRaises(ValueError):
                switch("native", self.manager, stop_core=stop)
        self.assertEqual(calls, ["desktop"])

    def test_old_mode(self):
        switch("desktop", self.manager)
        cfg = json.loads(self.manager.config_path.read_text())
        del cfg["collaborationMode"]
        self.manager.config_path.write_text(json.dumps(cfg))
        self.assertEqual(herdr.selected_mode(), "desktop")

    def test_round_trip(self):
        link = self.agy.parent / "skills/herdr-helper"
        link.parent.mkdir()
        link.symlink_to(self.native.parent)
        switch("herdr", self.manager)
        self.assertTrue(herdr.active() and link.is_symlink() and self.native.is_file())
        self.assertTrue((link / "scripts/launch.py").is_file())
        switch("desktop", self.manager)
        self.assertFalse(herdr.active() or self.native.exists())
        self.assertTrue(self.desktop.is_file())
        self.assertFalse((link.parent / "ferret-helpers/SKILL.md").exists())
        self.assertNotIn("ferret-helpers", json.loads(self.agy.read_text())["mcpServers"])
        self.assertTrue(self.toml.read_text().startswith(self.original))
        switch("desktop", self.manager)
        self.assertEqual(self.toml.read_text().count("[mcp_servers.ferret-helpers]"), 1)
        switch("herdr", self.manager)
        self.assertTrue(herdr.active() and self.native.exists() and link.is_symlink())
        self.assertFalse(self.desktop.exists())
        self.assertEqual(self.toml.read_text().strip(), self.original.strip())
        self.assertEqual(json.loads(self.agy.read_text())["mcpServers"], {"custom": {"args": []}})

    def test_retire_agy(self):
        entry = {"command": "/usr/bin/python3", "args": ["-u", str(ROOT / "scripts/codex_mcp/server.py")]}
        self.agy.write_text(json.dumps({"mcpServers": {"ferret-helpers": entry, "ferret-codex": entry,
                                                       "other": {"command": "mine"}}}))
        for folder in (self.agy.parent, self.home / ".agents"):
            target = folder / "skills/ferret-helpers/SKILL.md"
            target.parent.mkdir(parents=True)
            target.write_bytes((ROOT / "docs/skills/ferret-helpers/SKILL.md").read_bytes())
        switch("desktop", self.manager)
        self.assertEqual(json.loads(self.agy.read_text())["mcpServers"], {"other": {"command": "mine"}})
        self.assertFalse((self.agy.parent / "skills/ferret-helpers/SKILL.md").exists())
        self.assertFalse((self.home / ".agents/skills/ferret-helpers/SKILL.md").exists())
        self.assertTrue(self.desktop.exists())
        self.assertNotIn("antigravity", json.loads(self.manager.config_path.read_text())["agentFeatures"]["codexAgent"])

    def test_custom_legacy_entry_preserved(self):
        custom = self.agy.parent / "skills/ferret-codex/SKILL.md"
        custom.parent.mkdir(parents=True)
        custom.write_text("personal")
        self.agy.write_text('{"mcpServers":{"ferret-helpers":{"command":"custom"}}}')
        switch("herdr", self.manager)
        self.assertEqual(custom.read_text(), "personal")
        self.assertEqual(json.loads(self.agy.read_text())["mcpServers"]["ferret-helpers"]["command"], "custom")

    def test_codex_alone(self):
        self.manager.adapters["antigravity"].detect = lambda: False
        switch("desktop", self.manager)
        self.assertFalse(herdr.active())
        self.assertNotIn("ferret-helpers", self.agy.read_text())
        self.assertIn("ferret-helpers", self.toml.read_text())

    def test_custom_tool_settings(self):
        switch("desktop", self.manager)
        custom = self.toml.read_text() + '\n[mcp_servers.ferret-helpers.tools.codex_send]\nenabled = false\n'
        self.toml.write_text(custom)
        with self.assertRaises(config_io.AgentError):
            switch("herdr", self.manager)
        self.assertFalse(herdr.active())
        self.assertEqual(self.toml.read_text(), custom)
        self.assertTrue(self.desktop.exists())

    def test_custom_skill_conflict(self):
        self.native.parent.mkdir(parents=True)
        self.native.write_text("local changes")
        with self.assertRaises(config_io.AgentError):
            switch("desktop", self.manager)
        self.assertEqual(self.native.read_text(), "local changes")
        self.assertEqual(self.toml.read_text(), self.original)
        self.assertNotIn("ferret-helpers", self.agy.read_text())
        self.assertFalse(self.manager.config_path.exists())

    def test_commit_failure(self):
        original = config_io._replace

        def fail(snapshot, *args):
            if snapshot.path == self.manager.config_path:
                raise OSError()
            return original(snapshot, *args)

        with patch.object(config_io, "_replace", fail), self.assertRaises(config_io.AgentError):
            switch("desktop", self.manager)
        self.assertEqual(self.toml.read_text(), self.original)
        self.assertFalse(self.desktop.exists())
        self.assertNotIn("ferret-helpers", self.agy.read_text())

    def test_no_nested_helpers(self):
        client = Client(self.home)
        cfg = {"mcp_servers": {"ferret-helpers": {}}}
        with patch.object(client, "rpc", return_value={"config": cfg}):
            for profile in ("lean", "full"):
                opts = client.options(None, None, "read-only", profile)
                self.assertFalse(opts["config"]["mcp_servers.ferret-helpers.enabled"])

    def test_migrates_legacy_ferret_templates_and_programs(self):
        legacy = "/Applications/Ferret.app/Contents/Resources/codex_switch/agent_launcher.py"
        expected = str(self.home / ".config/herdr-app/mods/studio/runtime/agent_launcher.py")
        tpl_dir = self.home / ".config/herdr-core/templates"
        tpl_dir.mkdir(parents=True)
        (tpl_dir / "codex.md").write_text(f"---\nname: codex\ncommand: /usr/bin/python3 -I -B {legacy} codex --herdr-template\n---\nold\n")
        custom_tpl = "---\nname: agy\ncommand: /custom/agy\n---\ncustom\n"
        (tpl_dir / "agy.md").write_text(custom_tpl)
        menu = self.home / ".config/herdr-app/programs.json"
        menu.parent.mkdir(parents=True)
        menu.write_text(json.dumps({"programs": {
            "codex": {"icon": "x.svg", "run": ["/usr/bin/python3", "-I", "-B", legacy, "codex"]},
            "other": {"run": ["/custom/tool"]},
        }}))
        switch("herdr", self.manager)
        self.assertIn(expected, (tpl_dir / "codex.md").read_text())
        self.assertNotIn(legacy, (tpl_dir / "codex.md").read_text())
        self.assertEqual((tpl_dir / "agy.md").read_text(), custom_tpl)
        self.assertIn(expected, (tpl_dir / "mcode.md").read_text())
        programs = json.loads(menu.read_text())["programs"]
        self.assertEqual(programs["codex"], {"icon": "x.svg", "run": ["/usr/bin/python3", "-I", "-B", expected, "codex"]})
        self.assertEqual(programs["other"], {"run": ["/custom/tool"]})
