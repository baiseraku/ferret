"""Shared collaboration selection for account and dashboard commands."""
import json
from pathlib import Path


def selected_mode():
    try:
        cfg = json.loads((Path.home() / "Library/Application Support/Ferret/config.json").read_text())
        mode = cfg.get("collaborationMode")
        if mode in ("native", "desktop", "herdr", "t3code"):
            return mode
        prefs = cfg["agentFeatures"]["codexAgent"]
        return "desktop" if prefs.get("codex", {}).get("enabled") is True else "herdr"
    except (OSError, KeyError, ValueError, TypeError, AttributeError):
        return "herdr"
