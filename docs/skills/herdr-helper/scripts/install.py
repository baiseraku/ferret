"""Install local Herdr launch entries pointing to Herdr Studio's runtime launcher."""
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import uuid

SKILL = Path(__file__).resolve().parents[1]
RESOURCES = Path("/Applications/Ferret.app/Contents/Resources")
PROGRAMS = {"codex": "codex", "antigravity": "agy", "mcode": "mcode"}


def default_launcher(home):
    override = os.environ.get("HERDR_STUDIO_RUNTIME_CTL")
    if override:
        candidate = Path(override).expanduser().with_name("agent_launcher.py")
        if candidate.is_file():
            return candidate
    if str(RESOURCES) not in sys.path and RESOURCES.is_dir():
        sys.path.insert(0, str(RESOURCES))
    try:
        from codex_switch import studio_client
        found = studio_client.launcher_path()
        if found and found.is_file():
            return found
    except Exception:
        pass
    return home / ".config/herdr-app/mods/studio/runtime/agent_launcher.py"


def install(home, launcher=None):
    launcher = Path(launcher) if launcher is not None else default_launcher(home)
    if not launcher.is_file():
        raise ValueError("请先安装包含 runtime/agent_launcher.py 的 Herdr Studio")
    config = home / ".config"
    menu = config / "herdr-app/programs.json"
    templates = config / "herdr-core/templates"
    saved = home / "Library/Application Support/Ferret/SkillBackups" / ("herdr-" + uuid.uuid4().hex)
    data = json.loads(menu.read_text()) if menu.exists() else {}
    programs = data.setdefault("programs", {})
    files = {}
    for key, agent in PROGRAMS.items():
        command = ["/usr/bin/python3", "-I", "-B", str(launcher), agent]
        source = SKILL / "templates" / (agent + ".md")
        rendered = source.read_text().replace("{LAUNCHER}", str(launcher))
        if "command: " + " ".join(command + ["--herdr-template"]) not in rendered.splitlines():
            raise ValueError(f"{agent} 模板与 Studio 启动器不一致")
        files[templates / source.name] = rendered.encode("utf-8")
        programs.setdefault(key, {})["run"] = command
    files[menu] = (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode()
    changed = {}
    for path, raw in files.items():
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise ValueError(f"配置路径冲突 {path}")
        if path.exists():
            if path.read_bytes() == raw:
                continue
            saved.mkdir(mode=0o700, parents=True, exist_ok=True)
            shutil.copy2(path, saved / path.name)
        changed[path] = raw
    for path, raw in changed.items():
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
            f.write(raw)
        os.replace(f.name, path)
    return len(changed)


if __name__ == "__main__":
    print("更新 Herdr 配置文件数", install(Path.home()))
