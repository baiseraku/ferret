"""Exercise native Agent config edits with an isolated home and mirror."""

import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts.remote_mcp.agents import config_io
from scripts.remote_mcp.agents.base import Context
from scripts.remote_mcp.agents.formats.toml_config import TomlMCP
from scripts.remote_mcp.agents.registry import adapters


class AgentAdapterTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="ferret-agent-adapters-")
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name).resolve()
        self.mirror = self.home / "mirror with spaces"
        self.mirror.mkdir()
        scripts = Path(__file__).absolute().parents[2] / "scripts"
        self.context = Context(self.home, {}, scripts / "remote_mcp/server.py",
                               scripts / "remote_plugin/hooks/hook_guard.py")
        self.adapters = adapters(self.context)

    def write(self, root, path, data):
        destination = root / path
        destination.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(data, dict):
            destination.write_text(json.dumps(data), encoding="utf-8")
        else:
            destination.write_text(data, encoding="utf-8")
        return destination

    def change(self, agent, scope, enabled):
        transaction = config_io.Transaction()
        root = self.mirror if scope == "project" else self.home
        self.adapters[agent].revise(transaction, scope, root, enabled)
        return transaction.commit()

    def test_supported_scopes_round_trip_without_duplicates(self):
        for agent, adapter in self.adapters.items():
            for scope in adapter.supported_scopes():
                with self.subTest(agent=agent, scope=scope):
                    self.assertTrue(self.change(agent, scope, True))
                    mcp, hook, mirrors = adapter.status([self.mirror])
                    self.assertTrue(mcp[scope])
                    self.assertEqual(hook[scope], agent != "dsh")
                    self.assertEqual(mirrors, int(scope == "project"))
                    self.assertFalse(self.change(agent, scope, True))
                    self.assertTrue(self.change(agent, scope, False))
                    self.assertFalse(self.change(agent, scope, False))
                    self.assertFalse(adapter.status([self.mirror])[0][scope])

    def test_antigravity_old_named_hook_is_replaced_in_its_original_file(self):
        adapter = self.adapters["antigravity"]
        command = adapter.hook_command().replace("python3 -u ", "python3 ", 1)
        handler = {"type": "command", "command": command, "timeout": 10}
        old = {"SessionStart": [handler], "PreToolUse": [
            {"matcher": "run_command|write_file|edit_file", "hooks": [handler]},
        ]}
        target = self.write(self.mirror, ".agents/hooks.json",
                            {"ferret-remote-guard": old, "local-check": {"enabled": False}})
        self.assertTrue(self.change("antigravity", "project", True))
        after = json.loads(target.read_text())
        self.assertEqual(after["local-check"], {"enabled": False})
        hook = after["ferret-remote-guard"]["SessionStart"][0]["command"]
        self.assertEqual(hook, adapter.hook_command())
        self.assertEqual(after["ferret-remote-guard"]["PreToolUse"][0]["matcher"], "write_file|edit_file")
        self.assertFalse((self.mirror / ".agents/plugins").exists())

    def test_foreign_same_name_and_mixed_transaction_are_preserved(self):
        filepath = self.write(self.mirror, ".agents/hooks.json",
                              {"ferret-remote-guard": {"SessionStart": [{"command": "user"}]}})
        original = filepath.read_bytes()
        with self.assertRaisesRegex(config_io.AgentError, "同名"):
            self.change("antigravity", "project", True)
        self.assertEqual(filepath.read_bytes(), original)
        self.assertFalse((self.mirror / ".agents/mcp_config.json").exists())

    def test_codex_keeps_comments_multiline_strings_and_user_inline_hooks(self):
        original = (
            '# user preferences\nmodel = "local"\nfoo = """"""\n'
            'bar = """\n[mcp_servers.ferret-remote]\nnot_a_table\n"""\n'
            '[mcp_servers.example]\ncommand = "sample" # do not erase\n'
            'args = [\n  "first", # note\n  "last",\n]\n'
            '[hooks]\n[[hooks.SessionStart]]\n'
            'hooks = [{type = "command", command = "user-command"}]\n'
        )
        cfg = self.write(self.mirror, ".codex/config.toml", original)
        cfg.chmod(0o640)
        self.assertTrue(self.change("codex", "project", True))
        self.assertTrue(cfg.read_text().startswith(original))
        self.assertEqual(cfg.stat().st_mode & 0o777, 0o640)
        self.assertTrue(self.change("codex", "project", False))
        self.assertEqual(cfg.read_text().rstrip(), original.rstrip())

    def test_legacy_toml_reader_handles_enabled_and_environment(self):
        cfg = self.write(self.mirror, ".codex/config.toml", (
            '[mcp_servers."ferret-remote"] # Keep name comment\n'
            'command = "/usr/bin/python3"\n'
            'args = [\n  "/tmp/server.py", # Keep args comment\n]\n'
            'env = { DO_NOT_TRACK = "1" }\nenabled = false\n'
        ))
        expected = {"command": "/usr/bin/python3", "args": ["/tmp/server.py"],
                    "env": {"DO_NOT_TRACK": "1"}, "enabled": False}
        transaction = config_io.Transaction()
        TomlMCP(cfg, {}, lambda item: item == expected).revise(transaction, False)
        self.assertTrue(transaction.commit())
        self.assertEqual(cfg.read_text(), "# Keep name comment\n# Keep args comment\n")

    def test_codex_preserves_tool_approval_subtables_and_rejects_other_subtables(self):
        self.assertTrue(self.change("codex", "project", True))
        cfg = self.mirror / ".codex/config.toml"
        approval = (
            '\n[mcp_servers.ferret-remote.tools.remote_exec]\n'
            'approval_mode = "approve"\n\n'
            '[mcp_servers.ferret-remote.tools.remote_write]\n'
            'approval_mode = "approve"\n'
        )
        cfg.write_text(cfg.read_text() + approval)
        before = cfg.read_text()
        self.assertFalse(self.change("codex", "project", True))
        self.assertEqual(cfg.read_text(), before)
        mcp, _, mirrors = self.adapters["codex"].status([self.mirror])
        self.assertTrue(mcp["project"])
        self.assertEqual(mirrors, 1)
        # Updating command/args preserves user tool approval subtables as valid TOML.
        transaction = config_io.Transaction()
        updated = {"command": "/usr/bin/python3", "args": ["-u", "/tmp/new-server.py"]}
        TomlMCP(cfg, updated, lambda _: True).revise(transaction, True)
        self.assertTrue(transaction.commit())
        self.assertIn('[mcp_servers.ferret-remote.tools.remote_exec]', cfg.read_text())
        self.assertIn('/tmp/new-server.py', cfg.read_text())
        # Disabling removes owned server and its tool approval subtables cleanly.
        transaction = config_io.Transaction()
        TomlMCP(cfg, updated, lambda item: item == updated).revise(transaction, False)
        self.assertTrue(transaction.commit())
        self.assertNotIn("ferret-remote", cfg.read_text())
        # Non-tools subtables still fail closed as CONFLICT.
        cfg.write_text('[mcp_servers.ferret-remote]\ncommand = "/usr/bin/python3"\n'
                       '[mcp_servers.ferret-remote.env]\nFOO = "1"\n')
        with self.assertRaises(config_io.AgentError) as failure:
            self.change("codex", "project", True)
        self.assertEqual(failure.exception.code, "CONFLICT")

    def test_dsh_preserves_yaml_tags_and_statements(self):
        original = "# Keep this\n- id: standard\n  config: !env DSH_FIXTURE\n"
        cfg = self.write(self.home, ".dsh/cordis.patch.yml", original)
        self.assertTrue(self.change("dsh", "global", True))
        self.assertTrue(cfg.read_text().startswith(original + "- insert:\n"))
        self.assertTrue(self.change("dsh", "global", False))
        self.assertEqual(cfg.read_text(), original)
        with self.assertRaises(config_io.AgentError) as failure:
            self.change("dsh", "project", True)
        self.assertEqual(failure.exception.code, "UNSUPPORTED_SCOPE")

    def test_minimax_global_flag_respects_existing_user_hooks(self):
        cfg = self.home / ".minimax/hooks.json"
        self.assertTrue(self.change("minimax", "global", True))
        self.assertIs(json.loads(cfg.read_text())["enabled"], True)
        cfg.write_text('{"hooks":{"SessionStart":[{"hooks":[{"type":"command","command":"user"}]}]}}')
        original = cfg.read_bytes()
        with self.assertRaises(config_io.AgentError) as failure:
            self.change("minimax", "global", True)
        self.assertEqual(failure.exception.code, "HOOK_DISABLED")
        self.assertEqual(cfg.read_bytes(), original)

    def test_zcode_preserves_compatible_mcp_and_native_hook_storage(self):
        self.assertTrue(self.change("zcode", "project", True))
        native_path = self.mirror / ".zcode/config.json"
        self.assertIn("ferret-remote", json.loads(native_path.read_text())["mcp"]["servers"])
        compat = self.write(self.mirror, ".agents/mcp.json",
                            {"mcpServers": {"other": {"command": "keep"}}})
        self.assertTrue(self.change("zcode", "project", True))
        edited = json.loads(compat.read_text())["mcpServers"]
        self.assertEqual(edited["other"], {"command": "keep"})
        self.assertIn("ferret-remote", edited)
        native = json.loads(native_path.read_text())
        self.assertNotIn("ferret-remote", native["mcp"]["servers"])
        handler = native["hooks"]["events"]["SessionStart"][0]["hooks"][0]
        self.assertEqual(handler["type"], "process")
        self.assertEqual(handler["args"][-2:], ["--client", "zcode"])
        self.assertTrue(self.change("zcode", "project", False))
        self.assertEqual(json.loads(compat.read_text()), {"mcpServers": {"other": {"command": "keep"}}})

    def test_rejects_symbolic_link_file_and_parent(self):
        other = self.write(self.home, "outside.json", {"untouched": True})
        original = other.read_bytes()
        folder = self.mirror / ".agents"
        folder.mkdir()
        file = folder / "mcp_config.json"
        file.symlink_to(other)
        with self.assertRaises(config_io.AgentError) as failure:
            self.change("antigravity", "project", True)
        self.assertEqual(failure.exception.code, "UNSAFE_PATH")
        self.assertEqual(other.read_bytes(), original)
        file.unlink()
        folder.rmdir()
        folder.symlink_to(self.home, target_is_directory=True)
        with self.assertRaises(config_io.AgentError):
            self.change("antigravity", "project", True)
        self.assertFalse((self.home / "mcp_config.json").exists())

    def test_change_detection_and_rollback_never_overwrite_user_edits(self):
        first = self.write(self.home, "first.json", {"a": True})
        second = self.write(self.home, "second.json", {"b": True})
        transaction = config_io.Transaction()
        transaction.write(first, b"{}")
        os.chmod(first, 0o640)
        with self.assertRaises(config_io.AgentError) as failure:
            transaction.commit()
        self.assertEqual(failure.exception.code, "CONCURRENT_CHANGE")
        originals = first.read_bytes(), second.read_bytes()
        transaction = config_io.Transaction()
        transaction.write(first, b"{}")
        transaction.write(second, b"{}")
        real_replace = config_io._replace

        def replace(before, data, mode=None):
            if before.path == second:
                raise OSError("Synthetic write failure")
            return real_replace(before, data, mode)

        with patch.object(config_io, "_replace", replace), self.assertRaises(config_io.AgentError):
            transaction.commit()
        self.assertEqual((first.read_bytes(), second.read_bytes()), originals)
        self.assertEqual(first.stat().st_mode & 0o777, 0o640)
