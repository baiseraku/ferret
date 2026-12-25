"""Switch the dashboard and native helper integrations as one file transaction."""
import hashlib

from . import features, t3code
from .base import REPO_SCRIPTS
from .config_io import AgentError, Transaction, json_bytes, json_object, lock
from .preview_component import PreviewComponent


class DesktopHelpers(PreviewComponent):
    feature = "codexAgent"
    name = "ferret-helpers"
    title = "桌面协作"
    relative_script = "codex_mcp/server.py"


def skill_root():
    bundled = REPO_SCRIPTS / "skills"
    return bundled if bundled.is_dir() else REPO_SCRIPTS.parent / "docs/skills"


def skill_file(tx, path, source, enabled, *, preserve_custom=False):
    content = source.read_bytes()
    current = tx.read(path)
    known = {
        "ferret-preview/SKILL.md": {"6d91c9b9968527756e3e8d4b07d74875d7fec167f0177554aef8074380f82959"},
        "ferret-helpers/SKILL.md": {
            "3aaa244cf6167e1f0262ad889ff2dc931b0dea08ded99bef88c6c9733a973644",
            "845c50152a7ad9b0f5d649795967fcefe6eb3becb34481f39eedbfcbdadab80e",
            "e66738b2e8422527d711641dcec28093616357df0bfc1ca2df9f52208b33c5a0",
        },
        "ferret-codex/SKILL.md": {"b98530e8a79b15e5e22b9ca1bae1c11ebf66ced525e7a65cc5c8f23a98d0ce6a"},
        "herdr-helper/SKILL.md": {
            "f35e6fa4bf1569f4bf92a2edffe21be77eeda5701b0760e9018d0ae6b24e13f6",
            "04e90c72b26b39a4fda227f78159bf5de4079e8180b5b765fe7e3c014e155ad7",
            "5733e5503f833b4eb738e2c5819e109330e269c069e396fe9d9e9cb0e28d4f66",
            "3935565e80acdb03a7bf920e5975befa29d29a595b9d8fecf52c4bb006d564fa",
        },
        "scripts/launch.py": {
            "1c4aeb12209d789cf8d062a1241c7074e283dc9b731481f07037945062733bac",
            "47517465e116c954335792d19b4f23a510b4d7fb90eeaaeb528eecea3f3a7a15",
            "ba09f1cdf684ececc4aeb55976b8b32160d0d78bc89aebbfc82fc0f3f6d3e37f",
            "2944b19d7c204a66ce7cb498e5541b1940f50e893a5e36bdcc19d1c28d631566",
            "e897625709416b69636123e90ebcf085883f2b6ca6ce19cf05fdaa50add1eb23",
            "442db01cc1ace69a0913f3b47562287be6bff9ef1c01a23163688d621e947e5f",
        },
        "scripts/install.py": {
            "29cca438d49b69713814cd59918caea9f1bec5bf2ad0bbfb7ffbcdec058e284f",
        },
        "templates/agy.md": {
            "0555f8d8c36cd9b13cdd115e3d3b420c2ff1cd2af5bd386ed73d8a99fcda0f25",
        },
        "templates/codex.md": {
            "0d320542e960d8f49298dfb74f3fe9dd01607e6e03f6bcefadd666365f1651ed",
        },
        "templates/mcode.md": {
            "a4574f9b6fcae017f215d9e39273d921afb280d764c5623a45e7a720d9cb2da7",
        },
    }
    if current not in (None, content) and hashlib.sha256(current).hexdigest() not in known.get(
            f"{path.parent.name}/{path.name}", ()):
        if preserve_custom:
            return
        raise AgentError("CONFLICT", f"{path.parent.name}/{path.name} 有本地修改，请先备份并核对。")
    tx.write(path, content if enabled else None)


def remove_old_helpers(tx, home, component):
    # Remove only known Ferret entries, preserving unrelated and customized registrations.
    from .formats.json_config import JsonEntry

    folder = home / ".gemini/config"
    path = folder / "mcp_config.json"
    servers = json_object(tx.read(path)).get("mcpServers", {})
    for name in ("ferret-helpers", "ferret-codex"):
        if isinstance(servers, dict) and component.owns(servers.get(name)):
            JsonEntry(path, ("mcpServers",), name, component.value(), component.owns).revise(tx, False)
        old = folder / "skills" / name / "SKILL.md"
        if tx.read(old) is not None:
            skill_file(tx, old, skill_root() / "ferret-helpers/SKILL.md", False, preserve_custom=True)


