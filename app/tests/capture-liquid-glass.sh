#!/bin/bash
set -euo pipefail
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
OUT="$REPO/.cache/ui-liquid-glass"
cd "$REPO"
if [ "${1:-}" = "--offscreen" ]; then
  exec /bin/bash app/scripts/test.sh --preview-liquid-glass "$OUT/offscreen"
fi
exec /bin/bash app/scripts/test.sh --capture-liquid-glass "$OUT"
