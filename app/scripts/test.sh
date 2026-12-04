#!/bin/bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
REPO="$(cd "$ROOT/.." && pwd)"
mkdir -p "$ROOT/build/tests"

# 全量类型检查：任何新增或修改的 app/src/*.swift 都必须能通过编译。
/usr/bin/swiftc -typecheck "$ROOT"/src/*.swift -framework Cocoa -framework Network

/usr/bin/swiftc "$ROOT/src/SystemSupport.swift" "$ROOT/src/Configuration.swift" \
  "$ROOT/src/WorkspaceClient.swift" "$ROOT/src/ServerConfigPlan.swift" \
  "$ROOT/src/ProxyHealth.swift" "$ROOT/src/ProxyProbe.swift" "$ROOT/src/ProxyRefreshPlan.swift" \
  "$ROOT/src/QuotaProcess.swift" "$ROOT/src/QuotaSanitizer.swift" "$ROOT/src/QuotaClient.swift" \
  "$ROOT/src/QuotaMiniMax.swift" "$ROOT/src/QuotaFormatting.swift" "$ROOT/src/QuotaCardView.swift" "$ROOT/src/MiniMaxQuotaCardView.swift" \
  "$ROOT/src/FerretIcon.swift" "$ROOT/src/StatusBarPopover.swift" "$ROOT/src/PopoverHeaderView.swift" "$ROOT/src/QuotaPopoverContent.swift" "$ROOT/src/Theme.swift" "$ROOT/src/ButtonCell.swift" "$ROOT/src/ConnectionBarView.swift" "$ROOT/src/UIComponents.swift" \
  "$ROOT/tests/WorkspaceTests.swift" "$ROOT/tests/ProxyHealthTests.swift" \
  "$ROOT/tests/ProxyHealthRouteTests.swift" "$ROOT/tests/ProxyHealthProbeTests.swift" \
  "$ROOT/tests/QuotaTests.swift" "$ROOT/tests/QuotaReviewTests.swift" "$ROOT/tests/ServerPruneTests.swift" \
  "$ROOT/tests/PopoverLayoutTests.swift" "$ROOT/tests/MiniMaxQuotaTests.swift" \
  -o "$ROOT/build/tests/WorkspaceTests" -framework Cocoa -framework Network
"$ROOT/build/tests/WorkspaceTests"

cd "$REPO"
/usr/bin/python3 -B -m unittest discover -s app/tests -p 'test_*.py'
