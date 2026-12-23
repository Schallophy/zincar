#!/bin/sh
# Native macOS Metal host smoke and self-test for the Zinui backend:
# AppKit + CAMetalLayer + Metal, no GLFW and no OpenGL.
#
# Builds the pure-Zincar hosted translation unit with emit-c-abi --c-entry,
# compiles zinui_metal_host.m with the system clang and links Foundation, Cocoa,
# QuartzCore and Metal only. Then runs:
#   1. the inline self-test (offscreen Metal pixel readback for rect, rounded
#      corner, border, clip/scissor, layer opacity, glyph pixels, image texture
#      scaling/tint; partial damage; real AppKit mouse/key/text/wheel events;
#      resize; close),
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
    experiments/zinui/zinui_metal_app.zcr \
    --module-source experiments/zinui/zinui_draw.zcr \
    --module-source experiments/zinui/zinui_font.zcr \
    --module-source experiments/zinui/zinui_core.zcr \
    --module-source experiments/zinui/zinui_gpu.zcr \
    --module-source experiments/zinui/zinui_sw.zcr \
    --module-source experiments/zinui/zinui_metal_plan.zcr \
    --module-source experiments/zinui/zinui_metal_shaders.zcr > "$tmp/zinui_metal.s"

"$cc" -fobjc-arc -O2 -Wall -Wextra -c experiments/zinui/zinui_metal_host.m \
    -o "$tmp/zinui_metal_host.o"
"$cc" "$tmp/zinui_metal.s" "$tmp/zinui_metal_host.o" \
    -framework Foundation -framework Cocoa -framework QuartzCore -framework Metal \
    -o "$tmp/zinui_metal"

if otool -L "$tmp/zinui_metal" | grep -E 'OpenGL|GLFW' >/dev/null 2>&1; then
    echo "FAIL: binary links OpenGL or GLFW"
    otool -L "$tmp/zinui_metal"
    exit 1
fi

echo "== inline self-test: offscreen pixels, partial damage, input, resize, close =="
ZC_ZINUI_SELFTEST=1 "$tmp/zinui_metal"

echo "== bounded window smoke: 3 frames + present, measured memory =="
ZC_ZINUI_SMOKE_FRAMES=3 /usr/bin/time -l "$tmp/zinui_metal" 2> "$tmp/time3.txt"
grep -E 'maximum resident set size|peak memory footprint' "$tmp/time3.txt" | sed 's/^/  smoke 3 frames: /'

echo "== bounded window smoke: 60 frames, measured memory =="
ZC_ZINUI_SMOKE_FRAMES=60 /usr/bin/time -l "$tmp/zinui_metal" 2> "$tmp/time60.txt"
grep -E 'maximum resident set size|peak memory footprint' "$tmp/time60.txt" | sed 's/^/  smoke 60 frames: /'

echo "PASS: Zinui Metal macOS host smoke + self-test (macOS arm64)"
