#!/bin/bash
# 编译 Ferret.app（Swift + AppKit，无需 Xcode 工程）
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
REPO="$(cd "${ROOT}/.." && pwd)"
APP="${ROOT}/build/Ferret.app"
STAGE="${ROOT}/build/Ferret.staging.$$.app"
MODULE_CACHE="${REPO}/.cache/swift-module-cache"
TARGET="$(uname -m)-apple-macos13.0"
mkdir -p "${ROOT}/build" "${MODULE_CACHE}"

# 干净暂存包：升级后不会残留旧资源。
rm -rf "${STAGE}"
mkdir -p "${STAGE}/Contents/MacOS" "${STAGE}/Contents/Resources"
/usr/bin/swiftc -O -target "${TARGET}" -warnings-as-errors -module-cache-path "${MODULE_CACHE}" \
  "${ROOT}"/src/*.swift -o "${STAGE}/Contents/MacOS/Ferret" \
  -framework Cocoa -framework Network -framework PDFKit -framework WebKit -framework Quartz

# 图标：没有 assets/AppIcon.icns 时先生成
mkdir -p "${ROOT}/assets"
if [ ! -f "${ROOT}/assets/AppIcon.icns" ]; then
  /usr/bin/swiftc -O "${ROOT}/scripts/makeicon.swift" -o "${ROOT}/build/makeicon"
  "${ROOT}/build/makeicon" "${ROOT}/build/AppIcon.iconset"
  /usr/bin/iconutil -c icns "${ROOT}/build/AppIcon.iconset" -o "${ROOT}/assets/AppIcon.icns"
fi
cp "${ROOT}/assets/AppIcon.icns" "${STAGE}/Contents/Resources/AppIcon.icns"

/usr/bin/rsync -a --exclude '__pycache__' --exclude '*.pyc' \
  "${ROOT}/../scripts/remote_mcp/" "${STAGE}/Contents/Resources/remote_mcp/"
/usr/bin/rsync -a --exclude '__pycache__' --exclude '*.pyc' \
  "${ROOT}/../scripts/preview_mcp/" "${STAGE}/Contents/Resources/preview_mcp/"
/usr/bin/rsync -a --exclude '__pycache__' --exclude '*.pyc' \
  "${ROOT}/../scripts/remote_plugin/" "${STAGE}/Contents/Resources/remote_plugin/"
[ -d "${ROOT}/../scripts/quota" ] || { echo "缺少 scripts/quota，拒绝发布" >&2; exit 1; }
/usr/bin/rsync -a --exclude '__pycache__' --exclude '*.pyc' --exclude 'test_*.py' --exclude 'tests/' \
  "${ROOT}/../scripts/quota/" "${STAGE}/Contents/Resources/quota/"
[ -f "${STAGE}/Contents/Resources/quota/cli.py" ] || { echo "quota/cli.py 未打包，拒绝发布" >&2; exit 1; }
[ -d "${ROOT}/../scripts/codex_switch" ] || { echo "缺少 scripts/codex_switch，拒绝发布" >&2; exit 1; }
/usr/bin/rsync -a --exclude '__pycache__' --exclude '*.pyc' --exclude 'test_*.py' --exclude 'tests/' \
  "${ROOT}/../scripts/codex_switch/" "${STAGE}/Contents/Resources/codex_switch/"
t3_bin="${STAGE}/Contents/Resources/codex_switch/t3-bin"
mkdir -p "$t3_bin"
for agent in codex agy claude mcode; do
  /usr/bin/install -m 755 "$ROOT/../scripts/codex_switch/t3_entry.sh" "$t3_bin/$agent"
done
for module in __init__ mode t3_idle t3code vault quota_probe sessions notify launcher agent_launcher agent_history agent_supervisor mcode_session dormancy helper_options helper_checks session_hook login_flow cli; do
  [ -f "${STAGE}/Contents/Resources/codex_switch/${module}.py" ] || { echo "codex_switch/${module}.py 未打包" >&2; exit 1; }
done
/usr/bin/rsync -a --exclude '__pycache__' --exclude '*.pyc' \
  "${REPO}/scripts/codex_mcp/" "${STAGE}/Contents/Resources/codex_mcp/"
/usr/bin/rsync -a --exclude '__pycache__' --exclude '*.pyc' \
  "${REPO}/scripts/manage_mcp/" "${STAGE}/Contents/Resources/manage_mcp/"
mkdir -p "${STAGE}/Contents/Resources/docs"
/usr/bin/rsync -a --exclude '__pycache__' --exclude '*.pyc' --exclude '.DS_Store' \
  "${REPO}/docs/skills/" "${STAGE}/Contents/Resources/skills/"
for skill in ferret-manage ferret-preview ferret-helpers ferret-remote herdr-helper; do
  test -s "${STAGE}/Contents/Resources/skills/${skill}/SKILL.md"
done
test -s "${STAGE}/Contents/Resources/skills/herdr-helper/scripts/launch.py"
cp "${REPO}/README.md" "${STAGE}/Contents/Resources/docs/"
test -s "${STAGE}/Contents/Resources/skills/herdr-helper/scripts/install.py"
cp "${REPO}/docs/NEW_MAC.md" "${STAGE}/Contents/Resources/docs/"
cp "${REPO}/docs/FERRET_GUIDE.md" "${STAGE}/Contents/Resources/docs/"
cp "${REPO}/docs/AGENT_ADAPTERS.md" "${STAGE}/Contents/Resources/docs/"
for doc in docs/NEW_MAC.md docs/README.md docs/FERRET_GUIDE.md docs/AGENT_ADAPTERS.md skills/ferret-preview/SKILL.md; do
  [ -f "${STAGE}/Contents/Resources/${doc}" ] || { echo "${doc} 未打包" >&2; exit 1; }
done

AGENTS="${STAGE}/Contents/Resources/remote_mcp/agents"
for module in __init__ base registry native_components hook_protocol quota_component manage_component preview_component features manager cli config_io antigravity codex dsh minimax zcode legacy_magpie legacy_projections; do
  [ -f "${AGENTS}/${module}.py" ] || { echo "agents/${module}.py 未打包" >&2; exit 1; }
done
for module in __init__ json_config toml_config yaml_config; do
  [ -f "${AGENTS}/formats/${module}.py" ] || { echo "agents/formats/${module}.py 未打包" >&2; exit 1; }
done
[ ! -e "${STAGE}/Contents/Resources/remote_mcp/magpie_bridge.py" ] || { echo "旧 Magpie bridge 资源残留" >&2; exit 1; }
[ -f "${STAGE}/Contents/Resources/remote_plugin/hooks/hook_protocols.py" ] || { echo "Hook 协议未打包" >&2; exit 1; }
(
  cd "${STAGE}/Contents/Resources"
  /usr/bin/python3 -E -s -B -c '
import quota.cli
import codex_mcp.server
import codex_mcp.herdr_ids
import codex_switch.cli
import codex_switch.vault
import codex_switch.quota_probe
import codex_switch.sessions
import codex_switch.notify
import codex_switch.launcher
import codex_switch.agent_launcher
import codex_switch.helper_checks
import codex_switch.session_hook
import codex_switch.login_flow
import preview_mcp.server
import manage_mcp.server
import remote_mcp.agents.preview_component
import remote_mcp.agents.legacy_magpie
import remote_mcp.workspace_cli
import remote_plugin.hooks.hook_guard
from remote_mcp.agents.registry import hook_protocols

assert hook_protocols()
'
)

cat > "${STAGE}/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>Ferret</string>
  <key>CFBundleDisplayName</key><string>Ferret</string>
  <key>CFBundleIdentifier</key><string>local.ferret.app</string>
  <key>CFBundleExecutable</key><string>Ferret</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>1.0.1</string>
  <key>CFBundleVersion</key><string>2</string>
  <key>LSMinimumSystemVersion</key><string>13.0</string>
  <!-- Qwen relay currently exposes HTTP only. Keep ATS enabled for all other hosts. -->
  <key>NSAppTransportSecurity</key>
  <dict>
    <key>NSExceptionDomains</key>
    <dict>
      <key>8.138.175.116</key>
      <dict><key>NSExceptionAllowsInsecureHTTPLoads</key><true/></dict>
    </dict>
  </dict>
  <key>NSHighResolutionCapable</key><true/>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundleIconName</key><string>AppIcon</string>
</dict>
</plist>
PLIST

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

[ ! -e "${STAGE}/Contents/Resources/session_manager" ] || { echo "旧 session_manager 资源残留" >&2; exit 1; }
# 签名与校验全部在暂存包完成。
/usr/bin/codesign --force --deep --sign - "${STAGE}" 2>&1 | tail -1
/usr/bin/codesign --verify --deep --strict "${STAGE}"

if [ -d "${APP}" ]; then
  # 同卷原子交换：成功后 STAGE 保存换出的旧包，APP 是新包。
  if ! atomic_swap "${STAGE}" "${APP}"; then
    echo "原子交换失败；旧包仍在 ${APP}，新包保留在 ${STAGE}" >&2
    exit 1
  fi
  if ! /usr/bin/codesign --verify --deep --strict "${APP}"; then
    if atomic_swap "${STAGE}" "${APP}"; then
      echo "最终验签失败，已恢复旧包；新包保留在 ${STAGE}" >&2
    else
      echo "最终验签失败且回滚失败；旧包在 ${STAGE}，新包在 ${APP}" >&2
    fi
    exit 1
  fi
  rm -rf "${STAGE}"
else
  # 首次发布只用一次同卷重命名。
  if ! mv "${STAGE}" "${APP}"; then
    echo "首次发布失败；新包保留在 ${STAGE}" >&2
    exit 1
  fi
  if ! /usr/bin/codesign --verify --deep --strict "${APP}"; then
    if mv "${APP}" "${STAGE}"; then
      echo "最终验签失败，新包保留在 ${STAGE}" >&2
    else
      echo "最终验签失败且无法移回；新包在 ${APP}" >&2
    fi
    exit 1
  fi
fi
echo "已构建: ${APP}"
