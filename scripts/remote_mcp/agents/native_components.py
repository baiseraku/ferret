"""Composable adapters for native MCP and Hook targets."""

import shlex

from .base import HOOK_REL, MCP, PYTHON, REPO_SCRIPTS, SCOPES, SERVER_REL
from .hook_protocol import StandardHookProtocol


class NativeConfigComponent:
    def __init__(self, agent, target, *, scopes=SCOPES, prepare=None):
        self.agent = agent
        self.target = target
        self.scopes = scopes
        self.prepare = prepare

    def active(self, transaction, scope, root):
        target = self.target(scope, root, transaction)
        return target is not None and target.active(transaction)

    def revise(self, transaction, scope, root, enabled):
        target = self.target(scope, root, transaction)
        if self.prepare is not None:
            self.prepare(transaction, scope, root, enabled, target)
        if target is not None:
            target.revise(transaction, enabled)


class MCPComponent(NativeConfigComponent):
    feature = "remote"
    name = MCP
    title = "远程工作区"
    relative_script = SERVER_REL

    @property
    def script(self):
        if self.relative_script == SERVER_REL:
            return self.agent.context.mcp_script
        return REPO_SCRIPTS / self.relative_script

    def value(self, **extra):
        return {**extra, "command": PYTHON, "args": ["-u", str(self.script)]}

    def owns(self, entry):
        if not isinstance(entry, dict) or entry.get("command") != PYTHON:
            return False
        args = entry.get("args")
        if (not isinstance(args, list) or len(args) != 2 or args[0] != "-u"
                or not isinstance(args[1], str)
                or args[1] not in self.agent.context.script_paths(self.relative_script, self.script)):
            return False
        return all(key in ("command", "args", "type", "transport", "serverName")
                   for key in entry)


class HookComponent(NativeConfigComponent):
    def __init__(self, agent, target, *, scopes=SCOPES, prepare=None, protocol=None, trust_scopes=()):
        super().__init__(agent, target, scopes=scopes, prepare=prepare)
        self.protocol = protocol if protocol is not None else StandardHookProtocol()
        self.trust_scopes = trust_scopes

    def args(self):
        return ["-u", str(self.agent.context.hook_script), "--client", self.agent.id]

    def command(self):
        return shlex.join([PYTHON, *self.args()])

    def owns(self, handler, *, allow_old=False):
        if not isinstance(handler, dict) or handler.get("type") not in ("command", "process"):
            return False
        command = handler.get("command")
        if not isinstance(command, str):
            return False
        if handler["type"] == "process":
            argv = handler.get("args")
            if not isinstance(argv, list):
                return False
            argv = [command, *argv]
        else:
            try:
                argv = shlex.split(command)
            except ValueError:
                return False
        script_paths = self.agent.context.script_paths(HOOK_REL, self.agent.context.hook_script)
        if len(argv) == 5 and argv[:2] == [PYTHON, "-u"]:
            return (isinstance(argv[2], str) and argv[2] in script_paths
                    and argv[3:] == ["--client", self.agent.id])
        return (allow_old and len(argv) == 4 and argv[0] == PYTHON
                and isinstance(argv[1], str) and argv[1] in script_paths
                and argv[2:] == ["--client", self.agent.id])

    def groups(self, matcher, **options):
        command = {"type": "command", "command": self.command(), **options}
        return {
            "SessionStart": {"hooks": [command]},
            "PreToolUse": {"matcher": matcher, "hooks": [command]},
        }
