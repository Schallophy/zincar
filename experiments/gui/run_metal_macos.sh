#!/bin/sh
# Native macOS Metal host smoke and self-test for the pure-Zincar GUI backend
# (working name Zinui): AppKit + CAMetalLayer + Metal, no GLFW and no OpenGL.
#
# Builds the pure-Zincar hosted translation unit with emit-c-abi --c-entry,
# compiles the C-only runtime host gui_metal_host.c (no Objective-C source or
# compiler flag) with the system clang and links Foundation, Cocoa, QuartzCore
# and Metal only. Then runs:
#   1. the inline self-test (offscreen Metal pixel readback for rect, rounded
#      corner, border, clip/scissor, layer opacity, glyph pixels; partial
#      damage; real AppKit mouse/key/text/wheel events; resize; close),
#   2. a bounded 3-frame and 60-frame window-present smoke with measured
#      maximum RSS and peak memory footprint from /usr/bin/time -l.
set -eu

if [ "$(uname -s)" != "Darwin" ]; then
    echo "SKIP: the Zinui Metal backend requires macOS"
    exit 0
fi
if [ "$(uname -m)" != "arm64" ]; then
    echo "SKIP: the Zinui Metal backend is verified on macOS arm64 (host is $(uname -m))"
    exit 0
fi

root=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
cc=${CC:-clang}
tmp=${TMPDIR:-/tmp}/zinui-metal-$$
cleanup() { rm -rf "$tmp"; }
trap cleanup EXIT INT TERM
mkdir -p "$tmp"

cd "$root"
./bin/zincar emit-c-abi --target=macos-aarch64 --c-entry --safe --opt \
    experiments/gui/gui_metal_app.zcr \
    --module-source experiments/gui/gui_draw.zcr \
    --module-source experiments/gui/gui_font.zcr \
    --module-source experiments/gui/gui_core.zcr \
    --module-source experiments/gui/gui_gpu.zcr \
    --module-source experiments/gui/gui_sw.zcr \
    --module-source experiments/gui/gui_metal_plan.zcr \
    --module-source experiments/gui/gui_metal_shaders.zcr > "$tmp/gui_metal.s"

"$cc" -std=c11 -O2 -Wall -Wextra -c experiments/gui/gui_metal_host.c \
    -o "$tmp/gui_metal_host.o"
"$cc" "$tmp/gui_metal.s" "$tmp/gui_metal_host.o" \
    -framework Foundation -framework Cocoa -framework QuartzCore -framework Metal \
    -o "$tmp/gui_metal"

if otool -L "$tmp/gui_metal" | grep -E 'OpenGL|GLFW' >/dev/null 2>&1; then
    echo "FAIL: binary links OpenGL or GLFW"
    otool -L "$tmp/gui_metal"
    exit 1
fi

echo "== inline self-test: offscreen pixels, partial damage, input, resize, close =="
ZC_ZINUI_SELFTEST=1 "$tmp/gui_metal"

echo "== bounded window smoke: 3 frames + present, measured memory =="
ZC_ZINUI_SMOKE_FRAMES=3 /usr/bin/time -l "$tmp/gui_metal" 2> "$tmp/time3.txt"
grep -E 'maximum resident set size|peak memory footprint' "$tmp/time3.txt" | sed 's/^/  smoke 3 frames: /'

echo "== bounded window smoke: 60 frames, measured memory =="
ZC_ZINUI_SMOKE_FRAMES=60 /usr/bin/time -l "$tmp/gui_metal" 2> "$tmp/time60.txt"
grep -E 'maximum resident set size|peak memory footprint' "$tmp/time60.txt" | sed 's/^/  smoke 60 frames: /'

echo "PASS: Zinui Metal macOS host smoke + self-test (macOS arm64)"
