"""Migrate Codex TOML Hook declarations without rewriting user entries."""

import json
import os
import shlex

from test_remote_mcp import MirrorFixture, REPO
from remote_mcp.agents.config_io import AgentError
from remote_mcp.agents.formats.toml_config import inline_guard_command, rewrite_inline_hooks


class LegacyCodexInlineHooksTests(MirrorFixture):
    def setUp(self):
        super().setUp()
        binary = self.home / "bin/codex"
        binary.parent.mkdir()
        binary.write_text("#!/bin/sh\nexit 99\n")
        binary.chmod(0o755)
        os.environ["PATH"] = f"{binary.parent}:{os.environ['PATH']}"
        self.guard = REPO / "scripts/remote_plugin/hooks/hook_guard.py"
        native = shlex.join(["/usr/bin/python3", "-u", str(self.guard), "--client", "codex"])
        self.owned = '{type = "command", command = ' + json.dumps(native) + '}'
        self.user = '{type = "command", command = \'user-tool --inspect "' + str(self.guard) + '"\'}'

    def rewrite(self, source):
        return rewrite_inline_hooks(source.encode(), lambda value: inline_guard_command(value, {str(self.guard)})).decode()

    def test_inline_group_and_user_hooks_survive_cleanup_and_enable(self):
        old_path = self.home / ".config/magpie/library/plugins/ferret-remote-guard/hooks/hook_guard.py"
        legacy_command = shlex.join(["/usr/bin/python3", str(old_path)])
        old = '{type = "command", command = ' + json.dumps(legacy_command) + '}'
        config = self.home / ".codex/config.toml"
        config.parent.mkdir()
        original = (
            f'[hooks]\nSessionStart = [\n  {old}, # old handler comment\n'
            f'  {self.user} # user handler comment\n] # end of event\n'
            f'[[hooks.PreToolUse]]\nmatcher = "Bash"\nhooks = [{self.owned}, {self.user}]\n'
            '[user]\nvalue = "# keep"\n'
        )
        config.write_text(original)
        cli = ("--config", self.config)
        scope = ("--agent", "codex", "--enable", "--scope", "global")
        self.assertEqual(self.cli("agent-apply", *cli, *scope)[0], 1)
        code, preview = self.cli("legacy-magpie-cleanup", *cli, "--dry-run")
        self.assertEqual(code, 0, preview)
        self.assertEqual(config.read_text(), original)
        code, outcome = self.cli("legacy-magpie-cleanup", *cli)
        self.assertEqual(code, 0, outcome)
        cleaned = config.read_text()
        self.assertNotIn(old, cleaned)
        self.assertNotIn(self.owned, cleaned)
        self.assertEqual(cleaned.count(self.user), 2)
        for marker in ("# old handler comment", "# user handler comment", "# end of event", 'value = "# keep"'):
            self.assertIn(marker, cleaned)
        code, outcome = self.cli("agent-apply", *cli, *scope)
        self.assertEqual(code, 0, outcome)
        self.assertTrue((config.parent / "hooks.json").exists())
        self.assertIn(self.user, config.read_text())

    def test_dotted_and_inline_table_events_preserve_nested_user_items(self):
        old_group = '{matcher = "Bash", hooks = [' + self.owned + ']}'
        user_group = '{matcher = "Edit", hooks = [' + self.user + ']}'
        events = f'[{old_group}, {user_group}]'
        for source in (f'hooks.SessionStart = {events}\n', f'hooks = {{SessionStart = {events}}}\n'):
            with self.subTest(source=source.split("=")[0]):
                cleaned = self.rewrite(source)
                self.assertIn(user_group, cleaned)
                self.assertNotIn(old_group, cleaned)
                self.assertEqual(cleaned, self.rewrite(cleaned))

    def test_hook_subtable_with_user_sibling(self):
        command = json.dumps(shlex.join(["/usr/bin/python3", str(self.guard)]))
        before = (
            '[[hooks.SessionStart]]\n[[hooks.SessionStart.hooks]] # keep comment\n'
            f'type = "command"\ncommand = {command}\n'
        )
        user_sibling = '[[hooks.SessionStart.hooks]]\ntype = "command"\ncommand = "user tool"\n'
        after = self.rewrite(before + user_sibling)
        self.assertEqual(after, '[[hooks.SessionStart]]\n# keep comment\n' + user_sibling)

    def test_hook_with_unowned_subtable_is_left_for_manual_resolution(self):
        command = json.dumps(shlex.join(["/usr/bin/python3", str(self.guard)]))
        source = ('[[hooks.SessionStart]]\n[[hooks.SessionStart.hooks]]\n'
                  f'type = "command"\ncommand = {command}\n'
                  '[hooks.SessionStart.hooks.user]\nvalue = "keep"\n')
        with self.assertRaises(AgentError) as caught:
            self.rewrite(source)
        self.assertEqual(caught.exception.code, "LEGACY_CONFLICT")

    def test_dsh_inline_comment_insert_and_magpie_hooks_cleanup(self):
        patch = self.home / ".dsh/profiles/dsh-tui/cordis.patch.yml"
        patch.parent.mkdir(parents=True)
        script = REPO / "scripts/remote_mcp/server.py"
        patch.write_text(
            '- insert: # magpie\n'
            '    - id: magpie-mcp-chumi\n'
            '      name: "@deepseek-ai/dsh-mcp-client"\n'
            '      config:\n'
            '        serverName: "chumi"\n'
            '        transport: "stdio"\n'
            '        command: "/usr/bin/node"\n'
            '        args: ["/tmp/chumi.js"]\n'
            '- insert: # magpie\n'
            '    - id: magpie-mcp-ferret-remote\n'
            '      name: "@deepseek-ai/dsh-mcp-client"\n'
            '      config:\n'
            '        serverName: "ferret-remote"\n'
            '        transport: "stdio"\n'
            '        command: "/usr/bin/python3"\n'
            f'        args: ["{script}"]\n'
            '        env:\n'
            '          DO_NOT_TRACK: "1"\n'
        )
        hooks = self.home / ".dsh/magpie-hooks.json"
        old_guard = self.home / ".config/magpie/library/plugins/ferret-remote-guard/hooks/hook_guard.py"
        hooks.write_text(json.dumps({
            "hooks": {
                "SessionStart": [
                    {"hooks": [{"type": "command", "command": f'/usr/bin/python3 "{old_guard}"'}]},
                    {"hooks": [{"type": "command", "command": "keep-user-hook"}]},
                ]
            }
        }))
        code, preview = self.cli("legacy-magpie-cleanup", "--config", self.config, "--dry-run")
        self.assertEqual(code, 0, preview)
        code, outcome = self.cli("legacy-magpie-cleanup", "--config", self.config)
        self.assertEqual(code, 0, outcome)
        self.assertNotIn("ferret-remote", patch.read_text())
        self.assertIn("magpie-mcp-chumi", patch.read_text())
        cleaned_hooks = json.loads(hooks.read_text())
        self.assertEqual(cleaned_hooks["hooks"]["SessionStart"],
                         [{"hooks": [{"type": "command", "command": "keep-user-hook"}]}])
