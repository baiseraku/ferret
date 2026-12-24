import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from codex_switch import t3code, vault
from remote_mcp.agents import t3code as binding
from remote_mcp.agents.collaboration import switch
from remote_mcp.agents.config_io import AgentError


class T3Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=ROOT / ".cache")
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.bin = self.home / "bin"
        self.bin.mkdir()
        self.entries = self.home / "codex_switch/t3-bin"
        self.entries.mkdir(parents=True)
        self.settings = self.home / ".t3/userdata/settings.json"
        self.settings.parent.mkdir(parents=True)
        for ctx in (patch.dict(os.environ, HOME=str(self.home), T3CODE_HOME=str(self.home / ".t3"),
                               PATH=str(self.bin) + ":/usr/bin:/bin", CODEX_HOME=str(self.home / ".codex")),
                    patch.object(binding, "BIN", self.entries)):
            ctx.start()
            self.addCleanup(ctx.stop)
        for name in ("codex", "agy", "claude", "mcode"):
            command = self.bin / name
            command.write_text('#!/bin/sh\nprintf "%s\\n" "$FERRET_AGENT" "$FERRET_AGENT_HOST" "$@"\ncat\nexit 7\n')
            command.chmod(0o755)
            entry = self.entries / name
            shutil.copyfile(ROOT / "scripts/codex_switch/t3_entry.sh", entry)
            entry.chmod(0o755)

    def test_slider(self):
        original = dict(extra=True, providerInstances=dict(codex=dict(driver="codex"),
            antigravity=dict(driver="antigravity"), claudeAgent=dict(driver="claudeAgent", enabled=False),
            other=dict(driver="codex", config=dict(binaryPath="/custom"))))
        self.settings.write_text(json.dumps(original))
        switch("t3code")
        self.assertEqual(t3code.status()["state"], "shared")
        active = json.loads(self.settings.read_text())["providerInstances"]
        self.assertEqual(active["codex"]["config"]["binaryPath"], str(self.entries / "codex"))
        self.assertEqual(active["antigravity"]["config"]["binaryPath"], str(self.entries / "agy"))
        self.assertNotIn("config", active["claudeAgent"])
        minimax = active[binding.MCODE_ID]
        self.assertEqual(minimax["driver"], "acpRegistry")
        self.assertEqual(minimax["config"], dict(source="registry", agentId="minimax-code",
                                                 commandPath=str(self.entries / "mcode")))
        switch("t3code")
        self.assertEqual(json.loads(self.settings.read_text())["providerInstances"], active)
        self.assertEqual(active["other"], original["providerInstances"]["other"])
        switch("native")
        self.assertIsNone(t3code.status())
        self.assertEqual(json.loads(self.settings.read_text()), original)

    def test_upgrade_icon_in_place(self):
        entry = str(self.entries / "mcode")
        legacy = dict(driver="acpRegistry", displayName="MiniMax Code", enabled=True,
                      config=dict(source="local", commandPath=entry, commandArgs=["acp"]))
        providers = {binding.MCODE_ID: legacy}
        self.assertTrue(binding.bind_mcode(providers, self.home, True))
        self.assertEqual(list(providers), [binding.MCODE_ID])
        self.assertNotIn("accentColor", providers[binding.MCODE_ID])
        config = providers[binding.MCODE_ID]["config"]
        self.assertEqual(config, dict(source="registry", agentId="minimax-code", commandPath=entry))
        self.assertTrue(binding.bind_mcode(providers, self.home, False))
        self.assertEqual(providers, {})

    def test_preserve_custom_mcode(self):
        for key in ("custom", binding.MCODE_ID):
            custom = dict(driver="acpRegistry", config=dict(source="local", commandPath="/custom/mcode",
                                                           commandArgs=["acp", "--profile", "work"]))
            self.settings.write_text(json.dumps(dict(providerInstances={key: custom})))
            for mode in ("t3code", "native"):
                switch(mode)
                providers = json.loads(self.settings.read_text())["providerInstances"]
                self.assertEqual(providers[key], custom)
                self.assertEqual(sum(p["driver"] == "acpRegistry" for p in providers.values()), 1)

    def test_nvm_gui_path(self):
        shutil.copytree(ROOT / "scripts/codex_switch", self.entries.parent, dirs_exist_ok=True)
        folder = self.home / ".nvm/versions/node/v24/bin"
        folder.mkdir(parents=True)
        for name, script in [("mcode", "#!/usr/bin/env node\n"), ("node", '#!/bin/sh\necho "$2"\n')]:
            path = folder / name
            path.write_text(script)
            path.chmod(0o755)
        reply = subprocess.check_output([self.entries / "mcode", "acp"], env=dict(os.environ, PATH="/usr/bin:/bin"))
        self.assertEqual(reply, b"acp\n")

    def test_guard(self):
        self.settings.write_text('{}')
        switch("t3code")
        for override in [dict(config=dict(shadowHomePath="~/private")), dict(enabled=False),
                         dict(environment=[dict(name="CODEX_HOME", value="/other")])]:
            self.settings.write_text(json.dumps(dict(providerInstances=dict(codex=override))))
            with patch.object(vault, "switch_account") as write:
                with self.assertRaisesRegex(vault.SwitchError, "t3_home_unconfirmed"):
                    t3code.switch(target_id="fixture")
                write.assert_not_called()
        self.settings.write_text('{')
        self.assertEqual(t3code.status()["state"], "unknown")
        with self.assertRaises(AgentError):
            switch("native")

    def test_protocol(self):
        shutil.copytree(ROOT / "scripts/codex_switch", self.entries.parent, dirs_exist_ok=True)
        for name in ("codex", "agy", "claude", "mcode"):
            result = subprocess.run([self.entries / name, "app-server", "a b", "--version"],
                                    input=b"rpc\n", capture_output=True, timeout=5)
            self.assertEqual(result.stderr, b"")
            self.assertEqual(result.returncode, 7)
            self.assertEqual(result.stdout, f"{name}\nt3code\napp-server\na b\n--version\nrpc\n".encode())
