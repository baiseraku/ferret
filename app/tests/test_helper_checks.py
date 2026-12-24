"""Exercise preflight with isolated profiles and no live terminals."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from codex_switch import helper_checks as checks, helper_options


class Checks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        env = patch.dict(os.environ, {"HOME": str(self.root)}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.cwd = self.root / "project"
        self.cwd.mkdir()
        self.config = self.cwd / ".codex/config.toml"
        self.config.parent.mkdir()
        args = ["-u", str(SCRIPTS / "remote_mcp/server.py")]
        self.entry = '[mcp_servers.ferret-remote]\ncommand="/usr/bin/python3"\nargs=' + json.dumps(args) + '\n'
        self.config.write_text(self.entry)

    def test_requirements(self):
        self.assertEqual(checks.requirements([], None), [])
        self.assertEqual(checks.requirements(["ferret-remote"] * 2, True), ["ferret-remote"])
        text = checks.acceptance(["ferret-manage", "ferret-preview"], None, "t1")
        for term in ("ferret_workspaces", "preview_list", "MCP_BLOCKED", "hc send t1"):
            self.assertIn(term, text)

    @patch.object(checks, "probe")
    def test_trust_and_probe_once(self, probe):
        checked = set()
        for _ in range(2):
            self.assertTrue(checks.check("codex", self.cwd, ["ferret-remote"], checked))
        probe.assert_called_once()
        path = self.root / ".codex/config.toml"
        path.parent.mkdir()
        path.write_text(f'[projects."{self.cwd}"]\ntrust_level="untrusted"\n')
        with self.assertRaisesRegex(ValueError, "未受信任"):
            checks.check("codex", self.cwd, ["ferret-remote"], checked)

    @patch.object(checks, "probe")
    def test_bad_config(self, probe):
        for data in ("", self.entry + "enabled=false\n", self.entry.replace("/usr/bin/python3", "custom")):
            self.config.write_text(data)
            with self.assertRaises(ValueError):
                checks.check("codex", self.cwd, ["ferret-remote"])
        probe.assert_not_called()

    @patch.object(checks, "probe")
    def test_restricted_tools(self, probe):
        for field in ('disabled_tools=["remote_info"]', 'enabled_tools=["remote_read"]', 'url="other"'):
            self.config.write_text(self.entry + field + "\n")
            with self.assertRaises(ValueError):
                checks.check("codex", self.cwd, ["ferret-remote"])
        probe.assert_not_called()
        self.config.write_text(self.entry + 'enabled_tools=["remote_info"]\n')
        checks.check("codex", self.cwd, ["ferret-remote"])
        probe.assert_called_once()

    @patch.object(checks, "configured", return_value="global")
    def test_parallel_failure_does_not_cache_success(self, configured):
        import threading
        barrier = threading.Barrier(3, timeout=3)
        checked = set()

        def slow(component):
            barrier.wait()
            if component.name == "ferret-manage":
                raise ValueError("offline")

        with patch.object(checks, "probe", side_effect=slow):
            with self.assertRaisesRegex(ValueError, "offline"):
                checks.check("codex", self.cwd, list(checks.SERVICES), checked)
        self.assertFalse(checked)

    def test_service_error_redacted(self):
        component = checks.Manager().adapters["codex"].component("manage")
        with patch.object(checks.subprocess, "run", side_effect=OSError("secret")):
            with self.assertRaisesRegex(ValueError, "ferret-manage") as result:
                checks.probe(component)
            self.assertNotIn("secret", str(result.exception))

    @patch.object(helper_options, "verify_runtime", create=True)
    def test_template_options_consumes_labels_without_preflight(self, verify):
        for agent in checks.AGENTS:
            labels = {"ferret.mcp": "ferret-manage,ferret-preview", "ferret.scope": "scope"}
            row = dict(template=agent, address="t1", labels=labels)
            with patch("codex_switch.sessions._hc", return_value=row):
                settings = helper_options.template_options(agent, "t1")
            self.assertEqual(settings["require_mcp"], ["ferret-manage", "ferret-preview"])
            self.assertEqual(settings["mcp_scope"], "scope")
        verify.assert_not_called()
