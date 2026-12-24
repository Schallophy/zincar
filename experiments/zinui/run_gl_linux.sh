#!/bin/sh
# Optional Linux GLFW + OpenGL 3.3 host smoke for the pure-Zincar GL prototype.
# Runs the deterministic rendered-output/interaction validation and a bounded
# 3-frame present smoke against the real GLFW/OpenGL stack (via xvfb-run when
# no display is set). Prints SKIP and exits 0 when link libraries or a display
# are unavailable, so it is safe to invoke on minimal CI images without GUI
# toolkit packages; never a CI requirement.
set -eu

root=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
cc=${CC:-cc}
tmp=${TMPDIR:-/tmp}/zincar-zinui-gl-$$
cleanup() { rm -rf "$tmp"; }
trap cleanup EXIT INT TERM

if ! command -v "$cc" >/dev/null 2>&1; then
    echo "SKIP: no C compiler"
    exit 0
fi
mkdir -p "$tmp"
if ! printf 'int main(void){return 0;}\n' | "$cc" -x c - -lglfw -lGL -lpthread -ldl -lm -o "$tmp/probe" >/dev/null 2>&1; then
    echo "SKIP: GLFW/OpenGL link libraries unavailable"
    exit 0
fi
if [ -z "${DISPLAY:-}" ] && [ -z "${WAYLAND_DISPLAY:-}" ] && ! command -v xvfb-run >/dev/null 2>&1; then
    echo "SKIP: no display and xvfb-run unavailable"
    exit 0
fi

cd "$root"
./bin/zincar emit-c-abi --c-entry --safe --opt experiments/zinui/zinui_gl_app.zcr \
    --module-source experiments/zinui/zinui_draw.zcr \
    --module-source experiments/zinui/zinui_font.zcr \
    --module-source experiments/zinui/zinui_core.zcr \
    --module-source experiments/zinui/zinui_gpu.zcr \
    --module-source experiments/zinui/zinui_gallery.zcr > "$tmp/zinui_gl.s"
"$cc" -std=c11 -c experiments/zinui/zinui_host_shim.c -o "$tmp/zinui_shim.o"
"$cc" -std=c11 -no-pie "$tmp/zinui_gl.s" "$tmp/zinui_shim.o" \
    -lglfw -lGL -lpthread -ldl -lm -o "$tmp/zinui_gl"
run_display() {
    if [ -z "${DISPLAY:-}" ] && [ -z "${WAYLAND_DISPLAY:-}" ]; then
        xvfb-run -a timeout 20 "$@"
    else
        timeout 20 "$@"
    fi
}
if run_display env ZINUI_VALIDATE=1 "$tmp/zinui_gl"; then
    echo "PASS: Linux GL rendered-output validation (pixels, clipping, glyphs, layer alpha, group layers, image textures, repeated frame, input, resize, close)"
else
    rc=$?
    echo "FAIL: Linux GL rendered-output validation exited $rc"
    exit "$rc"
fi
if run_display env ZINUI_SMOKE_FRAMES=3 "$tmp/zinui_gl"; then
    echo "PASS: Linux GLFW + OpenGL 3.3 host smoke (bounded 3-frame run)"
else
    rc=$?
    echo "FAIL: Linux GLFW + OpenGL 3.3 host smoke exited $rc"
    exit "$rc"
fi
if run_display env ZINUI_SMOKE_FRAMES=1 ZINUI_A11Y_DUMP=1 "$tmp/zinui_gl" > "$tmp/a11y.log"; then
    if grep -Fq 'role=text_field' "$tmp/a11y.log" &&
       grep -Fq 'role=text_area' "$tmp/a11y.log" &&
       grep -Fq 'role=scroll' "$tmp/a11y.log"; then
        echo "PASS: Linux accessibility tree dump (text field, text area, scrollbar)"
    else
        echo "FAIL: Linux accessibility tree dump is missing expected roles"
        exit 1
    fi
else
    rc=$?
    echo "FAIL: Linux accessibility tree dump exited $rc"
    exit "$rc"
fi
