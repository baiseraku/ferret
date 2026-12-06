"""One registry entry enables native integration, Hook dispatch and quota CLI."""

from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import sys
from unittest.mock import patch

from test_remote_mcp import MirrorFixture
from quota import cache, cli as quota_cli
from remote_mcp import workspace_cli
from remote_mcp.agents import registry
from remote_mcp.agents.base import AgentAdapter, MCP
from remote_mcp.agents.formats.json_config import JsonEntry, JsonHookGroups
from remote_mcp.agents.native_components import HookComponent, MCPComponent
from remote_mcp.agents.quota_component import QuotaComponent
from remote_plugin.hooks import hook_guard


FIXTURE = Path(__file__).with_name("fixtures") / "quota-v2-synthetic.json"
SNAPSHOT = json.loads(FIXTURE.read_text(encoding="utf-8"))
CARD = SNAPSHOT["cards"][0]
NOW = cache.parse_time(SNAPSHOT["generatedAt"])


class SyntheticQuota(QuotaComponent):
    quota_order = 50
    empty_message = CARD["emptyMessage"]

    def collect_quota(self, home, env, now=None):
        return cache.Outcome("fresh", source=CARD["source"], sampled_at=CARD["sampledAt"],
                             plan=CARD["plan"], payload=CARD["payload"])

    def error_message(self, error_code):
        return "合成额度暂不可用" if error_code == "timeout" else None


class SyntheticAgent(AgentAdapter):
    id = CARD["id"]
    display_name = CARD["title"]
    executables = ("synthetic-agent",)

    def mount_components(self):
        self.attach("mcp", MCPComponent(self, self._mcp_target))
        self.attach("hooks", HookComponent(self, self._hook_target))
        self.attach("quota", SyntheticQuota(self))

    def _folder(self, scope, root):
        return (self.context.home if scope == "global" else root) / ".synthetic"

    def _mcp_target(self, scope, root, transaction):
        return JsonEntry(self._folder(scope, root) / "mcp.json", ("mcpServers",), MCP,
                         self.mcp_component.value(), self.mcp_component.owns)

    def _hook_target(self, scope, root, transaction):
        return JsonHookGroups(self._folder(scope, root) / "hooks.json", ("hooks",),
                              self.hook_component.groups("Bash"), self.hook_component.owns)


class UnifiedAgentTests(MirrorFixture):
    def setUp(self):
        super().setUp()
        registration = patch.object(registry, "REGISTRY", (*registry.REGISTRY, SyntheticAgent))
        registration.start()
        self.addCleanup(registration.stop)
        executable = self.home / ".local/bin/synthetic-agent"
        executable.parent.mkdir(parents=True)
        executable.touch(mode=0o700)

    def command(self, name, *args):
        output = io.StringIO()
        with redirect_stdout(output):
            code = workspace_cli.main([name, "--config", str(self.config), "--agent", SyntheticAgent.id,
                                       *map(str, args)])
        self.assertEqual(code, 0, output.getvalue())
        return next(row for row in json.loads(output.getvalue())["agents"]
                    if row["id"] == SyntheticAgent.id)

    def quota(self, path, *args):
        output = io.StringIO()
        with redirect_stdout(output), patch.object(cache, "utcnow", return_value=NOW):
            self.assertEqual(quota_cli.main(["read", "--cache-path", str(path), *args]), 0)
        return [json.loads(line) for line in output.getvalue().splitlines()]

    def test_registered_agent_uses_all_components(self):
        row = self.command("agent-status", "--mirrors")
        self.assertTrue(row["installed"])
        self.assertEqual(row["supportedScopes"], ["project", "global"])

        row = self.command("agent-apply", "--enable", "--scope", "project", "--mirrors")
        self.assertTrue(row["enabled"])
        workspace = self.create()
        mirror = workspace.mirror_dir
        row = self.command("agent-status", "--mirrors", mirror)
        self.assertEqual((row["mcpScope"], row["hookScope"], row["syncedMirrors"]), ("project", "project", 1))
        self.assertTrue((mirror / ".synthetic/mcp.json").is_file())
        self.assertIn(SyntheticAgent.id, (mirror / ".synthetic/hooks.json").read_text(encoding="utf-8"))

        hook_output = io.StringIO()
        payload = json.dumps({"hook_event_name": "SessionStart", "cwd": str(mirror)})
        with patch.object(sys, "argv", ["hook_guard.py", "--client", SyntheticAgent.id]), \
                patch.object(sys, "stdin", io.StringIO(payload)), redirect_stdout(hook_output):
            hook_guard.main()
        self.assertIn("additionalContext", json.loads(hook_output.getvalue())["hookSpecificOutput"])

        row = self.command("agent-apply", "--enable", "--scope", "global", "--mirrors", mirror)
        self.assertEqual((row["mcpScope"], row["hookScope"]), ("global", "global"))
        project_mcp = json.loads((mirror / ".synthetic/mcp.json").read_text(encoding="utf-8"))
        self.assertNotIn(MCP, project_mcp["mcpServers"])
        self.assertTrue((self.home / ".synthetic/hooks.json").is_file())
        self.command("agent-apply", "--disable", "--mirrors", mirror)

        path = self.home / "quota.json"
        expected = cache.validate_snapshot(SNAPSHOT)["cards"][-1]
        # A clean environment keeps the bundled collectors offline, while still
        # exercising the production CLI and registry alongside them.
        with patch.dict("os.environ", {"HOME": str(self.home), "PATH": "/usr/bin:/bin"}, clear=True):
            frames = self.quota(path, "--force", "--stream")
            saved = json.loads(path.read_text(encoding="utf-8"))
            again = self.quota(path)
        self.assertTrue(all(frame["schemaVersion"] == 2 for frame in frames))
        self.assertEqual(frames[-1]["cards"][-1], {**expected, "fromCache": False})
        self.assertEqual(saved["cards"][-1], expected)
        self.assertEqual(again[-1]["cards"][-1], {**expected, "fromCache": True})
        self.assertNotIn("zcode", {card["id"] for card in saved["cards"]})

    def test_v2_cache_projects_only_safe_fields(self):
        card = {**CARD, "title": "sk-injected-secret", "errorMessage": "sk-injected-secret",
                "unsafe": "sk-injected-secret"}
        clean = cache.validate_snapshot({**SNAPSHOT, "cards": [card]})
        self.assertNotIn(b"sk-injected-secret", cache.serialize(clean))
        self.assertEqual(clean["cards"][-1]["title"], CARD["title"])
        window = {"id": "bad", "kind": "custom", "remainingCount": 5, "totalCount": 4}
        unsafe = {**card, "payload": {"windowGroups": [{"id": "bad", "windows": [window]}]}}
        clean = cache.validate_snapshot({**SNAPSHOT, "cards": [unsafe]})
        self.assertIsNone(clean["cards"][-1]["payload"])
