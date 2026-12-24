"""Install the local Herdr launch entries and keep a backup of changed configuration."""
import json
import os
from pathlib import Path
import shutil
import tempfile
import uuid

SKILL = Path(__file__).resolve().parents[1]
LAUNCHER = Path("/Applications/Ferret.app/Contents/Resources/codex_switch/agent_launcher.py")
PROGRAMS = {"codex": "codex", "antigravity": "agy", "mcode": "mcode"}


def install(home, launcher=LAUNCHER):
    if not launcher.is_file():
        raise ValueError("请先安装包含 agent_launcher.py 的 Ferret")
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
        if "command: " + " ".join(command + ["--herdr-template"]) not in source.read_text().splitlines():
            raise ValueError(f"{agent} 模板与 Ferret 启动器不一致")
        files[templates / source.name] = source.read_bytes()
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
