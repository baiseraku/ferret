#!/bin/bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
mkdir -p "$ROOT/build/tests"
/usr/bin/swiftc "$ROOT/src/TunnelTraffic.swift" "$ROOT/src/TrafficCurve.swift" "$ROOT/tests/TunnelTrafficTests.swift" -o "$ROOT/build/tests/TunnelTrafficTests"
"$ROOT/build/tests/TunnelTrafficTests" "$@"
/usr/bin/swiftc "$ROOT/src/SystemSupport.swift" "$ROOT/src/Configuration.swift" "$ROOT/src/WorkspaceClient.swift" \
  "$ROOT/src/TunnelStatus.swift" "$ROOT/src/TunnelTraffic.swift" \
  "$ROOT/tests/WorkspaceTests.swift" -o "$ROOT/build/tests/WorkspaceTests" -framework Cocoa
"$ROOT/build/tests/WorkspaceTests"
/usr/bin/swiftc "$ROOT/src/SystemSupport.swift" "$ROOT/src/Configuration.swift" "$ROOT/src/WorkspaceClient.swift" \
  "$ROOT/src/TunnelStatus.swift" "$ROOT/src/TunnelTraffic.swift" "$ROOT/src/SessionClient.swift" \
  "$ROOT/src/SessionDeletionPlan.swift" \
  "$ROOT/tests/SessionManagerTests.swift" "$ROOT/tests/SessionManagerRound4Tests.swift" -o "$ROOT/build/tests/SessionManagerTests" -framework Cocoa
"$ROOT/build/tests/SessionManagerTests"
/usr/bin/swiftc "$ROOT/src/AntigravityProxy.swift" "$ROOT/src/ShellProxyBlock.swift" \
  "$ROOT/tests/AntigravityTests.swift" -o "$ROOT/build/tests/AntigravityTests"
"$ROOT/build/tests/AntigravityTests"
