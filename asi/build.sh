#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

REQUIRE_ZIG=0
if [[ "${1:-}" == "--require-zig" ]]; then
    REQUIRE_ZIG=1
fi

OUT_ASI="bin/HelixSRDeckyBridge.asi"

ZIG_BIN=""
if [[ -n "${ZIG:-}" && -x "${ZIG}" ]]; then
    ZIG_BIN="${ZIG}"
elif command -v zig >/dev/null 2>&1; then
    ZIG_BIN="$(command -v zig)"
elif [[ -x "/tmp/zig/zig" ]]; then
    ZIG_BIN="/tmp/zig/zig"
fi

if [[ -z "$ZIG_BIN" ]]; then
    if [[ "$REQUIRE_ZIG" -eq 1 ]]; then
        echo "Error: zig compiler is required (--require-zig) but not found in ZIG, PATH, or /tmp/zig/zig" >&2
        exit 1
    fi
    if [[ ! -f "$OUT_ASI" ]]; then
        echo "Error: zig compiler not found and prebuilt $OUT_ASI is missing" >&2
        exit 1
    fi
    for src_file in asi/src/*; do
        if [[ -f "$src_file" && "$src_file" -nt "$OUT_ASI" ]]; then
            echo "Error: $src_file is newer than $OUT_ASI and zig compiler was not found (install Zig 0.13.0+ to rebuild)" >&2
            exit 1
        fi
    done
    echo "Notice: zig not found; using up-to-date prebuilt $OUT_ASI"
    exit 0
fi

mkdir -p bin

"$ZIG_BIN" c++ \
    -target x86_64-windows-gnu \
    -shared \
    -O2 \
    -fno-exceptions \
    -fno-rtti \
    -std=c++20 \
    -Wall \
    -Wextra \
    -s \
    -o "$OUT_ASI" \
    asi/src/bridge.cpp \
    -lkernel32 \
    -luser32

chmod 0644 "$OUT_ASI"
echo "Built: $ROOT_DIR/$OUT_ASI"
