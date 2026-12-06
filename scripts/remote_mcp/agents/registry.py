"""The only list of integrated Agent types."""

from pathlib import Path

from .antigravity import AntigravityAdapter
from .base import Context, HOOK_REL, REPO_SCRIPTS, SERVER_REL
from .codex import CodexAdapter
from .dsh import DSHAdapter
from .minimax import MiniMaxAdapter
from .zcode import ZCodeAdapter


REGISTRY = (AntigravityAdapter, CodexAdapter, DSHAdapter, MiniMaxAdapter, ZCodeAdapter)


def adapters(context):
    return {adapter.id: adapter for adapter in (factory(context) for factory in REGISTRY)}


def quota_adapters(home, env):
    enabled = (agent.quota_component for agent in adapters(_context(home, env)).values() if agent.supports_quota)
    return {quota.quota_id: quota for quota in sorted(enabled, key=lambda item: (item.quota_order, item.quota_id))}


def hook_protocols():
    return {agent.id: agent.hook_component.protocol for agent in adapters(_context(Path("/"), {})).values()
            if agent.hook_component is not None}


def _context(home, env):
    return Context(home, env, REPO_SCRIPTS / SERVER_REL, REPO_SCRIPTS / HOOK_REL)
