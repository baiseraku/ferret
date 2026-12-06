#!/bin/bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
REPO="$(cd "$ROOT/.." && pwd)"
MODULE_CACHE="$REPO/.cache/swift-module-cache"
mkdir -p "$ROOT/build/tests" "$MODULE_CACHE"

sources=()
for source in "$ROOT"/src/*.swift; do
  if [ "${source##*/}" != "main.swift" ]; then
    sources+=("$source")
  fi
done
/usr/bin/swiftc -target "$(uname -m)-apple-macos13.0" -warnings-as-errors \
  -module-cache-path "$MODULE_CACHE" "${sources[@]}" "$ROOT"/tests/*.swift \
  -o "$ROOT/build/tests/WorkspaceTests" -framework Cocoa -framework Network -framework PDFKit -framework WebKit -framework Quartz

cd "$REPO"
/usr/bin/python3 -B - "$ROOT/build/tests/WorkspaceTests" "$@" <<'PY'
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

repo = Path.cwd()
for folder in ("app/src", "app/tests", "scripts"):
    for path in (repo / folder).rglob("*"):
        if path.suffix in (".swift", ".py") and not path.is_symlink() and path.is_file():
            source = path.read_bytes()
            source.decode("utf-8")
            if len(source) > 20_000:
                raise SystemExit(f"{path.relative_to(repo)}: {len(source)} B > 20,000 B")

with TemporaryDirectory(prefix="test-home-", dir=repo / ".cache") as directory:
    home = Path(directory).resolve()
    temporary = home / "tmp"
    temporary.mkdir()
    env = {"HOME": str(home), "CFFIXED_USER_HOME": str(home), "TMPDIR": str(temporary),
           "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "en_US.UTF-8", "FERRET_ROOT": str(repo)}
    swift = subprocess.run(sys.argv[1:], env=env)
    if swift.returncode or len(sys.argv) > 2:
        raise SystemExit(swift.returncode)
    python = subprocess.run([sys.executable, "-B", "-m", "unittest", "discover",
                             "-s", "app/tests", "-p", "test_*.py"], env=env)
    raise SystemExit(python.returncode)
PY
