"""Exercise the workspace CLI and legacy migration in an isolated user profile."""

import json
import os
from pathlib import Path
from unittest.mock import patch

from test_remote_mcp import MirrorFixture, REPO
from remote_mcp import binding, mirror_docs, workspace_cli
from remote_mcp.agents import legacy_magpie


SERVER = "ferret-remote"
GUARD = "ferret-remote-guard"
PYTHON = "/usr/bin/python3"
SCRIPTS = REPO / "scripts"
MCP = SCRIPTS / "remote_mcp/server.py"
HOOK = SCRIPTS / "remote_plugin/hooks/hook_guard.py"


class AgentIntegrationTests(MirrorFixture):
    def setUp(self):
        super().setUp()
        self.bin = self.home / "bin"
        self.bin.mkdir()
        for name in ("codex", "agy", "dsh", "mcode", "zcode"):
            entry = self.bin / name
            entry.write_text("#!/bin/sh\nexit 99\n", encoding="utf-8")
            entry.chmod(0o755)
        os.environ["PATH"] = f"{self.bin}:{os.environ.get('PATH', '')}"

    def save(self, path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
        return path

    def command(self, name, *args):
        return self.cli(name, "--config", self.config, *args)

    def test_cli_defaults_and_project_lifecycle(self):
        code, status = self.command("agent-status", "--mirrors")
        self.assertEqual(code, 0)
        self.assertEqual(status["defaultScope"], "project")
        self.assertEqual({row["id"] for row in status["agents"]},
                         {"codex", "antigravity", "dsh", "minimax", "zcode"})
        dsh = next(row for row in status["agents"] if row["id"] == "dsh")
        self.assertEqual(dsh["supportedScopes"], ["global"])
        self.assertIsNone(dsh["defaultScope"])
        code, rejected = self.command("agent-apply", "--agent", "dsh", "--enable", "--mirrors")
        self.assertEqual(code, 1)
        self.assertEqual(rejected["results"][0]["detail"]["code"], "UNSUPPORTED_SCOPE")
        self.assertFalse((self.home / ".dsh").exists())

        code, applied = self.command("agent-apply", "--agent", "codex", "--enable", "--mirrors")
        self.assertEqual(code, 0, applied)
        self.assertFalse((self.home / ".codex").exists())
        workspace = self.create()
        self.assertIn("-u", (workspace.mirror_dir / ".codex/config.toml").read_text())
        hook = workspace.mirror_dir / ".codex/hooks.json"
        self.assertTrue(hook.exists())
        code, synced = self.command("agent-sync-mirror", "--mirror", workspace.mirror_dir)
        self.assertEqual(code, 0, synced)
        self.assertTrue(any(row["outcome"] == "unchanged" for row in synced["results"]))
        code, enabled = self.command("agent-apply", "--enable", "--agent", "antigravity",
                                     "--mirrors", workspace.mirror_dir)
        self.assertEqual(code, 0, enabled)
        agy_hook = workspace.mirror_dir / ".agents/hooks.json"
        original = agy_hook.read_bytes()

        hook.unlink()
        outside = self.save(self.home / "untouched.json", {"keep": True})
        hook.symlink_to(outside)
        code, rejected = self.command("delete", "--mirror", workspace.mirror_dir)
        self.assertEqual(code, 1)
        self.assertFalse(rejected["agentDetach"]["ok"])
        self.assertEqual(json.loads(outside.read_text()), {"keep": True})
        self.assertTrue(workspace.mirror_dir.exists())
        self.assertEqual(agy_hook.read_bytes(), original)
        hook.unlink()
        code, deleted = self.command("delete", "--mirror", workspace.mirror_dir)
        self.assertEqual(code, 0, deleted)
        self.assertTrue(deleted["agentDetach"]["ok"])
        self.assertFalse(workspace.mirror_dir.exists())

    def test_delete_declines_mirror_via_symlink_ancestor(self):
        workspace = self.create()
        alias = self.state / "alias"
        alias.symlink_to(self.root, target_is_directory=True)
        code, _ = self.command("delete", "--mirror", alias / workspace.mirror_dir.name)
        self.assertEqual(code, 1)
        self.assertTrue(workspace.mirror_dir.exists())

    def test_old_binding_backfills_before_hook_and_refresh_does_not_write_implicitly(self):
        workspace = self.create()
        canonical = workspace.mirror_dir / ".ferret/binding.json"
        canonical.unlink()
        self.assertEqual(binding.load_binding(workspace.mirror_dir), workspace)
        old_own_hook = workspace.mirror_dir / ".agents/hooks.json"
        mirror_docs.refresh_docs(workspace)
        self.assertFalse(old_own_hook.exists())
        code, result = self.command("agent-apply", "--enable", "--agent", "antigravity",
                                    "--mirrors", workspace.mirror_dir)
        self.assertEqual(code, 0, result)
        self.assertTrue(canonical.exists())
        self.assertTrue(old_own_hook.exists())
        canonical.write_text("{}", encoding="utf-8")
        with self.assertRaises(binding.NotRemoteMirrorError):
            binding.load_binding(workspace.mirror_dir)

    def test_agent_apply_keeps_first_config_backup_and_migrates_old_scope(self):
        self.save(self.config, {"servers": [], "magpieScope": "global", "userSetting": {"keep": 8}})
        original = self.config.read_bytes()
        code, result = self.command("agent-apply", "--enable", "--agent", "codex")
        self.assertEqual(code, 0, result)
        saved = json.loads(self.config.read_text())
        self.assertNotIn("magpieScope", saved)
        self.assertEqual(saved["agentScope"], "global")
        self.assertEqual(saved["agentIntegrations"]["codex"], {"scope": "project", "enabled": True})
        self.assertFalse((self.home / ".codex").exists())
        self.assertEqual(saved["userSetting"], {"keep": 8})
        backup = self.config.with_name("config.json.bak")
        self.assertEqual(backup.read_bytes(), original)
        self.assertEqual(self.command("agent-apply", "--disable", "--agent", "codex")[0], 0)
        self.assertEqual(backup.read_bytes(), original)
        self.assertEqual(self.command("agent-apply", "--enable", "--agent", "zcode")[0], 0)
        self.assertFalse((self.home / ".zcode").exists())
        self.assertEqual(self.command("agent-apply", "--enable", "--agent", "codex", "--scope", "global")[0], 0)
        self.assertTrue((self.home / ".codex/config.toml").exists())

    def test_invalid_mirror_records_do_not_block_status_apply_or_healthy_delete(self):
        healthy = self.create()
        broken = self.state / "broken"
        user_file = self.save(broken / "keep.json", {"keep": True})
        malformed = self.create(host="fixture-two")
        (malformed.mirror_dir / ".ferret/binding.json").write_text("{")
        records = [{"localPath": str(path)} for path in (broken, healthy.mirror_dir, malformed.mirror_dir)]
        self.save(self.config, {"workspaces": records})
        code, status = self.command("agent-status")
        self.assertEqual(code, 0, status)
        self.assertTrue(all(agent["totalMirrors"] == 1 for agent in status["agents"]))
        self.assertEqual([(row["mirrorPath"], row["detail"]["code"]) for row in status["mirrorIssues"]],
                         [(str(path), "INVALID_MIRROR") for path in (broken, malformed.mirror_dir)])
        code, busy = self.command("check-busy", "--mirror", broken)
        self.assertEqual(code, 0, busy)
        self.assertEqual(busy["bindingIssue"]["code"], "INVALID_MIRROR")
        self.assertEqual(self.command("delete", "--mirror", broken)[0], 1)
        self.assertEqual(json.loads(user_file.read_text()), {"keep": True})
        self.assertEqual(self.command("agent-apply", "--enable", "--agent", "codex")[0], 0)
        self.assertTrue((healthy.mirror_dir / ".codex/config.toml").exists())
        self.assertFalse((malformed.mirror_dir / ".codex").exists())
        self.assertEqual(self.command("delete", "--mirror", healthy.mirror_dir)[0], 0)

    def test_mirror_identity_requires_record_only_removal(self):
        workspace = self.create()
        self.save(self.config, {"workspaces": [{"localPath": str(workspace.mirror_dir), "id": "other-id"}]})
        code, busy = self.command("check-busy", "--mirror", workspace.mirror_dir)
        self.assertEqual(code, 0, busy)
        self.assertEqual(busy["bindingIssue"]["code"], "INVALID_MIRROR")
        self.assertEqual(self.command("delete", "--mirror", workspace.mirror_dir)[0], 1)
        self.assertTrue(workspace.mirror_dir.is_dir())

    def test_refresh_and_sync_have_independent_errors(self):
        self.assertEqual(self.command("agent-apply", "--agent", "codex", "--enable")[0], 0)
        workspace = self.create()
        mcp = workspace.mirror_dir / ".codex/config.toml"
        mcp.unlink()
        with patch.object(mirror_docs, "refresh_docs", side_effect=ValueError("test remote failure")):
            output = workspace_cli.refresh_mirror(workspace, config_path=self.config)
        self.assertEqual(output["docsError"], "test remote failure")
        self.assertTrue(output["agentSync"]["ok"])
        self.assertTrue(mcp.exists())

    def magpie_fixture(self):
        workspace = self.create()
        root = self.home / ".config/magpie"
        command = f'{PYTHON} "{root / "library/plugins" / GUARD / "hooks/hook_guard.py"}"'
        old_hook = {"hooks": [{"type": "command", "command": command}]}
        user_hook = {"hooks": [{"type": "command", "command": "/usr/bin/true"}]}
        old_entry = {"command": PYTHON, "args": [str(MCP)], "env": {"DO_NOT_TRACK": "1"}}
        self.save(self.config, {"workspaces": [{"localPath": str(workspace.mirror_dir)}]})
        glyph = self.save(self.home / ".gemini/config/mcp_config.json",
                          {"mcpServers": {SERVER: old_entry, "user": {"command": "keep"}}, "custom": 33})
        zcode = self.save(self.home / ".zcode/cli/config.json", {
            "mcp": {"servers": {SERVER: {"type": "stdio", **old_entry}}},
            "hooks": {"enabled": True, "events": {"SessionStart": [old_hook, user_hook]}},
        })
        cfg = self.home / ".codex/config.toml"
        cfg.parent.mkdir()
        cfg.write_text('# preserve this note\n[unrelated]\nvalue = "keep"\n'
                       f'\n[mcp_servers.{SERVER}]\ncommand = "{PYTHON}"\n'
                       f'args = [{json.dumps(str(MCP))}]\nenv = {{ DO_NOT_TRACK = "1" }}\n', encoding="utf-8")
        patch_file = self.home / ".dsh/profiles/dsh-tui/cordis.patch.yml"
        patch_file.parent.mkdir(parents=True)
        patch_file.write_text(f'# preserve tags as text\n- insert: \n'
                              f'    - id: magpie-mcp-{SERVER}\n'
                              f'      name: "@deepseek-ai/dsh-mcp-client"\n'
                              f'      config: \n'
                              f'        serverName: "{SERVER}"\n'
                              f'        transport: "stdio"\n'
                              f'        command: "{PYTHON}"\n'
                              f'        args: [{json.dumps(str(MCP))}]\n'
                              f'        env: \n'
                              f'          DO_NOT_TRACK: "1"\n'
                              f'- id: user\n  config: !!js nothing()\n', encoding="utf-8")
        self.save(workspace.mirror_dir / ".agents/mcp_config.json",
                  {"mcpServers": {SERVER: old_entry, "project-tools": {"command": "keep"}}})
        self.save(workspace.mirror_dir / ".codex/hooks.json",
                  {"hooks": {"SessionStart": [old_hook, user_hook]}})
        refs = {"name": f"{GUARD}-2", "event": "SessionStart", "entry": old_hook}
        library = self.save(root / "library.json", {
            "mcp": [{"name": SERVER, "command": PYTHON, "args": [str(MCP)], "local": True,
                     "agents": ["agy", "codex", "dsh", "zcode"]},
                    {"name": "user", "command": "keep"}],
            "hooks": [{"name": f"{GUARD}-2", "bundle": GUARD, "event": "session-start", "command": command}],
            "plugins": [{"name": GUARD, "source": str(SCRIPTS / "remote_plugin"), "hooks": [f"{GUARD}-2"]}],
            "skills": [{"name": "untouched"}],
            "applied": {"zcode": {"mcp": [SERVER, "user"], "hooks": [refs], "skills": ["untouched"]}},
            "projects": [{"dir": str(workspace.mirror_dir), "servers": {SERVER: ["agy"], "keep": ["agy"]},
                          "wrote": {".agents/mcp_config.json": [SERVER, "keep"]},
                          "hookRecs": {"codex": [refs]}, "plugins": {GUARD: ["codex"], "keep": ["codex"]},
                          "skills": {"untouched": ["codex"]}}],
        })
        return workspace, library, glyph, cfg, patch_file, zcode

    def test_legacy_dry_run_and_precise_cleanup_and_idempotence(self):
        workspace, library, glyph, cfg, patch_file, zcode = self.magpie_fixture()
        paths = [library, glyph, cfg, patch_file, zcode]
        before = [path.read_bytes() for path in paths]
        code, plan = self.command("legacy-magpie-cleanup", "--dry-run")
        self.assertTrue(plan["legacyMagpieDetected"], plan)
        self.assertEqual(code, 0, plan)
        self.assertEqual([path.read_bytes() for path in paths], before)
        code, done = self.command("legacy-magpie-cleanup")
        self.assertEqual(code, 0, done)
        self.assertFalse(done["legacyMagpieDetected"], done)
        self.assertEqual(json.loads(glyph.read_text()), {"mcpServers": {"user": {"command": "keep"}}, "custom": 33})
        self.assertEqual(cfg.read_text().strip(), '# preserve this note\n[unrelated]\nvalue = "keep"')
        self.assertEqual(patch_file.read_text(), "# preserve tags as text\n- id: user\n  config: !!js nothing()\n")
        self.assertEqual(len(json.loads(zcode.read_text())["hooks"]["events"]["SessionStart"]), 1)
        document = json.loads(library.read_text())
        self.assertEqual(document["mcp"], [{"name": "user", "command": "keep"}])
        self.assertEqual(document["skills"], [{"name": "untouched"}])
        self.assertEqual(document["applied"]["zcode"]["mcp"], ["user"])
        self.assertEqual(document["projects"][0]["servers"], {"keep": ["agy"]})
        self.assertEqual(document["projects"][0]["dir"], str(workspace.mirror_dir))
        self.assertEqual(document["projects"][0]["skills"], {"untouched": ["codex"]})
        code, rerun = self.command("legacy-magpie-cleanup")
        self.assertEqual(code, 0, rerun)
        self.assertEqual(rerun["results"][0]["outcome"], "unchanged")

    def test_conflicting_legacy_projection_leaves_library_and_other_files(self):
        workspace, library, glyph, cfg, patch_file, zcode = self.magpie_fixture()
        self.save(glyph, {"mcpServers": {SERVER: {"command": "/usr/bin/true"}}})
        paths = [library, glyph, cfg, patch_file, zcode]
        code, result = self.command("legacy-magpie-cleanup")
        self.assertEqual(code, 0, result)
        self.assertEqual(json.loads(glyph.read_text())["mcpServers"][SERVER], {"command": "/usr/bin/true"})

        self.save(library, {
            "mcp": [{"name": SERVER, "command": PYTHON, "args": [str(MCP)], "local": True}],
            "applied": {"agy": {"mcp": [SERVER]}},
        })
        before = [path.read_bytes() for path in paths]
        code, result = self.command("legacy-magpie-cleanup")
        self.assertEqual(code, 1, result)
        self.assertEqual([path.read_bytes() for path in paths], before)
        self.assertTrue(workspace.mirror_dir.exists())

    def test_delete_declines_unsupported_legacy_project_projection(self):
        workspace, library, *_ = self.magpie_fixture()
        code, incomplete = self.command("legacy-magpie-cleanup", "--mirrors")
        self.assertEqual(code, 1, incomplete)
        self.assertEqual(incomplete["error"]["code"], "INCOMPLETE_MIRRORS")
        document = json.loads(library.read_text())
        document["projects"][0]["wrote"]["unknown.json"] = [SERVER]
        self.save(library, document)
        code, result = self.command("delete", "--mirror", workspace.mirror_dir)
        self.assertEqual(code, 1, result)
        self.assertTrue(workspace.mirror_dir.exists())
        self.assertEqual(json.loads(library.read_text()), document)

    def test_legacy_cleanup_preserves_direct_registration_without_old_intent(self):
        cfg = self.home / ".codex/config.toml"
        cfg.parent.mkdir()
        cfg.write_text(f'[mcp_servers.{SERVER}]\ncommand = "{PYTHON}"\n'
                       f'args = ["-u", {json.dumps(str(MCP))}]\n', encoding="utf-8")
        original = cfg.read_bytes()
        result = legacy_magpie.cleanup(self.home, [], MCP, HOOK)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["results"][0]["outcome"], "unchanged")
        self.assertEqual(cfg.read_bytes(), original)

    def test_stale_legacy_projects_only_remove_library_references(self):
        missing = self.state / "deleted-mirror"
        unregistered = self.state / "unregistered"
        projected = self.save(unregistered / ".agents/mcp_config.json", {"mcpServers": {SERVER: {
            "command": PYTHON, "args": [str(MCP)], "env": {"DO_NOT_TRACK": "1"},
        }}})
        original_projection = projected.read_bytes()
        library = self.save(self.home / ".config/magpie/library.json", {"projects": [
            {"dir": str(path), "servers": {SERVER: ["agy"], "user": ["agy"]},
             "wrote": {".agents/mcp_config.json": [SERVER, "user"]}} for path in (missing, unregistered)
        ]})
        original = library.read_bytes()
        code, status = self.command("agent-status")
        self.assertEqual(code, 0, status)
        self.assertTrue(status["legacyMagpieDetected"])
        self.assertFalse(any(row["legacyMagpieDetected"] for row in status["agents"]))
        for agent in ("antigravity", "codex"):
            self.assertEqual(self.command("agent-apply", "--enable", "--agent", agent)[0], 0)
        code, plan = self.command("legacy-magpie-cleanup", "--dry-run")
        self.assertEqual(code, 0, plan)
        self.assertEqual(library.read_bytes(), original)
        code, done = self.command("legacy-magpie-cleanup")
        self.assertEqual(code, 0, done)
        self.assertEqual({row["mirrorPath"] for row in done["results"] if row["detail"]["code"] == "LEGACY_LIBRARY_ONLY"},
                         {str(missing), str(unregistered)})
        self.assertFalse(missing.exists())
        self.assertEqual(projected.read_bytes(), original_projection)
        for project in json.loads(library.read_text())["projects"]:
            self.assertEqual(project["servers"], {"user": ["agy"]})
            self.assertEqual(project["wrote"], {".agents/mcp_config.json": ["user"]})
        self.assertFalse(done["legacyMagpieDetected"])

    def test_legacy_project_collision_only_blocks_its_agent(self):
        workspace = self.create()
        self.save(self.config, {"workspaces": [{"localPath": str(workspace.mirror_dir)}]})
        self.save(self.home / ".config/magpie/library.json", {"projects": [{
            "dir": str(workspace.mirror_dir), "servers": {SERVER: ["agy"]},
            "wrote": {"unknown.json": [SERVER]},
        }]})
        code, denied = self.command("agent-apply", "--enable", "--agent", "antigravity")
        self.assertEqual(code, 1, denied)
        self.assertEqual(denied["results"][0]["detail"]["code"], "LEGACY_MAGPIE")
        code, applied = self.command("agent-apply", "--enable", "--agent", "codex")
        self.assertEqual(code, 0, applied)
        self.assertTrue((workspace.mirror_dir / ".codex/config.toml").exists())
