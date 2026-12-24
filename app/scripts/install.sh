#!/bin/bash
# 安装到 /Applications：备份旧包，同卷原子交换，失败保留恢复路径。
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SRC="${ROOT}/build/Ferret.app"
DST="/Applications/Ferret.app"
STAMP="$(date '+%Y%m%d-%H%M%S')"
BACKUP="${ROOT}/.cache/backup/Ferret.app-${STAMP}"
STAGE="/Applications/.Ferret.staging.$$"
PROTECT_STAGE=0
cleanup() {
  if [ "${PROTECT_STAGE}" -eq 0 ]; then rm -rf "${STAGE}"; fi
}
trap cleanup EXIT
mkdir -p "${ROOT}/.cache/backup"
[ -d "${SRC}" ] || { echo "缺少 ${SRC}，先运行 app/scripts/build.sh" >&2; exit 1; }

atomic_swap() {
  /usr/bin/python3 - "$1" "$2" <<'PY'
import ctypes, os, sys
libc = ctypes.CDLL(None, use_errno=True)
fn = libc.renameatx_np
fn.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
fn.restype = ctypes.c_int
if fn(-2, os.fsencode(sys.argv[1]), -2, os.fsencode(sys.argv[2]), 2) != 0:
    err = ctypes.get_errno()
    sys.stderr.write("renameatx_np: " + os.strerror(err) + "\n")
    sys.exit(1)
PY
}

rm -rf "${STAGE}"
ditto "${SRC}" "${STAGE}"
required_files=(
  "${STAGE}/Contents/Resources/AppIcon.icns"
  "${STAGE}/Contents/Resources/remote_plugin/.claude-plugin/plugin.json"
  "${STAGE}/Contents/Resources/quota/cli.py"
  "${STAGE}/Contents/Resources/codex_switch/studio_client.py"
  "${STAGE}/Contents/Resources/codex_switch/helper_checks.py"
  "${STAGE}/Contents/Resources/skills/herdr-helper/scripts/launch.py"
  "${STAGE}/Contents/Resources/skills/herdr-helper/SKILL.md"
  "${STAGE}/Contents/Resources/skills/ferret-manage/SKILL.md"
  "${STAGE}/Contents/Resources/skills/ferret-remote/SKILL.md"
  "${STAGE}/Contents/Resources/skills/ferret-helpers/SKILL.md"
  "${STAGE}/Contents/Resources/skills/ferret-preview/SKILL.md"
  "${STAGE}/Contents/Resources/codex_mcp/dashboard.py"
  "${STAGE}/Contents/Resources/codex_mcp/dashboard_boards.py"
  "${STAGE}/Contents/Resources/codex_mcp/peer_links.py"
  "${STAGE}/Contents/Resources/codex_mcp/board.py"
  "${STAGE}/Contents/Resources/codex_mcp/herdr_board.py"
  "${STAGE}/Contents/Resources/codex_mcp/herdr_ids.py"
  "${STAGE}/Contents/Resources/codex_switch/helper_options.py"
  "${STAGE}/Contents/Resources/remote_mcp/server.py"
  "${STAGE}/Contents/Resources/remote_mcp/mirror_bridge.py"
  "${STAGE}/Contents/Resources/preview_mcp/server.py"
  "${STAGE}/Contents/Resources/manage_mcp/server.py"
)
for required_path in "${required_files[@]}"; do
  [ -s "${required_path}" ] || { echo "安装包缺少必选文件: ${required_path}" >&2; exit 1; }
done
[ -d "${STAGE}/Contents/Resources/remote_mcp" ] || { echo "安装包缺少必选目录: ${STAGE}/Contents/Resources/remote_mcp" >&2; exit 1; }
/usr/bin/codesign --force --deep --sign - "${STAGE}" >/dev/null 2>&1
/usr/bin/codesign --verify --deep --strict "${STAGE}"
diff -qr "${SRC}/Contents/Resources" "${STAGE}/Contents/Resources"

if [ -d "${DST}" ]; then
  ditto "${DST}" "${BACKUP}"
  echo "已备份旧包: ${BACKUP}"
  PROTECT_STAGE=1
  if ! atomic_swap "${STAGE}" "${DST}"; then
    echo "原子交换失败；正式包仍在 ${DST}，新包保留在 ${STAGE}" >&2
    exit 1
  fi
  if ! /usr/bin/codesign --verify --deep --strict "${DST}"; then
    if atomic_swap "${STAGE}" "${DST}"; then
      echo "安装后校验失败，已恢复旧包；新包保留在 ${STAGE}，备份 ${BACKUP}" >&2
    else
      echo "安装后校验失败且回滚失败；旧包在 ${STAGE}，新包在 ${DST}，备份 ${BACKUP}" >&2
    fi
    exit 1
  fi
  rm -rf "${STAGE}"
else
  PROTECT_STAGE=1
  if ! mv "${STAGE}" "${DST}"; then
    echo "首次安装失败；新包保留在 ${STAGE}" >&2
    exit 1
  fi
  if ! /usr/bin/codesign --verify --deep --strict "${DST}"; then
    if mv "${DST}" "${STAGE}"; then
      echo "安装后校验失败，新包保留在 ${STAGE}" >&2
    else
      echo "安装后校验失败且无法移回；新包在 ${DST}" >&2
    fi
    exit 1
  fi
fi
trap - EXIT
echo "安装完成: ${DST}"
