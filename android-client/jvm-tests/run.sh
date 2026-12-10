#!/usr/bin/env bash
# Compiles the pure-Kotlin logic (no Android classes) with kotlinc and runs the checks on any JVM.
# Usage:  KOTLINC=/path/to/kotlinc ./run.sh      (regenerate interop.json with gen_interop.py after protocol changes)
set -euo pipefail
cd "$(dirname "$0")"
SRC=../app/src/main/java/com/remotelink
KOTLINC="${KOTLINC:-kotlinc}"
"$KOTLINC" -nowarn -d /tmp/rl-logic.jar LogicTests.kt "$SRC/session/EndpointRecord.kt" "$SRC/session/HostUi.kt" "$SRC/remote/ViewportMath.kt"
java -cp /tmp/rl-logic.jar:"$(dirname "$KOTLINC")/../lib/kotlin-stdlib.jar" LogicTestsKt