LEGACY_LAUNCHER = "/Applications/Ferret.app/Contents/Resources/codex_switch/agent_launcher.py"


def _uses_legacy_launcher(raw):
    if raw is None:
        return False
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return any(line.startswith("command:") and LEGACY_LAUNCHER in line for line in text.splitlines())


def _migrate_programs(tx, home, launcher):
    menu = home / ".config/herdr-app/programs.json"
    raw = tx.read(menu)
    if raw is None:
        return
    try:
        data = json_object(raw)
    except (ValueError, AgentError):
        return
    programs = data.get("programs")
    if not isinstance(programs, dict):
        return
    changed = False
    for entry in programs.values():
        if not isinstance(entry, dict):
            continue
        cmd = entry.get("run")
        if isinstance(cmd, list) and any(item == LEGACY_LAUNCHER for item in cmd):
            entry["run"] = [launcher if item == LEGACY_LAUNCHER else item for item in cmd]
            changed = True
    if changed:
        tx.write(menu, json_bytes(data))


def skills(tx, home, mode, agy, codex_home):
    shared = home / ".agents/skills"
    root = skill_root()
    helper = "ferret-helpers/SKILL.md"
    skill_file(tx, shared / helper, root / helper, False)
    skill_file(tx, codex_home / "skills" / helper, root / helper, mode == "desktop")
    targets = [shared / "herdr-helper"]
    local = home / ".gemini/config/skills/herdr-helper"
    if agy and not (local.is_symlink() and local.resolve() == targets[0].resolve()):
        targets.append(local)
    source = root / "herdr-helper"
    # Keep scripts at their stable paths for sessions already in progress.
    if mode == "herdr":
        launcher = str(home / ".config/herdr-app/mods/studio/runtime/agent_launcher.py")
        for relative in ("scripts/install.py", "scripts/launch.py", "templates/codex.md",
                         "templates/agy.md", "templates/mcode.md"):
            file = source / relative
            for target in targets:
                skill_file(tx, target / relative, file, True)
            if file.suffix == ".md":
                template = home / ".config/herdr-core/templates" / file.name
                existing = tx.read(template)
                if existing is None or _uses_legacy_launcher(existing):
                    rendered = file.read_text(encoding="utf-8").replace("{LAUNCHER}", launcher)
                    tx.write(template, rendered.encode("utf-8"))
        _migrate_programs(tx, home, launcher)
    for target in targets:
        skill_file(tx, target / "SKILL.md", source / "SKILL.md", mode == "herdr")


def switch(mode, manager=None, *, stop_core=None):
    from .manager import Manager

    if mode not in ("native", "desktop", "herdr", "t3code"):
        raise ValueError("未知协作模式")
    manager = manager or Manager()
    desktop = mode == "desktop"
    home = manager.context.home
    codex = manager.adapters["codex"]
    agy = manager.adapters["antigravity"]
    with lock(manager.lock_path):
        tx = Transaction()
        previous = tx.read(manager.config_path)
        cfg = json_object(previous)
        if not {"sshHost", "desktopHost"}.intersection(cfg):
            cfg.setdefault("servers", [])
        installed = agy.detect()
        if desktop:
            from codex_mcp.client import executable
            executable()
        component = DesktopHelpers(codex, codex._mcp_target)
        component.revise(tx, "global", home, desktop)
        remove_old_helpers(tx, home, component)
        if mode == "t3code" or cfg.get("collaborationMode") == "t3code":
            t3code.revise(tx, home, mode == "t3code")
        cfg["collaborationMode"] = mode
        skills(tx, home, mode, installed, manager.context.user_dir(".codex", "CODEX_HOME"))
        pref = features.preference(cfg, codex.id, component.feature, "global")
        features.update(cfg, component.feature, codex.id, dict(pref, enabled=desktop, scope="global"))
        features.records(cfg, component.feature).pop(agy.id, None)
        backup = manager.config_path.with_name("config.json.bak")
        if previous is not None and tx.read(backup) is None:
            tx.write(backup, previous)
        if cfg != json_object(previous):
            tx.write(manager.config_path, json_bytes(cfg))
        tx.commit()
        # Never interrupt terminals if config validation or commit failed.
        result = dict(mode=mode)
        if mode != "herdr" and stop_core is not None:
            result["coreStop"] = stop_core()
        return result
