"""Local MCP protocol, redaction and independent config tests."""
import io
import json
import subprocess
import sys
import unittest
from unittest.mock import patch

import test_agent_integration
from test_remote_mcp import MirrorFixture
from manage_mcp import server


class ManageTests(unittest.TestCase):
    def test_stdio(self):
        messages = [
            ("initialize", {"capabilities": {"roots": {}}}),
            ("notifications/initialized", {}),
            ("tools/list", {}),
            ("tools/call", {"name": "ferret_switch_account", "arguments": {"bad": 1}}),
        ]
        with subprocess.Popen([sys.executable, "-I", "-B", "-u", server.__file__],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as proc:
            for i, (method, params) in enumerate(messages):
                msg = dict(jsonrpc="2.0", method=method, params=params)
                if i != 1:
                    msg["id"] = i
                proc.stdin.write(json.dumps(msg) + "\n")
            output, _ = proc.communicate(timeout=10)
        init, listing, error = map(json.loads, output.splitlines())
        self.assertEqual(init["result"]["serverInfo"]["name"], "ferret-manage")
        self.assertEqual({t["name"] for t in listing["result"]["tools"]}, set(server.TOOLS))
        self.assertEqual(error["error"]["code"], -32602)

    def test_account_filter(self):
        raw = dict(sampledAt="now", accounts=[dict(id="one", accountKey="secret", credentialRevision="secret")])
        with patch.object(server.quota_probe, "check_quota", return_value=raw) as probe:
            result = server.run("ferret_accounts", {})
            probe.assert_called_once_with(local_only=True)
            self.assertNotIn("secret", json.dumps(result))
            self.assertEqual(result["accounts"][0]["id"], "one")

    def test_workspace_validation(self):
        for path in ("x", "/../x", "/a\nb"):
            with self.assertRaises(ValueError):
                server.validate("ferret_create_workspace", {"host": "fixture", "remotePath": path})
        args = dict(host="fixture", remotePath="/a//b/")
        with patch.object(server, "app_request") as request:
            server.run("ferret_create_workspace", args)
            request.assert_called_once_with(dict(command="ferret_create_workspace", host="fixture",
                                                 remotePath="/a/b", sandbox="workspace-write"))
        with self.assertRaises(ValueError):
            server.validate("ferret_create_workspace", dict(args, sandbox="full-access"))

    def test_unknown_result_is_not_replayed(self):
        with patch.object(server, "app_request", side_effect=OSError("secret")) as request:
            reply = server.Server(io.StringIO()).execute_tool(
                dict(name="ferret_switch_account", arguments={"accountId": "a" * 32}), [])
            self.assertTrue(reply["isError"])
            self.assertNotIn("secret", str(reply))
            self.assertEqual(request.call_count, 1)


class ManageConfigTests(MirrorFixture):
    command = test_agent_integration.AgentIntegrationTests.command

    def test_independent_toggle(self):
        import os
        folder = self.home / "bin"
        folder.mkdir()
        for name in ("codex", "agy", "dsh", "mcode", "zcode"):
            entry = folder / name
            entry.write_text("#!/bin/sh\nexit 99\n")
            entry.chmod(0o755)
        with patch.dict(os.environ, PATH=str(folder) + ":" + os.environ["PATH"]):
            for feature, action in [("preview", "--enable"), ("manage", "--enable"), ("manage", "--disable")]:
                code, report = self.command("agent-apply", "--feature", feature, action)
                self.assertEqual(code, 0, report)
                for row in report["agents"]:
                    self.assertTrue(row["previewEnabled"])
                    self.assertFalse(row["enabled"])
                    self.assertEqual(row["features"]["manage"]["enabled"],
                                     feature == "manage" and action == "--enable")
