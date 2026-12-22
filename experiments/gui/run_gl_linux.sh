#!/bin/sh
# Optional Linux GLFW + OpenGL 3.3 host smoke for the pure-Zincar GL prototype.
# Prints SKIP and exits 0 when link libraries or a display are unavailable, so
# it is safe to invoke on minimal CI images without adding GUI packages.
set -eu

root=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
cc=${CC:-cc}
tmp=${TMPDIR:-/tmp}/zincar-gui-gl-$$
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
./bin/zincar emit-c-abi --c-entry --safe --opt experiments/gui/gui_gl_app.zcr \
    --module-source experiments/gui/gui_draw.zcr \
    --module-source experiments/gui/gui_font.zcr \
    --module-source experiments/gui/gui_core.zcr \
    --module-source experiments/gui/gui_gpu.zcr > "$tmp/gui_gl.s"
"$cc" -std=c11 -c experiments/gui/gui_host_shim.c -o "$tmp/gui_shim.o"
"$cc" -std=c11 -no-pie "$tmp/gui_gl.s" "$tmp/gui_shim.o" \
    -lglfw -lGL -lpthread -ldl -lm -o "$tmp/gui_gl"
if [ -z "${DISPLAY:-}" ] && [ -z "${WAYLAND_DISPLAY:-}" ]; then
    ZC_GUI_SMOKE_FRAMES=3 xvfb-run -a timeout 20 "$tmp/gui_gl"
else
    ZC_GUI_SMOKE_FRAMES=3 timeout 20 "$tmp/gui_gl"
fi
echo "PASS: Linux GLFW + OpenGL 3.3 host smoke (bounded 3-frame run)"
