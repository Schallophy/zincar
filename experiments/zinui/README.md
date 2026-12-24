# Zinui — pure-Zincar UI core and GPU instance encoder

Status: **experimental headless core, widget/interaction subset, shared editing/polish
layer, GPU encoder and first native macOS Metal backend**. The headless core is a portable
retained-UI core and deterministic software renderer written entirely in checked-safe Zincar
with no OS, window, GPU or allocator calls. It now includes clipping scroll containers,
scrollbar layout/drag, a caret/selection-aware UTF-8 text input with bounded undo/redo,
clipboard and IME composition, multi-line and horizontally scrolled fields, disabled/readonly
semantics, button/toggle/slider controls with opt-in centered/wrapped labels, checkmark
rendering and slider ticks, plus headless accessibility-tree and cursor-shape queries. All of
this reuses the existing tree, event queue, fixed node words, draw-list command set and
software/GPU backends; new behavior is opt-in flags/APIs or a separate caller-owned history
arena so existing draw lists and tests stay unchanged. The GPU encoder adds a backend-neutral,
checked-safe GPU instance encoder (`zinui_gpu.zcr`, 48-byte instances, scissor-aware batches, a
128x48 R8 glyph atlas and damage handling) plus an **optional Linux GLFW + OpenGL 3.3
prototype** (`zinui_gl_app.zcr` with a small C shim) that also renders group-mode
layers into bounded offscreen framebuffers. The Linux prototype is compile-tested with
the native and LLVM C ABI backends and executed against a deterministic host stub in CI. On
Linux with GLFW/OpenGL and a display (or `xvfb-run`), `run_gl_linux.sh` also runs a real
GLFW/OpenGL 3.3 rendered-output and interaction validation plus a bounded 3-frame present
smoke; this optional local check has been verified under Xvfb + Mesa llvmpipe (software
rendering) and prints `SKIP` where the libraries or display are unavailable, so it is never a
CI requirement. **macOS now has its own native backend: Cocoa/AppKit + CAMetalLayer + Metal**
(`zinui_metal_app.zcr`, no GLFW, no OpenGL and **no C or Objective-C host source**), built with
`emit-c-abi --c-entry`, linked directly against Foundation/Cocoa/QuartzCore/Metal and executed
on macOS arm64 with offscreen pixel readback assertions, window/input/resize/close checks and
measured memory. It also renders group-mode layers into a bounded stack of cached offscreen
targets with a premultiplied composite shader, matching the Linux GL and software-oracle
semantics. The entire AppKit/Metal host is written in Zincar using the hosted C ABI
(`c_fncast`, opaque handles, `extern "C"` struct pointers and Objective-C runtime C entry
points). The Metal host wires the shared editing/polish APIs (history arena, undo/redo,
clipboard, native IME event handling, `cursor_at`, text-input caret sync and a debug FPS overlay);
the Linux GLFW/OpenGL host also wires the shared history arena, clipboard command layer,
undo/redo, cursor policy, readonly suppression, shared-core IME composition and an optional
accessibility-tree dump. Image nodes (`OP_IMAGE`/`image_add`) render on both native hosts:
each backend keeps a bounded persistent per-key texture cache (eight slots by default),
uploads a caller's RGBA8 texture only when its key or caller revision changes, and
samples it with nearest-neighbor integer texel fetches and multiplicative tint. Windows, WebGPU/wasm, hardware-GPU Linux RSS and the **50 MB GPU RSS
target remain unimplemented or unverified**; the software-Mesa/Xvfb RSS baseline and the macOS
Metal measurements are recorded below, and neither is a claim that the 50 MB target is met. On
the macOS test machine the minimal AppKit + CAMetalLayer floor is already about 53.6 MB peak
footprint / 75.6 MB max RSS, and the pure-Zincar-hosted app measures about 59.6-63.4 MB
footprint / 86.6-91.6 MB max RSS across runs.

## Files

| File | Role |
| --- | --- |
| `zinui_draw.zcr` | Draw-list format constants, layer modes, packed RGBA helpers and FNV-1a 64-bit hashing. |
| `zinui_font.zcr` | Built-in 5x7 bitmap font for printable ASCII 32..126 (column-major, bit 0 = top row). |
| `zinui_core.zcr` | Arena header, retained tree, flex layout, style, hit testing, focus, input queue, frame/damage state, scroll/input/control widgets, shared editing/polish APIs, accessibility/cursor queries and draw-list emission. |
| `zinui_sw.zcr` | Integer-only software rasterizer for `zinui_draw` command lists into an RGBA8888 framebuffer, including caller-scratch group-layer compositing. |
| `zinui_gpu.zcr` | Checked-safe backend-neutral GPU encoder: draw-list to batches/instances, clip/offset/layer scissor and alpha, glyph atlas, image texture keys, persistent texture-cache table and batch splitting, damage flags and bounded capacities. |
| `smoke.zcr` | Silent checked-safe smoke fixture (exit 42) used by native core acceptance; covers core, widgets, software renderer and GPU encoder. |
| `demo.zcr` | Runnable frame-stepping example with deterministic log, checksum and optional binary PPM output. |
| `zinui_gallery.zcr` | Shared control-gallery scene (input fields, buttons, toggles, slider ticks, disabled control, scrollable list and status) used by the Metal/GL demos and the headless showcase. |
| `showcase.zcr` | Headless 640x360 gallery renderer using the software backend; prints a checksum and optionally writes a PPM screenshot. |
| `RESEARCH-resize-layout.md` | Primary-source notes on window resize, fixed intrinsic sizes, flexible regions, minimum sizes/scroll overflow and DPI separation in AppKit/SwiftUI, Qt, GTK, Flutter and WinUI. |
| `zinui_gl_app.zcr` | Optional Linux-only hosted GLFW + OpenGL 3.3 prototype: FFI declarations, callbacks, SDF/glyph/image/group shaders, pipeline, RGBA8 image texture uploads, bounded offscreen group-layer framebuffers, shared history/clipboard/cursor/IME/a11y integration, `glReadPixels` validation (with inline pixel/region checks including group compositing and synthetic events) and `hosted_entry` in pure Zincar. |
| `zinui_host_shim.c` | Minimal unavoidable C glue for the Linux GL prototype: three GL wrappers, a fixed input event queue and two integer validation push helpers; no UI or renderer logic. |
| `run_gl_linux.sh` | Optional gated Linux GL check: compiles, runs rendered-output/interaction validation and a bounded 3-frame smoke; prints `SKIP` when libraries or a display are missing. Never a CI dependency. |
| `zinui_metal_plan.zcr` | Checked-safe, OS-free Metal planning: clear/partial-damage decisions, batch scissor intersection, pipeline selection (SDF/glyph/image), host event kinds (including IME preedit/commit/cancel) and macOS key-code mapping. |
| `zinui_metal_shaders.zcr` | Pure-Zincar MSL library source (`vs_main`, `fs_sdf`, `fs_glyph`, `fs_image`, `fs_group`) and entry-point names. |
| `zinui_metal_app.zcr` | Pure-Zincar Metal entry and host (hosted `--c-entry`): FFI declarations, renderer, instance/clear-quad and RGBA8 image texture uploads, bounded out-of-band image-texture and group-target caches, offscreen group render passes/composite, event translation, pure-Zincar AppKit/Metal runtime host (window, event ring, direct typed `objc_msgSend` struct/float calls, Metal objects, encoder/present, readback), shared gallery scene via `zinui_gallery`, inline self-test and frame loop. |
| `run_metal_macos.sh` | macOS arm64 build + inline self-test + bounded smoke + measured memory (RSS / peak footprint). |
| `tests/zinui.zcr` | headless UI suite registered in `tests/runner.zcr` as `zinui` (482 items, including coalesced/lifecycle resize, group-layer compositing and fixed-control layout checks). |
| `tests/zinui_widgets.zcr` | widget/interaction companion suite registered as `zinui_widgets` (195 items; separate so each compiled suite stays inside the runner capture budget). |
| `tests/zinui_editing.zcr` | shared editing/polish companion suite registered as `zinui_editing` (164 items: undo/redo, clipboard, IME, multi-line/horizontal scrolling, disabled/readonly, scrollbars, wrapping/alignment, checkmark/ticks, accessibility/cursor, image nodes/software sampling/GPU image encoding and batch splitting and GPU compatibility; no golden files). |
| `tests/zinui_gpu.zcr` | GPU encoder suite registered in `tests/runner.zcr` as `zinui_gpu` (136 structural/behavioral items, including the persistent texture-cache table and group marker batches; no golden files). |
| `tests/zinui_metal.zcr` | Headless Metal backend suite registered in `tests/runner.zcr` as `zinui_metal` (85 items: MSL source invariants including the image and group shaders, key/event mapping, Command shortcut/cursor policy, pipeline selection, frame planning, scissor intersection; no GPU or golden files). |
| `../../tests/fixtures/c-abi/zinui_gl_stub.c` | Test-only fake GLFW/OpenGL host used by `tests/c_abi_linux.py` to validate the emitted shaders, pipeline calls, RGBA8 image uploads/bindings, offscreen group framebuffers/blends, deletes, draws and callback bridge without a GPU. |

All modules are local (`use zinui_core` etc.) and must be listed explicitly when
building:

```sh
./bin/zincar build experiments/zinui/demo.zcr --safe \
    --module-source experiments/zinui/zinui_draw.zcr \
    --module-source experiments/zinui/zinui_font.zcr \
    --module-source experiments/zinui/zinui_core.zcr \
    --module-source experiments/zinui/zinui_sw.zcr -o /tmp/zinui-demo
/tmp/zinui-demo                   # deterministic log + framebuffer checksum
/tmp/zinui-demo /tmp/zinui-demo.ppm # also write the final 160x80 RGBA->RGB PPM
```

The demo prints one line per frame, ends with
`render_status=0 commands=30 checksum=1244657001703896849 sentinel=-555` and
returns 0; the checksum is FNV-1a over the final RGBA framebuffer.

To render the shared 640x360 control gallery headlessly through the software backend:

```sh
./bin/zincar build experiments/zinui/showcase.zcr --safe \
    --module-source experiments/zinui/zinui_draw.zcr \
    --module-source experiments/zinui/zinui_font.zcr \
    --module-source experiments/zinui/zinui_core.zcr \
    --module-source experiments/zinui/zinui_sw.zcr \
    --module-source experiments/zinui/zinui_gallery.zcr -o /tmp/zinui-showcase
/tmp/zinui-showcase /tmp/zinui-showcase.ppm
```

Run the suite with `./bin/zincar test zinui` (or `./bin/zincar test docs`, etc.
for other suites). The suite is compiled by the runner's raw `zincar1` for the
legacy `tests/lib/suite.zcr` reporter; `smoke.zcr` is built with `--safe` by
`tests/core_acceptance.py` and proves the checked-safe path.

## Memory model and arena layout

The core never allocates. The caller owns three buffers:

- `ui i64[]` — one arena holding header, node table, draw list and event ring.
- `text u8[]` — byte arena for node labels (fixed 64-byte slots).
- `framebuffer u8[]` — RGBA8888 bytes, `width * height * 4` for the software renderer.

`zinui_core::arena_words(nodes, cmds, events)` computes the required `i64` word
count. `zinui_core::init(mem, text, width, height, nodes, cmds, events)` zeroes
exactly the used subrange and returns it as a `i64[]`; an undersized buffer
returns an empty slice. Every API revalidates magic, version, capacities and
offsets, so a truncated or foreign slice cannot cause an out-of-bounds access.

Flat fixed strides keep access bounds-checked and avoid hidden heap growth:

| Region | Unit | Words |
| --- | --- | --- |
| Header | 1 | 64 |
| Node | 1 per node | 32 |
| Draw command | 1 per command | 8 |
| Event | 1 per event | 8 |
| Text slot | 64 bytes per text node | 1 slot = 64 bytes in `text` |

Root node 0 is created by `init` as a viewport-sized clipping column. Nodes
are appended to a parent's child list and store parent, first/last child,
previous/next sibling, kind, size specs, colors, border, radius, padding, gap,
flags, opacity, text slot offset/length, layout box and content box. Node ids
are stable indices. Node 0 and any container never move, so adding nodes costs
no per-frame bookkeeping.

The header holds viewport size, capacities/offsets/counts, hot/active/focus/
clicked ids, dirty flag, frame counter, pending and last damage rectangles,
text capacity/used bytes, clear color, wheel hit/delta/scroll snapshots and
dropped-event count. The last three node words (previously reserved) are shared
by disjoint widget roles: scroll offset (scroll containers), control value
(toggle/slider), slider maximum, text caret byte offset and selection anchor;
for editable fields word 29 stores the horizontal/vertical scroll offset, and
for sliders word 31 stores the tick count. Header words 41..46 hold the lazy
IME preedit text-arena slot/len/node/caret and scrollbar drag node/grab offset.
No new arenas, text slots or draw-list commands are required for the default
widget subset; a preedit slot (64 bytes) is allocated lazily only when IME
composition is used, and undo/redo uses a separate optional caller-owned
history arena (`edit_init`, described below).

Error codes: `ERR_INVALID = -1` (bad handle), `ERR_FULL = -2` (capacity),
`ERR_ARG = -3` (bad argument), and `ERR_READONLY = -4` (mutation rejected on a
readonly or disabled editing node). Node-add and query functions that cannot
return a negative status return `-1` / zero `Rect` / an empty slice instead.

## Retained tree, layout and style

Node kinds are unchanged: `KIND_BOX = 0` (leaf), `KIND_ROW = 1`,
`KIND_COLUMN = 2`, `KIND_LABEL = 3` (leaf). Only `ROW`/`COLUMN` nodes accept
children; the root is always a clipping `COLUMN` filling the viewport. Widgets
are configured through flags and constructors rather than new node kinds, so
all existing tree/layout/rendering behavior is preserved.

Size specs are `(mode, value)` pairs for width and height:

- `SIZE_AUTO = 0`: on a container's main axis, share the remaining space
  equally among auto children (integer division; the first `remainder` auto
  children get one extra pixel). On the cross axis, stretch to the parent's
  content extent. Auto never means intrinsic content size.
- `SIZE_FIXED = 1`: `value` pixels (`0..1000000000`).
- `SIZE_PERCENT = 2`: `value` percent (`0..100`) of the parent's content extent,
  rounded down by integer division.

Each container in a row/column consumes `pad` on all four sides for its content
box and `gap` between visible children. Fixed and percent children reserve
space first; if they overflow, remaining space clamps to zero and auto children
collapse to zero on the main axis while still being positioned sequentially.
Cross-axis children always start at the container's content origin (no
alignment/cross-axis distribution yet). Hidden nodes (`FLAG_HIDDEN`) and their
subtrees get zero rects and are skipped by layout, drawing and hit testing.
Percent rounding uses integer floor. Padding larger than the box clamps the
content rect to zero width/height.

Layout runs inside `zinui_core::frame`. `node_rect` / `node_content_rect` return
the last laid-out rectangles (zero before the first frame or for hidden nodes).
A `FLAG_SCROLL` container computes its main-axis content extent from visible
children and clamps its stored offset to `0..scroll_max` during layout. Fixed
and percent children overflow naturally; auto children still share remaining
space (and collapse to zero on overflow), so scroll content should normally use
fixed sizes. Children are positioned shifted by `-scroll` on the main axis
(column vertical, row horizontal); content-rect clipping and ancestor
visibility apply to drawing and hit testing. `scroll_max` is derived from the
last laid-out geometry, so run a frame before programmatic scrolling, and
`scroll_ensure_visible` / Tab focus traversal adjusts enclosing scroll offsets
so the focused node fits its content rect.

Style fields per node: background `bg`, foreground/text `fg`, border color,
`border_w`, corner `radius`, `pad`, `gap`, flags, `opacity` (0..255) and text
bytes. Colors are packed RGBA in the low 32 bits: `0xRRGGBBAA`, built with
`zinui_draw::rgba(r, g, b, a)`. Flags: `FLAG_CLIP` (clip children to content
rect), `FLAG_INTERACTIVE` (pointer hit target and state overlays),
`FLAG_FOCUSABLE` (Tab order, focus ring), `FLAG_EDITABLE` (text input on the
focused node), `FLAG_HIDDEN`, `FLAG_LAYER` (wrap node and children in a layer
command with its bounds and opacity), `FLAG_SCROLL` (scroll container on a
ROW/COLUMN; implies content-rect clipping), `FLAG_TOGGLE` (0/1 toggle leaf),
`FLAG_SLIDER` (integer slider leaf), `FLAG_DISABLED` (suppresses input/focus and
draws a dim overlay), `FLAG_MULTILINE` (newline editing and vertical scrolling),
`FLAG_WRAP`, `FLAG_ALIGN_CENTER`, `FLAG_ALIGN_RIGHT` (label/button text layout),
`FLAG_SCROLLBAR` (draw/drag scrollbar on a scroll container), `FLAG_TICKS`
(slider tick marks), `FLAG_CHECKMARK` (toggle checkmark glyph) and
`FLAG_READONLY` (navigation/selection/copy allowed, mutations rejected). Widget
flags are mutually exclusive on one node; helper constructors set the matching
defaults. New visual behaviors are opt-in so existing draw lists and pixels are
unchanged unless a flag/API is used.

The framework draws default state feedback on interactive nodes: hover adds
`COLOR_HOVER` (`0xFFFFFF40`), active adds `COLOR_ACTIVE` (`0x00000040`), and
the focus node gets a 2 px `COLOR_FOCUS` (`0x4C8DFFFF`) ring. Applications can
query `hot`, `active`, `focus` and `clicked`.

## Input queue, focus and deterministic frames

Events are fixed 8-word records in a ring buffer inside the arena. Typed
input helpers push them (`pointer_move`, `pointer_down`, `pointer_up`,
`pointer_wheel`, `key_event`, `text_event`); `event_push` takes raw fields. A
full ring returns `ERR_FULL`, increments `dropped_events` and leaves existing
events intact. Pushing does not modify UI state; the next `frame(ui, text)`
drains the queue in FIFO order. Window resize uses the coalesced target/lifecycle
API below instead of consuming ring slots.

Event semantics (primary button is `BUTTON_LEFT = 0`):

- `pointer_move(x, y)`: hit test; update `hot`; damage old/new node rects if it
  changed. If a slider is currently `active`, pointer x also drags its value
  (clamped to `0..max`).
- `pointer_down(x, y, button)`: hit test; left button sets `focus` to the hit
  focusable node (or clears it) and `active` to the hit interactive node (or
  clears it). Clicking a focused/editable node places the caret at the nearest
  UTF-8 byte boundary from the pointer x and collapses any selection; pressing
  a slider sets its value from pointer x. Non-left buttons only update `hot`.
- `pointer_up(x, y, button)`: hit test; left button clicks if `active` equals
  the hit node, then clears `active`. Releasing elsewhere cancels the click.
  A completed click on a `FLAG_TOGGLE` node flips its 0/1 value.
- `pointer_wheel(x, y, dx, dy)`: records `wheel_target` (hit node or -1) and
  accumulates `wheel_dx`/`wheel_dy` for this frame. It also routes the wheel to
  the deepest scroll container under the pointer: `dy` scrolls a vertical
  column and `dx` scrolls a horizontal row, clamped to `0..max` with saturating
  arithmetic. If that container cannot move, the next scroll ancestor is tried.
  A successful scroll sets `wheel_scroll_target` (else -1), dirties the frame
  and damages the scroll container rect. With no scroll container the frame is
  not dirtied. The snapshot resets at the start of each frame.
- `key_event(key, mods, down)`: on key down, `KEY_TAB` moves focus to the
  next focusable visible non-disabled node in pre-order (wrapping; `MOD_SHIFT`
  moves backwards and scrolls the newly focused node into view), `KEY_ESCAPE`
  clears focus, and focused controls receive keys. Editable nodes: `BACKSPACE`
  and `DELETE` remove one UTF-8 scalar (or the selection), `LEFT`/`RIGHT` move
  by scalar, `HOME`/`END` jump to text edges (or line edges in multiline
  fields), `UP`/`DOWN` move between lines in multiline fields, `MOD_SHIFT`
  extends a selection from the anchor, and `ENTER` commits (reports `clicked`
  for the frame and blurs) in single-line fields; in multiline fields Enter
  inserts a newline. With a valid history passed to `frame_ext`, `Ctrl/Meta+Z`
  undoes, `Ctrl/Meta+Shift+Z` or `Ctrl/Meta+Y` redoes, and `Ctrl/Meta+A`
  selects all for the focused editable field. Sliders: `LEFT`/`DOWN` and
  `RIGHT`/`UP` nudge by 1 (10 with Shift), `HOME`/`END` jump to 0/max. Toggle
  and other interactive non-editable nodes activate on `ENTER`/`SPACE`
  (setting `active`/`clicked`; toggles also flip their value). Key up for
  Enter/Space clears `active`.
- `text_event(codepoint)`: validates a Unicode scalar value (control codes,
  surrogates and values above `0x10FFFF` are ignored; `0x0A` is accepted only
  in `FLAG_MULTILINE` fields) and inserts its UTF-8 encoding at the focused
  editable node's caret, replacing any selection while the 64-byte slot has
  room. A full slot rejects the edit without dirtying; readonly/disabled fields
  ignore events without dirtying.
- `resize_begin()`, `resize_event(width, height)`, `resize_end(width, height)`:
  coalesced viewport lifecycle. `resize_event` overwrites one pending target
  (latest wins, no event-ring slot), `resize_begin` marks an interactive resize
  active, and `resize_end` submits the authoritative final size and clears the
  active flag. `resize(width, height)` applies an immediate atomic viewport
  change and discards any pending target. At the next frame the pending target
  updates the viewport, relayouts, clamps scroll offsets and damages the full
  new viewport; a stale legacy `EV_RESIZE` in the ring cannot override an
  explicit pending target. See "Resize contract" below.

Hit testing walks the tree front-to-back (last child subtree first, then the
node itself), skips hidden and disabled subtrees, intersects clip rectangles
against ancestors with `FLAG_CLIP`, and returns the frontmost visible unclipped
interactive node containing the point. Non-interactive nodes do not block
children, siblings or earlier overflowing subtrees. Events queued before the
first frame are hit-tested after a fresh layout pass.

`frame(ui, text)` clears the per-frame `clicked` and wheel snapshot, drains
events using an empty history, and returns:

- `1` when the draw list was rebuilt (dirty was set by init, input state,
  text, tree/style/layout changes, `invalidate` or resize);
- `0` when no redraw was needed (the draw list is reused unchanged);
- a negative error (`ERR_INVALID`, `ERR_ARG`, or `ERR_FULL` when the command
  capacity is exhausted; an overflow leaves the arena dirty and records
  `last_error`).

`frame_ext(ui, text, hist)` is the same loop with an optional caller-owned
undo/redo history arena (`hist` may be an empty slice, in which case it behaves
like `frame`; a non-empty malformed arena returns `ERR_ARG`). Hosts can use
either entry point; existing tests and hosts that only need the core keep
calling `frame`.

Damage tracking is conservative: pending damage is the union of clipped node
rects for changed state/text, or the full viewport for explicit invalidation,
tree/style/layout changes and resize. After the frame, `last_damage()` returns
that frame's rectangle. `frame_count()` advances on every call. Rendering with
no events and no dirty state never rebuilds and leaves pixels unchanged.

Text edits are bounded: `node_set_text` / `node_append_text` copy up to 64
bytes into a lazily allocated slot in the caller's text arena (one slot per
node, reused on replacement). `node_text` returns a read-only view into the
caller's `text` slice. Caller must pass a text arena at least as long as the
capacity measured by `init`. Programmatic text replacement via
`node_set_text`/`node_append_text` and inspection via `node_text` keep the
caret and selection anchor at the new byte length.

## Widgets and interaction subset

All widget logic is pure checked-safe Zincar in `zinui_core`; widgets reuse
existing node kinds, fixed-size state words, the event queue and existing draw
commands. There are no per-frame allocations, timers or OS calls.

### Scrolling containers

- `scroll_add(ui, parent, vertical, w, h)` creates a fixed-size `COLUMN`
  (`vertical != 0`) or `ROW` scroll container with `FLAG_SCROLL | FLAG_CLIP`
  and a default border. Any `ROW`/`COLUMN` with `FLAG_SCROLL` gets the same
  behavior (clipping is implied even without `FLAG_CLIP`).
- `scroll_add_bar` creates the same container with `FLAG_SCROLLBAR` enabled.
  APIs: `scrollbar_visible(ui, id)`, `scrollbar_track(ui, id)` and
  `scrollbar_thumb(ui, id)` return visibility and viewport-pixel rectangles
  (`Rect`). The 6-pixel track sits on the right edge of a vertical column or
  bottom edge of a horizontal row; the thumb has a minimum 8-pixel length and
  scrolls proportionally to `0..scroll_max`. Left-pointer thumb drag, track
  click (centres the thumb at the click and clamps), wheel integration and
  damage reuse the existing pointer/wheel event queue; a separate header drag
  record means scrollbar drag never steals `active`/`clicked`. Draw commands
  are one track `OP_RECT` (`COLOR_SCROLLBAR_TRACK`) plus a rounded thumb
  (`COLOR_SCROLLBAR_THUMB`) emitted after clipped children, so software and GPU
  backends agree without new opcodes.
- APIs: `node_scroll(ui, id)`, `scroll_max(ui, id)`, `scroll_set(ui, id, off)`
  (clamps to `0..max`, no-op when unchanged), `scroll_by(ui, id, delta)`
  (saturating add then clamp), `scroll_ensure_visible(ui, id)` and
  `wheel_scroll_target(ui)`. Invalid/non-scroll nodes return `ERR_ARG` from
  mutators and 0 from inspection helpers.
- Wheel routing, clipped hit testing, clipped draw-list `OP_CLIP_PUSH`/`POP`,
  content layout offset, conservative scroll damage and Tab focus
  auto-scrolling are described in the layout/input sections above. Scroll
  arithmetic uses saturating add/sub/multiply helpers. Disabled scroll
  containers hide their bar and ignore wheel routing.
- Not implemented yet: momentum/inertia/kinetic scrolling, scrollbar arrow
  buttons/theming, programmatic scroll before the first layout frame,
  scroll-to-node for pointer selection beyond focus traversal, and
  horizontal/vertical mixed-axis wheel translation.

### Editable text input

- `text_input_add(ui, parent, w, h)` creates a fixed-size interactive,
  focusable, editable leaf with four-sided padding and a default field style.
  Existing nodes can enable the same behavior with
  `FLAG_INTERACTIVE | FLAG_FOCUSABLE | FLAG_EDITABLE`; `text_area_add` (or
  adding `FLAG_MULTILINE`) enables newline editing and vertical scrolling.
- Storage is one caller-owned 64-byte UTF-8 byte slot in the text arena
  (bounded capacity; no heap). Editing is codepoint-aware: insert UTF-8 text
  events at the caret, replace the selection, Backspace/Delete remove one
  UTF-8 scalar or the selected byte range, and Left/Right/Home/End snap caret
  and selection endpoints to UTF-8 scalar boundaries. Shift+Left/Right/Home/
  End extend selection from the anchor. Clicking places the caret by nearest
  byte boundary (line/column in multiline fields) and collapses selection;
  blur (Escape, focus change, Enter commit) collapses selection. Enter on a
  single-line editable node sets `clicked` for that frame and blurs.
- Inspection/mutation APIs: `text_caret(ui, id)`,
  `text_selection_start(ui, id)`, `text_selection_end(ui, id)` (byte offsets;
  equal when there is no selection), `text_set_caret(ui, text, id, pos)`,
  `text_select(ui, text, id, anchor, caret)`, `text_measure(ui, id)` and
  `text_caret_x(ui, id)`. Measurement and caret x use the built-in 5x7 font's
  fixed 6-pixel byte advance, so non-ASCII bytes count once per byte and render
  with the existing fallback glyph. `text_scroll(ui, id)` reports the bounded
  horizontal (single-line) or vertical (multiline) scroll offset;
  `text_line_count`, `text_layout_height`, `text_caret_line`,
  `text_caret_pos_x` and `text_caret_pos_y` expose line-aware layout/caret
  mapping. Multi-line lines use `LINE_HEIGHT = 9` (7-pixel glyph + 2 gap).
- Horizontal scrolling keeps the focused caret visible by shifting text,
  selection highlights and the caret inside the content clip while satisfying
  the 64-byte text bound. Multiline fields split on newlines, draw one
  `OP_TEXT` per non-empty line, render per-line selection rectangles, and
  scroll vertically to keep the caret line inside the content clip.
- Draw-list behavior: editable nodes push a content clip, draw the selection
  highlight (`OP_RECT` with `COLOR_SELECTION`) before text, draw text with
  `OP_TEXT`, draw inline IME preedit text/underline and the 1-pixel focused
  caret (`OP_RECT` with `COLOR_CARET`) and pop the clip. No new opcodes are
  needed, so `zinui_sw` and `zinui_gpu` consume widget draw lists unchanged.
- Not implemented yet: wrapped editable lines (wrapping applies to labels/buttons),
  horizontal scrolling inside multiline fields, shaped glyphs/rich text, and
  per-byte Unicode text measurement beyond the ASCII bitmap font. IME/clipboard/
  undo are provided as host-callable shared APIs (see below), not yet wired
  into the macOS or Linux host event loops.

### Button, toggle and slider controls

- `button_add(ui, parent, w, h)` creates an interactive, focusable `KIND_BOX`
  leaf with default control background/border/radius/padding. It uses the
  existing state machine: hover (`COLOR_HOVER`), pressed (`COLOR_ACTIVE`),
  focus ring (`COLOR_FOCUS`), pointer press/release-inside click, drag-out
  cancel and Enter/Space keyboard activation. Set a label with
  `node_set_text`; labels draw at the content origin by default. Add
  `FLAG_ALIGN_CENTER` or `FLAG_ALIGN_RIGHT` for horizontal alignment in the
  content box, and `FLAG_WRAP` for word/character-wrapped multi-line labels
  clipped to the content rect (`text_line_count`/`text_layout_height` measure
  the wrapped result). Defaults stay left-aligned/unwrapped for draw-list
  compatibility.
- `toggle_add(ui, parent, w, h)` creates a 0/1 toggle (`FLAG_TOGGLE`). Click
  release inside, or Enter/Space while focused, flips the value; press-and-drag
  out cancels. Draw: default node background/border plus a 12-pixel indicator
  border at the content origin (clamped to content height) and a 6-pixel inset
  accent square when checked; optional text is shifted 16 pixels right. With
  `FLAG_CHECKMARK` the checked state draws a deterministic four-rect check
  glyph instead of the solid square.
- `slider_add(ui, parent, w, h, max_value)` creates an integer slider
  (`FLAG_SLIDER`) with `max_value` in `0..MAX_SLIDER` (`1,000,000`). Value is
  stored in 0..max and clamped by `node_set_value` / `node_value` /
  `slider_max`. Pointer press selects the proportional value; dragging while
  active updates it; release inside reports `clicked`. Keyboard Left/Down and
  Right/Up nudge by 1 (10 with Shift); Home/End jump to 0/max. Draw: default
  track background/border, accent fill proportional to value and a 4-pixel
  foreground thumb positioned at the value (with overflow-safe rounding).
  Optional tick marks are enabled with `slider_set_ticks(ui, id, count)` (or
  `FLAG_TICKS` with a default derived count); `slider_ticks` reports the
  effective count, and ticks draw as 1x3 `COLOR_TICK` rectangles before the
  thumb.
- `node_set_disabled` / `FLAG_DISABLED` and `node_set_readonly` /
  `FLAG_READONLY` provide shared state semantics (see below). Not implemented
  yet: disabled-specific theming palette, slider pointer-cancel revert, slider
  value labels, and toggle switch/radio variants beyond the checkbox glyph.

## Shared editing, polish and host hooks

All new behavior is pure checked-safe Zincar in `zinui_core` (no OS/GPU/allocator
calls, zero `unsafe`) and reuses the existing node tree, event queue, header/
node words and draw commands. Defaults preserve previous draw lists/pixels;
new features are opt-in via flags/APIs or a separate caller-owned history arena.

### Undo/redo history arena

- `edit_arena_words(nodes, records)` sizes a separate caller-owned `i64[]`
  arena: an 8-word header, 2 words per node (undo/redo heads), and fixed
  12-word records (link, text length, caret, anchor, 8 packed words = 64 text
  bytes). `edit_init(mem, nodes, records)` initializes it and returns the used
  subrange; `edit_valid` validates it. A 1,024-node/64-record arena needs
  `8 + 2048 + 768 = 2,824` words (22,592 bytes); the 8-node/6-record test arena
  is 96 words.
- History is per editable field. Every insertion, deletion, selection
  replacement, paste, cut, IME commit and keyboard/IME edit records the
  pre-operation text/caret/anchor snapshot as one entry (per-operation, no
  typing coalescing). New edits clear that field's redo chain; when the bounded
  record pool is full the oldest undo entry for the field is dropped. Undo/redo
  transfer the current snapshot to the opposite chain and restore text/caret/
  anchor.
- APIs: `can_undo(ui, hist, id)`, `can_redo(ui, hist, id)`,
  `undo(ui, text, hist, id)` and `redo(ui, text, hist, id)` return 1 when
  applied, 0 when no entry exists, or a negative error; `ERR_READONLY` is
  returned for disabled/readonly fields. `edit_clear(hist, id)` and
  `edit_clear_all(hist)` release records for cleanup. Focus changes preserve
  per-field history; they collapse selection and cancel IME preedit. Passing an
  empty history slice to `frame_ext` disables recording while keeping all
  editing behavior; host-driven `undo`/`redo` require passing the same arena
  used while editing. Programmatic `node_set_text`/`node_append_text` are not
  recorded; call `edit_clear` if replacing text should reset history.

### Clipboard command layer

Hosts own the OS clipboard (macOS `NSPasteboard`, Linux GLFW text helper) and
pass byte buffers; the core never calls the OS.

- `edit_selected_len(ui, id)` returns the selected byte count.
- `edit_copy(ui, text, id, out)` copies selection bytes into caller-owned `out`
  and returns the copied length (0 for no selection, `ERR_FULL` when `out` is
  too short, `ERR_ARG` for non-editable/hidden nodes, `ERR_READONLY` for
  disabled nodes). `out` must not alias the node's text slot.
- `edit_cut(ui, text, hist, id, out)` performs the same bounds check, copies the
  selection, records one undo snapshot, deletes it and returns the copied
  length.
- `edit_paste(ui, text, hist, id, src)` inserts raw bytes at the caret,
  replacing any selection, as one atomic bounded operation (`ERR_FULL` leaves
  text/history untouched; `ERR_READONLY` on disabled/readonly nodes).
- `edit_select_all(ui, text, id)` selects the whole field (allowed on readonly,
  rejected on disabled).

### IME/preedit composition hooks

- `ime_set_preedit(ui, text, src, caret)` / `ime_update_preedit` set the
  focused editable field's composition text (up to 64 bytes) and composition
  caret byte offset; `ime_preedit(ui, text)` returns a bounded read-only view,
  with `ime_active`, `ime_preedit_len`, `ime_preedit_caret` and
  `ime_preedit_node` accessors. The first active preedit lazily allocates one
  64-byte slot from the caller's text arena (reused across updates); oversized
  input returns `ERR_ARG` without changing the prior preedit, and an exhausted
  arena returns `ERR_FULL`.
- `ime_cancel(ui)` clears preedit; `ime_commit(ui, text, hist, src)` clears
  preedit and inserts committed text at the caret replacing selection with one
  undo record. Focus change/blur, hiding, disabling, and readonly mode cancel
  or reject preedit updates. Multi-line fields render preedit inline on the
  caret line.
- Rendering reuses `OP_TEXT`/`OP_RECT`: committed prefix/suffix text around the
  composition, `COLOR_PREEDIT` text, a 1-pixel
  `COLOR_PREEDIT_UNDERLINE`, and the caret at the composition caret offset,
  inside the field's content clip.

### Disabled and readonly semantics

- `node_set_disabled(ui, id, flag)` / `node_disabled(ui, id)` toggle
  `FLAG_DISABLED`. Disabled subtrees are skipped by hit testing, focus
  traversal and wheel routing; setting disabled clears `hot`/`active`/`focus`/
  `clicked`/scrollbar drag/IME state in the subtree. Draw suppresses hover/
  active overlays and focus ring and emits a final `COLOR_DISABLED` overlay
  (rounded when the node has a radius). Mutations return `ERR_READONLY`.
- `node_set_readonly(ui, id, flag)` / `node_readonly(ui, id)` toggle
  `FLAG_READONLY` on editable nodes. Readonly fields remain focusable/hit-
  testable and support caret movement, selection, select-all and copy (and draw
  the caret/selection), but typing, Backspace/Delete, paste, cut, IME and undo/
  redo return `ERR_READONLY` or no-op without dirtying.

### Accessibility and cursor queries

- Role constants: `ROLE_NONE`, `ROLE_GENERIC`, `ROLE_GROUP`, `ROLE_LABEL`,
  `ROLE_BUTTON`, `ROLE_CHECKBOX`, `ROLE_SLIDER`, `ROLE_TEXT_FIELD`,
  `ROLE_TEXT_AREA`, `ROLE_SCROLL`. Queries: `a11y_role(ui, id)`,
  `a11y_name(ui, text, id)`, `a11y_value_text(ui, text, id)`,
  `a11y_value(ui, id)`, `a11y_disabled`, `a11y_focusable`, `a11y_focused`,
  `a11y_parent`, `a11y_child_count`, `a11y_child(ui, id, index)` (visible
  children in order) and `a11y_next(ui, id)` (visible pre-order successor,
  hidden subtrees skipped). Bounds reuse `node_rect`.
- Cursor constants match the Metal host policy: `CURSOR_ARROW = 0`,
  `CURSOR_IBEAM = 1`, `CURSOR_HAND = 2`. `cursor_for_node(ui, id)` returns
  I-beam for enabled editable nodes, hand for enabled interactive nodes and
  arrow otherwise (disabled/hidden/plain nodes); `cursor_at(ui, x, y)` combines
  hit testing with scrollbar-track hits.

### Host-neutral commands and handoff

- `MOD_META = 8` (Command) is accepted alongside `MOD_CTRL`; `edit_command(key,
  mods)` maps A/C/X/V/Z/Shift+Z/Y to `EDIT_SELECT_ALL/COPY/CUT/PASTE/UNDO/REDO`.
  `frame_ext` handles undo/redo/select-all key events; copy/cut/paste must be
  intercepted by the host to supply/consume its clipboard buffer via the
  clipboard command layer. Existing `frame` remains source-compatible.
- **macOS Metal host (wired):** `zinui_metal_app.zcr` uses
  `zinui_core::frame_ext` with a caller-owned history arena, `edit_command` and
  `edit_copy`/`edit_cut`/`edit_paste` for clipboard shortcuts, and
  `zinui_core::cursor_at` for cursor policy. The pure-Zincar host imports NSEvent
  key/mouse/scroll events, implements native `NSTextInputClient` composition
  through direct Objective-C IMPs, and consumes IME preedit/commit/cancel ring
  events into `ime_update_preedit`/`ime_commit`/`ime_cancel`; each frame syncs
  focused text/caret/caret rect into host state. Native NSAccessibility export
  from `a11y_*` remains future work.
- **Linux GL host (wired):** `zinui_gl_app.zcr` allocates a bounded history
  arena, uses `frame_ext`, maps A/C/V/X/Y/Z with Ctrl/Super mods, intercepts
  copy/cut/paste for the GLFW clipboard, and uses `cursor_at` with standard
  GLFW cursor objects. Validation exercises Ctrl+A/C/X/V, undo/redo, readonly
  suppression, shared-core IME preedit/update/cancel/commit and hand/I-beam/arrow
  cursor state. `ZINUI_A11Y_DUMP=1` exports the shared `a11y_*` tree as
  machine-readable lines (not a native AT-SPI/D-Bus bridge yet). The demo scene
  includes a multiline text area and a scrollbar container. GLFW has no portable
  OS IME API, so the IME APIs are pure Zincar core calls without adding shim C.

## Resize contract (all backends)

The platform-neutral resize state machine lives in `zinui_core`; platform hosts
only translate OS events and synchronize their presentation surface:

- **Single source of truth:** `resize_begin(ui)`, `resize_event(ui, w, h)`,
  `resize_end(ui, w, h)`, `resize(ui, w, h)`, `resize_active(ui)` and
  `resize_pending(ui)` own the logical viewport. `resize_event` stores one
  pending target, so a burst of window callbacks cannot fill the event ring or
  replay an old size after a newer one. `frame_ext` applies the latest target
  before layout/hit-testing and again after queued events; a stale queued
  legacy `EV_RESIZE` is ignored when an explicit pending target exists.
- **No global scaling:** resize changes container allocation only. Controls
  keep their logical sizes; fixed nodes/headers stay at the same top-left
  position while auto/flex containers absorb extra space. DPI/backing scale is
  a separate logical-to-device-pixel mapping, never a window-resize behavior.
  Headless `tests/zinui.zcr` locks these invariants (latest-wins coalescing,
  begin/end lifecycle, stale-event immunity, fixed anchors vs auto growth).
- **Backend responsibilities (platform-specific, not in core):**
  - macOS AppKit/Metal: render during `setFrameSize:`/`windowDidResize:`;
    enable `presentsWithTransaction` during live resize and restore async
    presentation afterwards so the first frame still appears immediately;
    keep old drawables anchored without global stretching; map pointer/IME
    rects in logical points.
  - Linux GLFW/OpenGL: coalesce framebuffer-size callbacks into
    `resize_event`, update `glViewport`/scissor from the same logical size, and
    redraw from the callback or next frame; never replay old callback sizes.
  - Windows/Win32/D3D: handle `WM_ENTERSIZEMOVE`/`WM_SIZE`/`WM_EXITSIZEMOVE`
    with the same `resize_begin`/`resize_event`/`resize_end` contract and
    resize the swap chain to the final client size.
  - Web/wasm: drive `resize_event` from `ResizeObserver`/canvas changes with
    latest-wins coalescing, CSS/DOM layout fixed sizes, and DPR separate from
    resize.
- **Changing a backend:** if a host needs a new resize/presentation workaround,
  first express the invariant in `zinui_core` + a headless test when it is
  platform-neutral; keep only OS/GPU commit mechanics in the host, and update
  this section and `AGENTS.md` with the contract. Run the headless GUI suites
  and the real backend script.

## Draw-list format

`zinui_draw::CMD_WORDS = 8`: word 0 is the opcode and words 1..7 are arguments.
Coordinates are in the current coordinate space. Every non-root node is drawn
inside `OFFSET_PUSH(child origin - parent box origin)` so the software renderer
and a future GPU backend share one relative-coordinate stream.

| Opcode | Arguments |
| --- | --- |
| `OP_CLEAR` | `color` (fills the whole framebuffer, ignores clip/offset/opacity) |
| `OP_RECT` | `x, y, w, h, color` |
| `OP_ROUNDED_RECT` | `x, y, w, h, radius, color` |
| `OP_BORDER` | `x, y, w, h, radius, thickness, color` |
| `OP_CLIP_PUSH` / `OP_CLIP_POP` | `x, y, w, h` / none |
| `OP_OFFSET_PUSH` / `OP_OFFSET_POP` | `dx, dy` / none |
| `OP_LAYER_PUSH` / `OP_LAYER_POP` | `layer_id, x, y, w, h, opacity, mode` / `layer_id` |
| `OP_TEXT` | `x, y, color, text_offset, text_len, scale` |
| `OP_IMAGE` | `x, y, w, h, tex_off, dims, tint` (`dims = (src_w << 16) | src_h`) |

`OP_TEXT` offsets index the caller's text arena; the 5x7 font supplies glyphs
for printable ASCII, with `?` for other bytes, a 6-pixel advance and scalable
pixel blocks. `OP_IMAGE` samples a caller-owned RGBA8 texture arena at
`tex_off` (byte offset) using 16-bit source dimensions packed in `dims`;
the destination is scaled with nearest-neighbor sampling and `tint` is a
multiplicative `0xRRGGBBAA` color. `image_add(...)` creates a leaf image node
with `FLAG_IMAGE`, and `node_set_image(...)` / `node_image_offset/dims/tint`
manage it; image nodes return `ROLE_IMAGE` from the accessibility query.
`draw_cmds(ui)` returns the current command words as a read-only
`readonly i64[]`; `draw_count(ui)` is the command count. A container with `FLAG_CLIP`
wraps its children in `OP_CLIP_PUSH(content rect)`/`OP_CLIP_POP`. A node with
`FLAG_LAYER` wraps its own drawing and children in `OP_LAYER_PUSH`/`OP_LAYER_POP`;
the layer bounds clip enclosed draws and scale their alpha by `opacity / 255`.
`mode = LAYER_MODE_ALPHA (0)` is that per-draw blend. `mode = LAYER_MODE_GROUP (1)`
marks a group layer: a backend renders the enclosed commands at full group alpha
and blends the result once with `opacity / 255`, so overlapping children do not
show the background through each other.

## Software renderer (`zinui_sw`)

`zinui_sw::render(cmds, text, fb, width, height)` executes a complete command
list into a caller-owned RGBA8888 framebuffer (`width * height * 4` bytes).
`render_ex(cmds, text, tex, fb, width, height)` also supplies the RGBA8
texture arena used by `OP_IMAGE` (`render` passes an empty arena).
`render_ex_layers(cmds, text, tex, fb, width, height, scratch)` adds
caller-owned offscreen storage for group-mode layers: `scratch` holds
`width * height * 4` bytes per simultaneously nested group. The plain entry
points reject group layers with `ERR_SCRATCH` rather than approximating them as
per-draw alpha.
It is integer-only and single-threaded, so output is byte-identical across
targets:

- Opaque pixels replace bytes; translucent pixels use source-over:
  `ca = color_alpha * layer_alpha / 255`, then
  `out = (src * ca + dst * (255 - ca)) / 255` (truncating integer division).
  Layer opacity multiplies down nested layers.
- Rectangles use half-open bounds and clip to the active clip rectangle.
- Rounded rectangles use binary per-pixel coverage in doubled integer
  coordinates (no anti-aliasing). Radius clamps to half the shorter side.
- Borders fill the outer rounded shape minus the inset inner shape
  (`thickness` inset, radius reduced by `thickness`).
- Text draws each set glyph bit as a `scale x scale` block and advances
  `6 * scale` pixels per byte; clips and layer alpha apply.
- Images sample the RGBA8 texture arena with nearest-neighbor scaling,
  multiply by `tint` and the active layer alpha, and clip to the active clip
  rectangle; out-of-range texture offsets/dimensions return `ERR_RANGE`.
- Stacks: 32 nested clip/offset scopes, 16 nested layers, 16 nested group
  layers, text scale 1..16. Group layers composite the enclosed region once
  with the group opacity (nested group opacities combine at the outer
  composite). Unknown opcodes, malformed stream lengths, stack
  underflow/unbalanced stacks and out-of-range text/opacity/scale values return
  a negative status (`ERR_INVALID = -1`, `ERR_RANGE = -2`, `ERR_DEPTH = -3`,
  `ERR_STACK = -4`, `ERR_SCRATCH = -5`) instead of corrupting state.

`zinui_sw::pixel(fb, width, height, x, y)` returns the packed `0xRRGGBBAA` pixel
or 0 out of bounds. `zinui_draw::fnv1a64(bytes)` provides a deterministic
64-bit checksum (verified against the standard FNV-1a vectors for empty, `"a"`
and `"foobar"`). The demo writes its final framebuffer as a binary P6 PPM when
given a path argument; PPM is only an optional convenience and is not part of
the core library.

## Tests

`tests/zinui.zcr` runs headless with no arguments and reports through
`tests/lib/suite.zcr`:

1. arena sizing, handle validation, tree construction, fixed/percent/auto
   layout, remainder distribution, overflow, padding clamp and capacity errors;
2. exact draw-list command emission, relative offsets, clip/layer pairing,
   hover/active/focus overlays, invalidation, clear color and command overflow;
3. hit testing through clips, overflow, hidden subtrees and overlapping
   parents/children; Tab/Shift+Tab/Escape, pointer click/cancel, Enter/Space,
   wheel snapshot, coalesced/lifecycle resize and stale-event immunity, fixed
   anchors vs auto growth, state clearing on hide and event ring capacity;
4. UTF-8 text input, backspace over multi-byte scalars, Space behavior,
   replacement, 64-byte slot limits and text-arena exhaustion;
5. rasterizer pixels for clear, half-open rects, offsets, clips, alpha blend,
   single/nested layer opacity, rounded rectangles, borders, 5x7 glyph bits,
   scale, fallback glyph, stack limits, error codes, FNV vectors and
   deterministic repeated renders;
6. an integrated button scene rendered through core + software backend with
   asserted pixels, deterministic repeated renders, recorded FNV-1a frame
   checksum snapshots (idle, hover, active, focus, focused-unhover), 60 idle
   frames and 10 hover toggles that keep node count, text usage, draw count
   and untouched arena sentinels constant;
7. a compact widget integration smoke covering a scroll container with wheel
   scrolling/damage/clipping, text field click/caret/insertion/selection
   highlight plus toggle/slider/button values, draw commands and rendered
   pixels.

`tests/zinui_widgets.zcr` is the companion headless widget suite (kept separate
so each compiled suite remains within the runner's capture budget; the runner
`CAP` was raised from 2 MiB to 4 MiB for the shared core growth):

1. scroll containers: vertical and horizontal content extents, scroll max and
   padding, fixed/percent/auto layout interaction, content-rect clipping in
   draw lists and hit testing, wheel routing/clamping, burst-event and nested
   ancestor propagation, programmatic `scroll_set`/`scroll_by` clamps and
   damage, focus traversal auto-scroll, draw-list clip/offset checks and
   software-rendered clipped pixels;
2. editable text input: click caret placement, insertion at caret, UTF-8
   scalar encoding/stepping/snapping, Backspace/Delete, Home/End, Shift
   selection and highlight commands, replacing selection, 64-byte slot
   capacity/overflow rejection, Enter commit/blur, Escape blur, selection/caret
   software pixels, and inspection/measurement APIs;
3. controls: button default style/hover/active/focus/click/cancel/keyboard
   activation and rendered pixels; toggle click/keyboard/value clamping and
   indicator draw/pixels; slider pointer select/drag, value clamping,
   keyboard nudges with Shift, Home/End and bounds, draw-list fill/thumb
   geometry and rendered pixels.

`experiments/zinui/smoke.zcr` is the checked-safe, silent native acceptance
fixture (exit status 42) wired into `tests/core_acceptance.py`; it exercises
the original core/software/GPU scene plus the scroll/text-input/toggle/slider
widget slice, including GPU encoding of the widget draw list.

`tests/zinui_editing.zcr` is the companion shared editing/polish suite (164
items, deterministic, no golden snapshots):

1. undo/redo history arena sizing/validation, per-operation undo/redo stack,
   selection replacement, Backspace/Delete, per-field independence, keyboard
   Ctrl/Meta shortcuts through `frame_ext`, bounded-pool eviction, malformed
   history rejection; clipboard copy/cut/paste/select-all, buffer bounds,
   atomic full-slot rejection, readonly/disabled command rejection;
2. IME preedit set/update/cancel, bounded storage and slot reuse, inline
   preedit/underline/caret draw commands, commit with undo, focus/disable/
   readonly cleanup and multi-line composition;
3. single-line horizontal scrolling with clipped text/selection/caret pixels,
   Home/End scroll, click mapping, ignored newline events; multi-line line
   measurement/caret mapping, per-line selection draw, Enter/newline editing,
   Up/Down/Home/End navigation and vertical caret scrolling;
4. disabled hover/active/focus cleanup, hit/focus/event suppression, dim
   overlay pixels, toggle/slider/editable state; readonly focus/navigation,
   select-all/copy, suppressed mutations and restoration;
5. vertical/horizontal scrollbar track/thumb geometry, draw commands and
   software pixels, thumb drag, track click, wheel thumb updates, hidden bars
   without overflow/disabled containers;
6. centered/right button labels, word-wrapped label measurement and clipped
   draw, toggle checkmark glyph, slider ticks/pixels, accessibility roles/names/
   values/children/pre-order traversal, cursor shape queries, image nodes and
   software/GPU encoding (including texture-key batch splitting), and
   GPU/software structural acceptance of the new draw lists.

`tests/zinui_gpu.zcr` is the GPU encoder suite:

1. GPU arena/instance sizing, handle validation, viewport resize and error
   reset behavior;
2. deterministic atlas construction, zero padding and per-glyph bit checks
   against `zinui_font` for sample characters;
3. full scene encoding: clear, clip, offset, rect/rounded/border SDF fields,
   layer opacity, glyph atlas indices/scale/advance and batch metadata;
4. batch transitions on clip/layer/opacity changes, nested layer alpha
   truncation, clip intersection, culling of degenerate/transparent/offscreen
   geometry and partially clipped glyph quads;
5. damage clamping (partial, empty, full, oversized), malformed streams,
   stack depth limits, text scale/range checks, capacity overflow (`ERR_FULL`)
   and deterministic recovery;
6. large viewport bounds, saturating offset arithmetic, i32 instance range
   rejection, and core-draw-list integration checked structurally by repeated
   byte-identical re-encoding (no golden snapshots).

`tests/zinui_metal.zcr` is the headless Metal backend suite (runs on every platform,
no GPU or window):

1. MSL source invariants (five entry points, semantics/buffer indices,
   12-word stride, `discard_fragment`, R8 atlas and RGBA8 image `texture2d`
   reads, top-left-origin group texture read without a Y flip, premultiplied
   group-opacity scaling, no GLSL wording) and layout constants shared with
   `zinui_gpu`;
2. host event kind contract, macOS key-code mapping (Escape/Return/keypad
   Enter/Tab/Backspace/Space/unmapped) and SDF/glyph/image pipeline selection by
   batch kind;
3. frame planning: full clear vs load, partial damage with clear quad, exact
   capacity boundary and a one-byte-short full-clear fallback, no-CLEAR
   frames, off-viewport damage clamping to none, invalid state/output rejection;
4. batch scissor intersection with damage (both sides, inside, disjoint,
   touching edges), empty/out-of-range batches and clear-only frames;
5. desktop policy: modifier bits, shared Command shortcut mapping (Cmd+A/C/X/V/Z,
   Shift+Cmd+Z, Cmd+Y and non-shortcuts Cmd+Escape/plain letters), legacy
   `edit_action` compatibility and cursor selection (editable I-beam over
   interactive hand over arrow).

Run the suites with:

```sh
./bin/zincar test zinui --strict --trust          # 473 headless UI items
./bin/zincar test zinui_widgets --strict --trust  # 195 widget/interaction items
./bin/zincar test zinui_editing --strict --trust  # 164 editing/polish/a11y/image items
./bin/zincar test zinui_gpu --strict --trust      # 110 GPU encoder items
./bin/zincar test zinui_metal --strict --trust    # 85 Metal planning/shader/policy items
python3 -I -B tests/c_abi_linux.py              # C ABI suite; also emits, links
                                                # and host-stub-executes the GL app
sh experiments/zinui/run_gl_linux.sh              # optional real GL check under
                                                # display/xvfb-run; SKIP if unavailable
experiments/zinui/run_metal_macos.sh              # macOS arm64: Metal self-test + smoke
```

## Memory budget and the 50 MB target

The headless core and GPU encoder allocate nothing themselves: every byte
comes from caller buffers. The headless demo uses a 1472-word arena (11,776
bytes), a 256-byte text arena and a 160x80 RGBA framebuffer (51,200 bytes) —
63,232 bytes of explicit state in total. On Linux x86-64 the `--safe --opt`
demo measured **392 KB maximum RSS** with `/usr/bin/time -v` (local
observation, not a CI guarantee; most of it is the process image and runtime
stack).

The shared editing/polish layer adds no per-frame allocations and no change to
the default UI arena/node/draw/event strides. Explicit optional state is: one
64-byte preedit slot in the text arena allocated lazily only when IME preedit
is first set and reused thereafter; one 12-word snapshot per history record
plus an 8-word header and 2 words per node in the caller-owned history arena
(e.g., 8 nodes/6 records = 96 words = 768 bytes; 1,024 nodes/64 records =
2,824 words = 22,592 bytes); and six header words used for IME/scrollbar state.
The runner's compiler-capture buffer `CAP` increased from 2 MiB to 4 MiB solely
for test compilation (not part of the runtime/UI memory budget).

The Linux GL prototype fixes all storage at startup in `hosted_entry`:

| Buffer | Size |
| --- | --- |
| UI arena (`[4096]i64`, 2880 used) | 32,768 bytes (23,040 used) |
| Text arena (`[512]u8`) | 512 bytes |
| GPU state (`[1024]i64`, 544 used) | 8,192 bytes (4,352 used) |
| Instance buffer (2048 × 48 B) | 98,304 bytes |
| Glyph atlas (128 × 48 R8) | 6,144 bytes |
| GL context words + texture cache (`[92]i64`) | 736 bytes |
| GPU instance VBO capacity | 98,304 bytes |
| Glyph texture | 6,144 bytes |
| Image textures | up to 8 cached RGBA8 texture objects, created lazily and reused across frames (one 16-byte 2x2 demo texture in the gallery) |
| Group targets | up to 4 full-viewport RGBA8 FBO textures, created lazily per depth (3.6 MB total at 640x360 when all four levels are used) |
| Demo image arena (`[16]u8`) | 16 bytes |
| Validation readback strip (`[8 * 640 * 4]u8`, only with `ZINUI_VALIDATE=1`) | 20,480 bytes on stack |

That is about 147 KB of explicit CPU state plus ~104 KB of GPU resources before
the platform/GL/driver baseline; no hidden per-frame allocations occur. The
host-stub executable (pure-Zincar app + C shim + test stub, **not a GPU or
window system**) measured **2,076 KB maximum RSS** locally with
`/usr/bin/time -v` before image texture support was added.

**Real Linux GL baseline (software Mesa llvmpipe under Xvfb, local
observation, not CI):** measured on Ubuntu 26.04.1 LTS, Linux
7.0.0-48-generic x86_64, Intel Xeon E5-2650L v4 (4 vCPU), Xvfb
2:21.1.22-1ubuntu1.3, Mesa 26.2.4-1ubuntu1~26.04.1 `llvmpipe` (LLVM 22.1.2,
256 bits; requested OpenGL 3.3 core, driver reports 4.6 core), GLFW 3.4-4,
with `/usr/bin/time -v` run inside `xvfb-run -a`:

| Binary (`--safe`, native x86-64) | Mode | Maximum RSS (`time -v`) |
| --- | --- | --- |
| default | `ZINUI_VALIDATE=1` | 108,028 KB (~105.5 MiB) |
| default | `ZINUI_SMOKE_FRAMES=3` | 107,656 KB (~105.1 MiB) |
| `--opt` | `ZINUI_VALIDATE=1` | 107,680 KB (~105.2 MiB) |
| `--opt` | `ZINUI_SMOKE_FRAMES=3` | 107,440 KB (~104.9 MiB) |

Example command (binaries built with the documented `emit-c-abi` + `cc`
recipe into a temp directory):

```sh
xvfb-run -a /usr/bin/time -v env ZINUI_VALIDATE=1 ./zinui_gl_opt
xvfb-run -a /usr/bin/time -v env ZINUI_SMOKE_FRAMES=3 ./zinui_gl_opt
```

The Xvfb server process is separate and is not included in these per-client
values; the ~105 MiB is dominated by the software Mesa/llvmpipe/GLX/GLFW stack
(shader JIT, driver allocations and shared libraries), not the ~146 KB of
explicit application buffers. The **50 MB RSS target for a real native GPU
application is not claimed as achieved** by this software-rendering baseline:
hardware-GPU Linux drivers and Windows/WGPU remain unverified or unimplemented.
The macOS Metal backend has since been implemented and measured (see "Verified on real
hardware" below): the full app measures 59-63 MB peak footprint and 86-90 MB max RSS, while
a minimal AppKit NSWindow + CAMetalLayer + 3 clear presents baseline measures
53.6 MB / 75.6 MB; the 50 MB target is not met on that machine.

The plan to stay inside the budget once real backends run:

- Keep one caller-owned UI arena, text arena, GPU state arena, instance buffer
  and glyph atlas sized at startup; reuse them across frames and never
  allocate in the frame/event/draw path. Use the dirty flag and damage rects
  to skip idle redraws and, where the backend can preserve buffers, to scissor
  partial updates.
- Use fixed instance capacity and a single reusable GPU buffer (or a small
  ring of 2–3 buffers) matching `zinui_gpu::instance_bytes`; upload each batch
  with a buffer offset rather than growing storage.
- Keep the glyph atlas as a 128×48 R8 texture (6,144 bytes), prefer no MSAA, and
  keep any offscreen layers bounded. The software oracle supports group
  layers with caller-owned offscreen scratch (`render_ex_layers`); the Linux GL
  host renders them into a bounded stack of four lazily created full-viewport
  RGBA8 FBO targets, created on first use and released on resize/teardown. The
  Metal host uses the same four-level bound with cached logical-viewport
  `BGRA8Unorm` textures and one command buffer per frame (see "Group layers on
  Metal" below).
- Limit platform resources explicitly: Linux GLFW/OpenGL context baseline;
  macOS `CAMetalLayer.maximumDrawableCount = 2`, shared `MTLBuffer`s, fixed
  SDF/glyph/image/group pipelines, no per-frame host allocations beyond the
  frame command buffer, its render pass encoders and the drawable, and an
  autorelease pool per frame. Image uploads use a
  bounded eight-slot cache keyed by arena offset/dimensions plus a caller
  revision; a texture is created and uploaded only on a miss, and evicted
  textures are released after the frame completes. There is no texture
  atlasing, mipmapping or linear filtering yet. Group targets are the same
  bounded lazy-cache pattern (four levels at logical viewport size).
- Account for the GPU/display driver baseline separately from UI/GPU buffers.
  Measure peak RSS on a fixed scene and input script with `/usr/bin/time -v`
  on Linux, `/usr/bin/time -l` plus `task_vm_info.phys_footprint` on macOS and
  Job Object/`GetProcessMemoryInfo` `PeakWorkingSetSize` on Windows, in both
  default and optimized builds, and publish per-subsystem buffer sizes next to
  the measurement. Only a real backend run can close the 50 MB budget item.

## GPU encoder core (`zinui_gpu`)

`zinui_gpu` consumes the unchanged headless-core draw list (`readonly i64[]`, 8-word commands)
and `readonly u8[]` text arena and converts them into GPU-oriented batches and
fixed-stride instance bytes. It is checked-safe (no `unsafe`, no OS/GPU calls,
no allocator) and caller-owned:

```
zinui_core draw list + text + optional RGBA8 texture arena
        |
        v
zinui_gpu::encode_tex(state, inst, cmds, text, tex, damage_x, damage_y, damage_w, damage_h)
        |
        +--> state header: clear color, viewport, damage rect/flags, counts, error
        +--> batch table: kind, scissor clip, layer id/depth, opacity, instance range, image texture key
        +--> instance bytes: 48-byte records uploaded verbatim by a backend
```

Public API highlights: `arena_words(max_batches)`, `instance_bytes(n)`,
`init(mem, inst, width, height, max_batches)`, `resize(state, w, h)`,
`build_atlas(atlas)`, `encode(...)`, `encode_tex(...)`, texture-cache sizing and
lookup (`tex_cache_words`, `tex_cache_init`, `tex_cache_acquire`,
`tex_cache_handle`, `tex_cache_set_handle`, `tex_cache_evicted`), plus read-only
accessors (`valid`, `batch_count`, `instance_count`, `batch_word`,
`instance_i32`, `damage`, `damage_flags`, `has_clear`, `clear_color`,
`last_error`, `viewport_w/h`). `encode(...)` is the original text-only entry
point and passes an empty texture arena, so image draw lists require
`encode_tex(...)`.
Errors: `ERR_INVALID = -1`, `ERR_FULL = -2`, `ERR_RANGE = -3`,
`ERR_DEPTH = -4`, `ERR_STACK = -5`, `ERR_SEQUENCE = -6`.

### Instance layout (48 bytes, 12 little-endian i32 words)

| Word | Byte offset | Field |
| --- | --- | --- |
| 0 | 0 | `x` (absolute pixel, offset already folded in) |
| 1 | 4 | `y` |
| 2 | 8 | `w` |
| 3 | 12 | `h` |
| 4 | 16 | `radius` (clamped rounded radius; image: texture arena byte offset) |
| 5 | 20 | `thickness` (border thickness; image: packed source dimensions) |
| 6 | 24 | `color` packed `0xRRGGBBAA` |
| 7 | 28 | `opacity` (accumulated layer alpha 0..255) |
| 8 | 32 | `shape`: 0 rect, 1 rounded, 2 border, 3 glyph, 4 image |
| 9 | 36 | `glyph` atlas cell 0..94 (shapes: 0); image packed dims for shape 4 |
| 10 | 40 | `scale` 1..16 for glyphs (shapes: 0) |
| 11 | 44 | reserved 0 |

For `SHAPE_IMAGE`, words 4/5 hold the texture arena byte offset and packed
15-bit source dimensions `(width << 16) | height` (each dimension must be
1..32767); `encode_tex(...)` validates the RGBA8 texture arena and emits
`BATCH_IMAGE` instances whose batch record repeats the same texture key.
Backends upload each image batch's source bytes as an RGBA8 texture on a cache
miss and sample it with nearest-neighbor integer fetches. `encode(...)` keeps
its original signature and passes an empty arena, so image draw lists require
the texture-aware entry point.

The data stays integral so the encoder never needs hosted float arithmetic:
backends convert coordinates/colors to floats in the vertex/fragment shader or
maps these exact i32 fields to Metal/Vulkan/D3D12/WebGPU integer attributes.

### Batch layout (16 i64 words)

| Word | Field |
| --- | --- |
| 0 | `kind`: 0 SDF (rect/rounded/border), 1 glyph, 2 image |
| 1–4 | scissor clip `x0, y0, x1, y1` (half-open viewport pixels) |
| 5 | innermost layer id (`-1` outside layers) |
| 6 | layer depth |
| 7 | accumulated opacity 0..255 |
| 8 | first instance index |
| 9 | instance count |
| 10 | first draw-list command index that created an instance |
| 11 | image texture arena byte offset (`B_TEX_OFF`; non-image: 0) |
| 12 | image packed source dimensions (`B_TEX_DIMS`; non-image: 0) |
| 13 | innermost layer mode (`B_LAYER_MODE`: 0 alpha, 1 group) |
| 14–15 | reserved 0 |

A new batch starts when kind, clip, layer id, layer depth or opacity changes;
image batches also split when their texture byte offset or packed source
dimensions change, so each image batch binds exactly one uploaded texture.
Tint and layer opacity remain per-instance fields inside that batch.
Stack pushes/pops that emit no visible instance never create empty batches,
except group-mode layers: those emit zero-instance `BATCH_GROUP_BEGIN` and
`BATCH_GROUP_END` marker batches whose clip words hold the group bounds, whose
`B_OPACITY` is the group opacity, and whose layer id/depth identify the nesting
level. Content batches between the markers carry `B_LAYER_MODE = 1` and leave
the group opacity out of instance alpha. Both native hosts implement the
markers with bounded offscreen targets (see "Group layers on GL" and "Group
layers on Metal" below); the software oracle remains the pixel reference.
`CLIP_PUSH`/`LAYER_PUSH` intersect the active clip; `OFFSET_PUSH` folds into
instance coordinates; alpha-mode layer opacity multiplies with truncating integer
division (`(alpha * opacity) / 255`) matching `zinui_sw`; text uses the 5x7 font,
maps non-printable bytes to `?`, advances `6 * scale` per byte and skips fully
clipped glyphs without skipping the pen advance. Degenerate/transparent/fully
clipped shapes are culled. Encoding is bounded by caller batch/instance
capacities (`ERR_FULL` leaves the completed prefix and records the error), and
coordinates outside i32 return `ERR_RANGE`. `CLEAR` is recorded in the header
and must precede geometry (`ERR_SEQUENCE` otherwise), which matches the core's
draw-list contract. Damage rectangles are clamped to the viewport and
classified as `DAMAGE_NONE`, `DAMAGE_PARTIAL` or `DAMAGE_FULL`; they do not
alter batching.

### Persistent image-texture cache

`zinui_gpu` exposes a backend-neutral, caller-owned cache table so hosts reuse
uploaded image textures across frames instead of re-uploading every batch:

- `tex_cache_words(slots)` / `tex_cache_init(mem, slots)` size and initialize an
  `i64[]` arena (`TEX_CACHE_MAX_SLOTS = 64`; the hosts use 8 slots = 60 words =
  480 bytes). `TEX_CACHE_WORDS` is the default arena size for `i64[]` storage.
- `tex_cache_acquire(cache, arena_offset, dims, revision)` returns a slot index.
  An identical key/revision is a hit and keeps the stored backend handle. A
  miss reuses the slot for the same offset/dimensions when only `revision`
  changed, claims a free slot, or evicts the least-recently-used slot.
  `tex_cache_hit(cache)` distinguishes hits; `tex_cache_evicted(cache)` returns
  the displaced handle (0 when none) so the host can release it;
  `tex_cache_evictions(cache)` counts evictions.
- `tex_cache_handle` / `tex_cache_set_handle` store the host's `GLuint` or
  `MTLTexture` pointer. `revision` is caller-owned: pass 0 for an immutable
  arena region, or bump it whenever bytes at the same offset/dimensions change.
- All cache operations are checked-safe integer logic with no GPU, OS or
  allocator calls. Accessors reject invalid arenas, slots and handles.

The GL and Metal hosts keep the arena in caller-owned storage, create textures
lazily, upload only on a miss, bind the cached handle on a hit, and release
evicted/teardown handles. The cache is bounded: a working set larger than the
slot count round-trips through LRU eviction rather than growing without limit.

### Glyph atlas

`zinui_gpu::build_atlas(out)` fills a deterministic `128x48` single-channel
image: 16 columns × 6 rows of 8×8 cells, each holding one 5×7 `zinui_font` glyph
in its top-left corner (non-printable bytes map to the `?` cell index 31).
Padding bytes are zero; the caller uploads the 6,144-byte buffer as an R8
texture and samples it with `texelFetch`.

## Optional Linux GLFW + OpenGL 3.3 prototype

`zinui_gl_app.zcr` is a hosted pure-Zincar translation unit (entry file, so C
import names stay exact; see the module-mangling FFI gap below). It declares
GLFW and OpenGL 3.3 core functions through the current C ABI and owns all
window setup, scene construction, shader sources, pipeline compilation/linking
logic, texture/VBO setup, event translation, batch decoding, scissor math,
draw calls and `hosted_entry`. `zinui_host_shim.c` is a tiny, header-free C
boundary (see below) with no UI or renderer logic.

Shaders are compiled from pure-Zincar `str` sources in `zinui_gl_app.zcr`:

- **Vertex shader** (`#version 330 core`): integer attributes
  `ivec4 a_rect` (x,y,w,h), `ivec4 a_params` (radius,thickness,color,opacity),
  `ivec4 a_shape` (shape,glyph,scale,flags), stride 48 bytes. There is no
  vertex buffer: six vertices per instance are generated from `gl_VertexID`
  and a `ivec2 u_viewport` integer uniform. Coordinates/colors become floats
  on the GPU.
- **SDF fragment shader**: computes rounded-box signed distance from `v_local`,
  `radius` and `half_size`; smoothstep coverage (`-0.5..0.5`) gives anti-aliased
  edges; border mode subtracts an inset rounded-box SDF. Output alpha is
  `color.a * opacity * coverage` with standard `GL_SRC_ALPHA` /
  `GL_ONE_MINUS_SRC_ALPHA` blending (GPU anti-aliasing/blending differs from
  the byte-exact software oracle, which remains the reference for deterministic
  pixels).
- **Glyph fragment shader**: converts local pixels to glyph pixels by `scale`,
  computes the 8×8 cell origin with integer arithmetic and fetches coverage
  from the R8 atlas with `texelFetch(u_atlas, cell + gp, 0).r`.
- **Image fragment shader**: decodes the packed source dimensions from
  `v_params.y`, maps local destination pixels to source texels with integer
  nearest-neighbor scaling, fetches the texel with `texelFetch(u_image, ...)`,
  multiplies RGB by the instance tint and alpha by `texel.a * tint.a *
  layer_opacity`. Each image batch binds the cached `GL_RGBA8` texture for its
  key, uploading it only on a cache miss.
- **Group fragment shader**: composites a finished offscreen group target. The
  quad always covers the full viewport so destination pixel (x,y) maps 1:1 to
  texel (x,height-1-y) (the FBO stores rows bottom-up), and the fragment scales
  premultiplied RGB and coverage by the group opacity. Blending with `GL_ONE` /
  `GL_ONE_MINUS_SRC_ALPHA` then reproduces `zinui_sw::group_blend_pixel`
  exactly; a scissor limits writes to the marker bounds intersected with the
  damage rectangle.

The loop polls GLFW, drains the callback event ring, maps keys/pointer/wheel/
char/resize/close events into `zinui_core` input events, intercepts clipboard
shortcuts, calls `zinui_core::frame_ext` with a bounded history arena, updates
the GLFW cursor from `cursor_at`, and when dirty calls `zinui_gpu::encode_tex`
with the image arena followed by GL viewport/scissor/clear/pipeline/uniform/
texture-upload/buffer/draw calls and `glfwSwapBuffers`.
Idle frames block in `glfwWaitEvents`. Clear color conversion is done in the
shim from packed RGBA8; clipping, offset and layer opacity are resolved by
`zinui_gpu` and encoded in scissor/opacity values. The app currently requests
full redraws (`partial = 0`) for swapchain correctness; `gl_render` also
supports partial-damage scissoring when the caller guarantees the drawable is
preserved.

### Group layers on GL

`gl_render` keeps an explicit group-target stack (`GL_MAX_GROUP_LAYERS = 4`):

- `BATCH_GROUP_BEGIN` lazily creates (or reuses) a full-viewport `GL_RGBA8`
  texture plus framebuffer at that depth, binds it, sets the full viewport and
  scissor, clears to transparent and switches to
  `glBlendFuncSeparate(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA, GL_ONE,
  GL_ONE_MINUS_SRC_ALPHA)` so content accumulates as premultiplied RGB with
  coverage alpha. Draw batches inside the group are scissored exactly like
  window batches (group clip intersected with damage).
- `BATCH_GROUP_END` rebinds the parent framebuffer (the next outer group FBO or
  framebuffer 0), composites the group texture once with its `B_OPACITY` through
  the group fragment shader and scissor = marker bounds intersected with damage,
  then restores the parent blend function, scissor and viewport. Nested groups
  therefore composite inner into outer before the outer opacity applies.
- Targets are recreated when the viewport size changes and deleted in
  `gl_destroy`. A fifth simultaneous nesting level returns `GL_ERR_GROUP`
  (`-16`) instead of drawing at full opacity.
- Memory accounting: each level costs `viewport_w * viewport_h * 4` bytes for
  the RGBA8 texture (plus the driver's framebuffer metadata), allocated only
  when a group layer reaches that depth. At 640x360 that is 900 KB per level
  and 3.6 MB for the full four-level bound; the gallery scene uses none and the
  validation scene peaks at two levels (1.8 MB at 640x360).

The offscreen pass inherits the FBO's bottom-up storage, so the composite
shader flips the texel Y while the draw batches keep the window's scissor math.
The fake GL stub in `tests/fixtures/c-abi/zinui_gl_stub.c` cannot read pixels;
an environment-gated (`ZINUI_GROUP_SMOKE`, set by the stub) deterministic nested
group pass instead exercises framebuffer creation, attachment, status, binds,
transparent clears, both blend modes, the two composites and teardown there.

Build and run on Linux x86-64 (requires GLFW/OpenGL development libraries and
a display; not a CI requirement):

```sh
./bin/zincar emit-c-abi --c-entry --safe --opt experiments/zinui/zinui_gl_app.zcr \
    --module-source experiments/zinui/zinui_draw.zcr \
    --module-source experiments/zinui/zinui_font.zcr \
    --module-source experiments/zinui/zinui_core.zcr \
    --module-source experiments/zinui/zinui_gpu.zcr \
    --module-source experiments/zinui/zinui_gallery.zcr > /tmp/zinui_gl.s
cc -std=c11 -c experiments/zinui/zinui_host_shim.c -o /tmp/zinui_shim.o
cc -std=c11 -no-pie /tmp/zinui_gl.s /tmp/zinui_shim.o \
    -lglfw -lGL -lpthread -ldl -lm -o /tmp/zinui_gl
/tmp/zinui_gl                              # interactive: close the window
ZINUI_VALIDATE=1 timeout 20 /tmp/zinui_gl # rendered-output + interaction checks
ZINUI_SMOKE_FRAMES=3 /tmp/zinui_gl        # bounded startup/present smoke
sh experiments/zinui/run_gl_linux.sh       # optional gated check; SKIP if no deps/display
```

Without a display but with `xvfb-run`, wrap the two checks as
`xvfb-run -a timeout 20 env ZINUI_VALIDATE=1 /tmp/zinui_gl` and
`xvfb-run -a timeout 20 env ZINUI_SMOKE_FRAMES=3 /tmp/zinui_gl`.
`run_gl_linux.sh` does exactly this gating and runs both checks.

For the LLVM backend, emit a library translation unit (no `--c-entry`), compile
with `clang -O2 -c`, and link it with a tiny C host that forwards `main` to
`int32_t hosted_entry(void)` plus the shim and GL libraries.

**What is actually executed:** `tests/c_abi_linux.py` emits the app for native
(`--c-entry`) and LLVM, checks required symbols and absence of direct
`glShaderSource` in Zincar, assembles/compiles objects, and links/runs both
against `tests/fixtures/c-abi/zinui_gl_stub.c`. The stub records shader sources
(including `fs_image` and `fs_group`), program links,
`glVertexAttribDivisor` instancing setup, atlas upload, RGBA8 image texture
upload/binding/deletion, offscreen group targets (framebuffer generation, bind,
color attachment, completeness check, transparent clear, both blend functions
and deletion), VBO allocation/instance uploads, scissor and draw calls and
injects cursor/button/key/char/scroll/resize/close callback events. This
fake-host path needs no GLFW/OpenGL development packages and stays in CI.

`sh experiments/zinui/run_gl_linux.sh` is the optional real Linux path. It builds
with `--safe --opt`, runs `ZINUI_VALIDATE=1` and then the bounded 3-frame
smoke against real GLFW + OpenGL 3.3 core, under `xvfb-run -a` when no display
is set, with a 20-second timeout per check. On the environment listed in the
RSS baseline above both checks pass locally; when the compiler, link libraries
or display are absent it prints `SKIP` and exits 0. Wired-in validation
(`ZINUI_VALIDATE=1`) covers:

1. A deterministic 640x360 `zinui_core` scene with clear color, opaque rect,
   rounded rect, border rect, 128/255 layer opacity, a clipped overflowing
   child, bitmap text (`Hi`, `Aa`, `Go`) and two image nodes (unmodified and
   color-tinted 2x2 RGBA8 sources scaled to 40x40). Layout rectangles are
   asserted before pixel checks.
2. Inline `glReadPixels` checks (declared directly in Zincar with a `*u8`
   pointer to a fixed array; no shim readback helper) for exact clear/fill/
   glyph colors, all four rounded corners staying clear, border ring vs inner
   fill vs outer corner, layer alpha blended over clear, scissor/clip edges,
   nearest-neighbor image quadrants and tint multiplication, and per-pixel
   comparison of `H`, `i`, `A`/`B` glyph cells against `zinui_font` bitmaps.
   No golden or whole-frame snapshot files are stored.
3. Hand-built group-layer command lists encoded through `zinui_gpu` and drawn
   by `gl_render`: two overlapping opaque children in a group at opacity 128
   over the opaque background (the overlap must equal the top child blended
   once), the same content as a legacy alpha layer (must differ), and a nested
   group pair (inner then outer opacity). Pixels are compared against the
   `zinui_sw` premultiplied model; the same block runs again after the resize to
   verify FBO targets are recreated.
4. A repeated full-frame render after `zinui_core::invalidate` compared by
   FNV-1a hash read back in bounded strips (self-consistency, not a committed
   hash), plus a clean-frame check that no redraw/encode/draw occurs.
5. Synthetic interaction through the real callback bridge/shim event ring:
   pointer move hover-over-button pixel blend, button press/release focus and
   click, TAB focus transfer, character callback appending `B` to the editable
   field with rendered `B` pixels checked, Ctrl+A/C/X/V clipboard commands,
   undo/redo history, readonly suppression, wheel event target/delta, cursor
   state (hand/I-beam/arrow), and hover clearing on move-away.
6. Real `glfwSetWindowSize` 640x360 -> 400x240: framebuffer-size callback
   through the shim ring updates `zinui_core`/`zinui_gpu` viewports, redraws at the
   new size and re-checks clear, rect, rounded corner, border fill, clip,
   layer, image and field glyph pixels, plus the group scenes.
7. Synthetic close callback consumed from the ring, close flag set, no
   redraw, then normal GL/window teardown.

Real readback caught one pipeline bug the fake GL stub could not see: the
instanced attributes were never given `glVertexAttribDivisor(..., 1)`, so the
quad geometry was scrambled; the Shader/GL setup now sets divisor 1 for all
three instance attributes and the host stub checks for it. `zinui_host_shim.c`
also gained two validation-only integer push helpers (`zinui_host_push_move_px`,
`zinui_host_push_scroll_px`) because hosted Zincar has no f64 literals/locals and
therefore cannot synthesize the f64 cursor/scroll callback arguments; see the
shim boundary below. **The validation still does not prove hardware-GPU
behavior, macOS/Metal, Windows or the 50 MB target**; see the memory baseline
caveats above.

### Linux host/FFI shim boundary (`zinui_host_shim.c`)

Everything except these narrow gaps is pure Zincar:

1. `zinui_gl_shader_source(shader, src)` — GLSL source parameters are
   `const GLchar *const *`, a pointer-to-pointer; the current C ABI cannot take
   the address of a local string pointer or form pointer arrays.
2. `zinui_gl_clear_color_rgba(rgba)` — `glClearColor` takes floats; hosted Zincar
   has f32/f64 transport only (no literals/arithmetic/conversions). The shim
   turns the packed RGBA8 integer into four floats.
3. `zinui_gl_vertex_attrib_ip_offset(index, size, type, stride, offset)` —
   `glVertexAttribIPointer` takes an integer byte offset as `const void *`;
   the ABI cannot cast an integer offset to a pointer.
4. `zinui_host_push_*` / `zinui_host_next_event` — a 128-entry integer event ring.
   GLFW callbacks need shared callback state, but hosted Zincar callbacks have
   no closures, module globals are scalar-only, and opaque handles cannot be
   created from pointers to caller storage. Pure-Zincar `export "C"` callbacks
   forward primitive events (the cursor/scroll f64 arguments are passed
   unchanged to the shim, which rounds cursor coordinates to pixels and
   remembers the last cursor for button events). Event-to-`zinui_core`
   translation remains in Zincar.
5. `zinui_host_push_move_px(x, y)` / `zinui_host_push_scroll_px(x, y)` —
   validation-only integer ring pushes for synthetic pointer/wheel checks.
   Hosted Zincar has no f64 literals/locals, so it cannot call the f64
   cursor/scroll callbacks or push f64 values itself; these helpers inject the
   same MOVE/SCROLL entries that the real callbacks would produce. Other input
   callbacks (`key`, `char`, `mouse_button`, `framebuffer_size`, `close`) are
   invoked directly as exported Zincar functions in validation mode.

`glfwGetClipboardString`/`glfwSetClipboardString` and the standard cursor
APIs are declared directly in `zinui_gl_app.zcr`; no clipboard or cursor shim
wrapper was needed. `glReadPixels` is likewise declared directly and called with
`ptr()` of a fixed `[N]u8` array. The
remaining FFI friction observed for readback is the lack of a general mutable
byte-buffer borrow (`cbytes` is read-only and `*u8` borrows a fixed array with
no explicit length), so validation reads in a bounded fixed-size strip.

The shim declares only the three GL prototypes it needs and has no GLFW/OpenGL
headers, so it compiles on systems without development headers; linking still
requires the GL library (`-lGL`).

## macOS backend: native AppKit + CAMetalLayer + Metal

Status: **native macOS backend implemented and executed on macOS arm64 entirely in Zincar**.
The AppKit/CAMetalLayer/Metal host lives in `zinui_metal_app.zcr`: it imports Objective-C runtime
C entry points, calls `objc_msgSend` through `c_fncast` typed function pointers using direct
by-value C aggregates (`NSRect`/`NSPoint`/`NSSize`, `MTLViewport`/`MTLScissorRect`/
`MTLClearColor`/`MTLRegion`) and hosted `f32`/`f64` values, and builds all state in Zincar. There is no C host source, no Objective-C source (`.m`), no `-fobjc-arc`, no GLFW and no
OpenGL on this path (the binary links only Foundation, Cocoa, QuartzCore and Metal;
`run_metal_macos.sh` checks that with `otool -L`). `zinui_core`, `zinui_gpu`, the 48-byte instance
stream, batch table, atlas, shader/batch/scissor logic and event/host loop are pure Zincar and
portable; the Linux prototype files are untouched.

### Files

| File | Role |
| --- | --- |
| `zinui_metal_plan.zcr` | Checked-safe planning: full vs partial clear mode, damage clear quad, batch scissor intersection, pipeline selection, host event kinds and macOS key-code mapping. |
| `zinui_metal_shaders.zcr` | MSL source: `vs_main` (six-vertex quad from `[[vertex_id]]`, 12-word instance load by `[[instance_id]]`, logical viewport uniform), `fs_sdf` (rounded-box SDF, smoothstep AA, border inset), `fs_glyph` (`texture2d<float, access::read>` R8 atlas), `fs_image` (`texture2d<float, access::read>` RGBA8 image + tint), `fs_group` (1:1 top-left-origin group target read, premultiplied RGB/coverage scaled by group opacity). |
| `zinui_metal_app.zcr` | Pure-Zincar entry: FFI declarations, resource setup, `metal_render` (plan -> frame begin -> buffer upload -> clear quad -> per-batch scissor/pipeline/texture upload/draw with bounded group render passes and one composite per group -> present), event translation, scenes, inline self-test and `hosted_entry`. |
| `zinui_metal_app.zcr` (host section) | Pure-Zincar runtime host: `NSApplication`/`NSWindow`, layer-backed `CAMetalLayer` view, Retina `drawableSize`, event pump/ring, direct typed `objc_msgSend` wrappers, Metal object creation, bounded persistent RGBA8 image-texture cache, cached offscreen group targets, frame encoder/passes/present and one-pixel target readback. |
| `run_metal_macos.sh` | Build (clang + frameworks), no-OpenGL/GLFW link check, inline self-test, 3- and 60-frame smoke with `/usr/bin/time -l` memory output. |

### Build and run

```sh
experiments/zinui/run_metal_macos.sh   # build + self-test + 3/60-frame smoke + measured memory
```

or manually:

```sh
./bin/zincar emit-c-abi --target=macos-aarch64 --c-entry --safe --opt \
    experiments/zinui/zinui_metal_app.zcr \
    --module-source experiments/zinui/zinui_draw.zcr \
    --module-source experiments/zinui/zinui_font.zcr \
    --module-source experiments/zinui/zinui_core.zcr \
    --module-source experiments/zinui/zinui_gpu.zcr \
    --module-source experiments/zinui/zinui_sw.zcr \
    --module-source experiments/zinui/zinui_metal_plan.zcr \
    --module-source experiments/zinui/zinui_metal_shaders.zcr \
    --module-source experiments/zinui/zinui_gallery.zcr > /tmp/zinui_metal.s
clang /tmp/zinui_metal.s \
    -framework Foundation -framework Cocoa -framework QuartzCore -framework Metal -o /tmp/zinui_metal
ZINUI_SELFTEST=1 /tmp/zinui_metal         # inline assertions; exit 0 on pass
ZINUI_SMOKE_FRAMES=3 /tmp/zinui_metal     # bounded window/present smoke
ZINUI_SMOKE_FRAMES=60 /tmp/zinui_metal    # longer present loop (memory stability)
ZINUI_DEBUG=1 /tmp/zinui_metal            # debug mode: F12 toggles FPS overlay
ZINUI_DEBUG=1 ZINUI_FPS=1 /tmp/zinui_metal  # start with FPS overlay visible
/tmp/zinui_metal                             # interactive window; close it to exit
```

### Responsibility split

**Pure Zincar (`zinui_metal_app.zcr` + `zinui_metal_plan` + `zinui_metal_shaders`):**

- Shared `zinui_core` tree/layout/input/damage and `zinui_gpu` batching, transforms, scissor stack,
  layer alpha, culling, damage and capacity bounds (unchanged).
- `zinui_metal_plan` decides `CLEAR_LOAD`/`CLEAR_FULL`; for a partial frame with damage it reserves
  one extra instance (`FLAG_CLEAR_QUAD`, index = `instance_count`) as an SDF rectangle in the clear
  color covering the damage rectangle, intersects each batch clip with the damage rectangle, and
  selects the SDF, glyph or image pipeline. If the instance buffer has no room for the clear quad it
  falls back to a full clear (no partial scissor), so the frame stays correct. All branches are
  tested headlessly by `tests/zinui_metal.zcr`.
- MSL sources (`zinui_metal_shaders.zcr`): instance data stays integer on the CPU; the vertex shader
  reads `device const int *inst` at `inst + iid * 12`, converts rect/color/opacity and the unpacked
  source image dimensions to floats (`uint` color bits are masked before conversion so 0xRRGGBBAA
  survives), and maps logical pixels to NDC with `constant int2 &viewport`. Fragments use
  `discard_fragment()`; `fs_image` maps local destination pixels to integer source texels and
  multiplies by the per-instance tint.
- `hosted_entry`: smoke and interactive mode, plus `ZINUI_SELFTEST=1`. The loop pumps AppKit
  events, drains the ring into `zinui_core`, calls `zinui_core::frame`, encodes with
  `zinui_gpu::encode_tex` and the caller-owned image arena when dirty, and renders via
  `metal_render`; idle frames block in
  `zinui_metal_wait_events`. Window frames use full redraws (`partial = 0`); partial damage is used on
  persistent offscreen targets.

**Pure-Zincar runtime host (`zinui_metal_app.zcr` host section):**

- No C or Objective-C host source and no host compiler step: the link line contains only the
  emitted Zincar object and the four frameworks. Objective-C runtime calls (`sel_registerName`,
  `objc_getClass`, `objc_msgSend` via typed `c_fncast`, `objc_retain`/`objc_release`,
  autorelease pools) are declared directly in Zincar.
- `NSApplication` (regular activation policy, Quit menu, `finishLaunching`), `NSWindow`
  (`releasedWhenClosed = NO`, resizable/titled/closable), layer-backed `CAMetalLayer` view
  (`BGRA8Unorm`, `framebufferOnly`, `maximumDrawableCount = 2`), Retina `contentsScale`/
  `drawableSize` and direct typed `objc_msgSend` calls for by-value struct/float APIs (`NSRect`,
  `NSPoint`, `NSSize`, `NSRange`, `MTLViewport`, `MTLScissorRect`, `MTLClearColor`, `MTLRegion`,
  `NSEvent` creation) using Zincar's extern C aggregate and hosted float support. `NSError **`
  out slots for `newLibraryWithSource:options:error:` and
  `newRenderPipelineStateWithDescriptor:error:` use typed `**u64` pointer signatures with
  writable `&error_slot` values. No `NSInvocation`/`RawSlot` forwarding and no manual
  IEEE-754 bit construction remains.
- Event-driven AppKit bridge: `objc_allocateClassPair`/`class_addMethod` create Zincar IMP
  subclasses of `NSView` (mouse/key/scroll responders, `isFlipped`, `acceptsFirstResponder`,
  `makeBackingLayer`) and `NSObject` (`NSWindowDelegate` `windowWillClose:`/`windowDidResize:`).
  The view is registered as `NSTextInputClient`; every protocol method (`insertText:`,
  `setMarkedText:selectedRange:replacementRange:`, `markedRange`, `selectedRange`,
  `firstRectForCharacterRange:actualRange:`, `characterIndexForPoint:`, etc.) is a direct Zincar
  IMP using the by-value C aggregate ABI for `NSRange`/`NSPoint`/`NSRect`. No
  `forwardInvocation:` or protocol signature forwarding is used. The event pump only dequeues
  `NSApplication` events and calls `sendEvent:`; responder/delegate callbacks push
  key/mouse/scroll/resize/close/IME events into the shared 256-entry ring. Gallery controls
  use fixed logical-point sizes (buttons 78x22, fields/toggles/sliders 164 px wide); the left
  and middle cards stay 196 px wide while the right card and its scroll list use auto sizing
  to absorb extra width and height, and the cards fill the remaining content height. Resizing
  reflows containers without scaling widgets. The window has a 640x360 minimum content size,
  the delegate renders a frame synchronously from `windowDidResize:` during AppKit's
  live-resize tracking loop, and the view's `setFrameSize:` IMP renders synchronously before
  AppKit commits the resize transaction so drawable size and layer bounds change together.
  Live resize in the gallery does not enqueue stale `EV_RESIZE` records behind AppKit's
  tracking loop. `windowWillStartLiveResize:` switches the layer to
  `presentsWithTransaction = YES` only for live resize, so new drawables commit with AppKit's
  resize transaction; `windowDidEndLiveResize:` restores asynchronous presentation for normal
  frames (so the initial frame appears immediately). The layer keeps old drawables top-left
  anchored over the scene background color between updates.
- `c_ptrcast` carries the `HostState` pointer through one module-level scalar cell so exported
  Zincar callbacks can recover the host state from their `self`/`_cmd` IMP context.
- Metal plumbing: device, command queue, `newLibraryWithSource` from the MSL string, four
  pipelines from scalar options (`BGRA8Unorm`; source-alpha blending for content, premultiplied
  `ONE`/`ONE_MINUS_SRC_ALPHA` for the group composite), R8 atlas `replaceRegion`,
  a bounded persistent image-texture cache (`zinui_gpu::tex_cache_*`) whose `RGBA8Unorm`
  textures are created and uploaded on a cache miss with `replaceRegion`, reused across frames
  on a hit, and released after the presenting frame completes when evicted; shared `MTLBuffer`
  create/write, offscreen `BGRA8Unorm` targets, render pass descriptors (one command buffer with
  an initial pass plus one pass per group begin/end), `MTLViewport` (current pass texture),
  `MTLScissorRect` (logical rectangles scaled to the current pass texture and clamped inside the
  host), `MTLClearColor` from packed RGBA8,
  `setVertexBytes` viewport/composite uniforms, instanced `drawPrimitives`, `presentDrawable`/
  `commit`/`waitUntilCompleted`, and `zinui_metal_target_read_pixel` (`getBytes` of one pixel
  converted to 0xRRGGBBAA).
- Test hooks (`zinui_metal_test_*`) synthesize real `NSEvent` objects through direct typed
  `objc_msgSend` calls and deliver them through the same dynamic responder methods and direct `NSTextInputClient` IMPs
  (deterministic even when the unbundled process is not frontmost), resize/close/miniaturize
  the real window, or inject one ring event for kinds AppKit cannot easily synthesize (scroll).
  While the inline self-test runs, the responder drops live hardware events (the posted events
  set a `synth` flag for their own synchronous dispatch), so a moving physical mouse cannot land
  in the ring after a synthetic move and break an assertion.
  `phys_footprint` diagnostics are currently 0 in the pure-Zincar host; memory is measured with
  `/usr/bin/time -l`.

### Group layers on Metal

`metal_render` implements the group marker batches with a bounded target cache
(`METAL_MAX_GROUP_LAYERS = 4`, caller-owned `groups` words
`[viewport_w, viewport_h, texture per depth]`):

- `BATCH_GROUP_BEGIN` lazily creates (or reuses) a logical-viewport
  `BGRA8Unorm` texture at that depth, ends the current encoder and starts a new
  render pass in the same `MTLCommandBuffer` into that texture. The pass clears
  the whole target to transparent and keeps the content pipelines' existing
  straight-alpha blend (`SOURCE_ALPHA`/`ONE_MINUS_SOURCE_ALPHA`, alpha
  `ONE`/`ONE_MINUS_SOURCE_ALPHA`), so blending into the cleared target
  accumulates premultiplied RGB with coverage alpha exactly like
  `zinui_sw`'s group buffer. Content batches are scissored by their batch clip,
  which `zinui_gpu` has already intersected with the group bounds and damage.
- `BATCH_GROUP_END` ends the group pass, resumes a pass on the parent target
  with `MTLLoadActionLoad` (the next outer group texture, or the frame's root
  drawable/offscreen texture), and draws one full-viewport quad with
  `fs_group` and a dedicated premultiplied pipeline
  (`ONE`/`ONE_MINUS_SOURCE_ALPHA` for RGB and alpha). The marker bounds
  intersected with the damage rectangle become the scissor; the fragment
  samples the group texture 1:1 at logical pixels (Metal's top-left origin needs
  no Y flip, unlike the GL FBO path), scales premultiplied RGB and coverage by
  `B_OPACITY`, and discards zero coverage. After the composite, the next batch
  rebinds its own pipeline/scissor, so parent state is restored.
- Nested groups therefore composite inner into outer before the outer opacity
  applies once; sequential groups reuse the same one command buffer and the
  same four cached textures. A frame costs one command buffer and
  `1 + 2 * (group begin/end pairs)` render passes, and there is no
  per-frame target allocation after the first frame at a given viewport.
- Targets are released when the viewport changes (checked before every frame)
  and at teardown. Each level costs `viewport_w * viewport_h * 4` bytes: at
  640x360 that is 900 KB per level and 3.6 MB for the full four-level bound.
  The targets are created at logical resolution, so Retina group content is
  composited at logical resolution (matching the GL host) and upscaled by the
  final drawable pass.
- A fifth simultaneous nesting level, an unbalanced marker sequence, or an
  out-of-range opacity fails the frame with `METAL_ERR_STATE` instead of
  drawing the enclosed content at full opacity. All passes share the frame's
  command buffer, which is committed and waited on once in
  `zinui_metal_frame_present`; the target textures stay alive through the cache
  until the frame completes.

The inline `ZINUI_SELFTEST` scenes build group draw lists directly through
`zinui_gpu` (the core tree still only emits alpha-mode layers): two overlapping
opaque children at opacity 128, the same content as a legacy alpha layer, and
a nested pair. Overlap/background/nested pixels are compared against the
premultiplied `zinui_sw::group_blend_pixel` model within 3 per channel, and the
legacy alpha pixel must differ from the single group composite. The headless
`tests/zinui_metal.zcr` suite locks the `fs_group` source invariants (1:1
top-left read without a Y flip, opacity scaling, zero-coverage discard); the
real pass/pixel/scissor behaviour runs only in the macOS self-test.

### Verified on real hardware

Environment: macOS 27.2.1 (26B131), Apple A18 Pro (arm64, Metal 4, built-in Retina display,
`backingScaleFactor` 2), Apple clang 21.0.0, `MTLCreateSystemDefaultDevice` name "Apple A18 Pro".
Run on 2026-12-24 with `experiments/zinui/run_metal_macos.sh` at the current head
(image texture upload and sampling included). The persistent texture cache landed after that run;
the current self-test additionally renders the same scene twice and fails unless the second frame
reuses the uploaded texture, so a fresh hardware run is still required. Offscreen Metal group
layers landed after that run as well: they are compile-checked for macOS arm64 and the inline
self-test now asserts their pixels, but no macOS hardware has executed the group path yet
(the remaining verification item).

- **Image textures** (220x80 target): a 2x2 RGBA8 demo texture drawn as a 14-px quad returns the
  red, green, blue and white quadrant colors at nearest-neighbor sample points, and the tinted
  quad matches `rgba(128, 0, 0, 255)` within 1 per channel — PASS.

- **Offscreen pixel readback** (220x80 target, full frame, 0xRRGGBBAA values): clear color at (1,1);
  solid rect interior = exact RGBA; rounded-rect center = exact RGBA and corner pixel = clear;
  border-only box hollow center = clear and 4-px ring = border color; clipped container draws its
  60-px child only inside the 30-px clip (inside = child color, just outside = clear); 128/255
  layer alpha matches `(src*128 + dst*127)/255` within 3 per channel and differs from both source
  and clear; glyph 'A' ink pixel and background pixel inside the label rectangle match the
  `zinui_sw` oracle exactly — PASS.
- **Partial damage** on the persistent target: frame 1 clears blue and draws red (10,10,20,20) and
  magenta (60,10,20,20); frame 2 is encoded with damage (56,6,28,28), turns the first rect green
  and draws yellow (62,12,10,10). With `partial = 1`: (15,15) stays old red (outside damage),
  (70,25) is cleared from magenta to blue by the clear quad, (66,16) is the new yellow rect,
  (57,7) and far background stay blue — PASS.
- **Real window** (320x200 logical -> 640x400 drawable at 2x): presented drawable frames; synthetic
  mouse move sets `hot == button` and changes the button pixels (hover overlay) and clears when
  moved away; synthetic click sets `clicked`/`focus == button` and renders the 2px focus ring pixel
  (`COLOR_FOCUS`); click into the editable field + synthetic key 'a' appends one text byte; injected
  wheel event accumulates `wheel_dy == -3` with the field as target; Tab moves focus, Escape clears
  it; `setContentSize:(400,240)` delivers resize, core and gpu viewports become 400x240, drawable
  becomes 800x480, and a 50% bar reflows 148 -> 188 px; `[window close]` delivers the close event
  and `should_close` becomes 1 — PASS.
- **Bounded smoke**: `ZINUI_SMOKE_FRAMES=3` and `=60` exit 0 after creating the window, presenting
  frames and destroying resources; interactive mode waits for events and exits on close.
- **Desktop integration**: Cmd+A/C/X/V through shared `zinui_core::edit_command` / clipboard APIs
  (selection/copy/cut/paste cycles through NSPasteboard including UTF-8), Cmd+Z/Shift+Cmd+Z through
  the caller-owned history arena and `frame_ext`, cursor policy via `zinui_core::cursor_at` (hand over
  button, I-beam over field, arrow away), IME preedit/commit/cancel through the dynamic
  direct `NSTextInputClient` IMPs into `zinui_core::ime_*`, and programmatic
  miniaturize/deminiaturize with visibility flip, skipped frame and recovered render — PASS.
- **Debug FPS overlay:** `ZINUI_DEBUG=1` enables debug mode; F12 toggles a
  right-aligned FPS readout reserved in the gallery header (hidden by default,
  so normal layout is unchanged). When visible, the loop paces frames with an
  8 ms event wait and reports presented frames over a 0.5 s wall-clock
  `systemUptime` window; `ZINUI_FPS=1` starts with it visible for captures.
  Ordinary frames do no FPS work when debug mode is off.

**Memory (measured, 50 MB target NOT claimed):** `/usr/bin/time -l` on the smoke binary unless
noted:

| Run | Maximum RSS | Peak memory footprint |
| --- | --- | --- |
| 3 frames (640x360 window, pure-Zincar host) | 86.6-91.3 MB | 59.6-60.7 MB |
| 60 frames (640x360 window, pure-Zincar host) | 88.9-91.5 MB | 59.7-64.4 MB |
| Earlier C-hosted run (3/60 frames) | 84.8-85.1 MB | 57.8-58.2 MB |
| Inline self-test (`phys_footprint` prints 0 in the pure-Zincar host) | - | - |
| Optional baseline: minimal NSWindow + CAMetalLayer + device + 3 clear presents (no Zincar, no shaders) | 75.6 MB (75,612,160 B) | 53.6 MB (53,560,208 B) |

Reading: the floor is the platform — a minimal AppKit window with a CAMetalLayer and three cleared
drawables already costs ~53.6 MB peak footprint / ~75.6 MB max RSS here. The pure-Zincar app sits
~6 MB footprint above that floor (runtime-compiled MSL library, four pipelines, atlas texture,
98 KB instance buffer, Zincar code and pure-Zincar host); 3- and 60-frame runs measured
59.6-63.4 MB footprint (drawable/driver allocation variation; the 3-frame footprint stayed at
59.6-59.8 MB across runs). **The 50 MB footprint target is not met**; on this machine it is below
the minimal AppKit + CAMetalLayer floor. Zincar-side buffers are small
(gallery scene: 96 KB UI arena, 4 KB text, 98 KB instance buffer, 6 KB atlas, 16 KB GPU arena,
480 bytes texture-cache table; self-test adds one 70 KB software framebuffer and a 12.8 KB
pixel-scene arena, plus a 320x80 readback target and a 6-word group-target cache
for the group scenes). The image path adds one 16-byte demo arena and up to eight cached 2x2 RGBA8
textures created once per key and released after the presenting frame when evicted. Group layers
add up to four cached logical-viewport BGRA8 targets (`viewport_w * viewport_h * 4` bytes each,
900 KB per level / 3.6 MB for all four at 640x360), allocated only when a group reaches that
depth and released on viewport change or teardown; the gallery scene emits no group layers, and
the self-test peaks at two levels (204.8 KB at 320x80). The
2026-12-24 run on the same machine measured 89.2-90.5 MB RSS / 60.1-60.7 MB footprint for
3 frames and 88.9-90.7 MB / 60.2-64.4 MB for 60 frames, inside the ranges above. The cache and
group-target changes came after that measurement and have not been re-measured on hardware.

### Desktop integration (second cut)

Building on the window/event path above:

- **Shared editing and history.** `zinui_metal_plan::command_key` maps macOS
  key codes to `zinui_core::KEY_*`; `zinui_core::edit_command` provides the shared
  Command/Control shortcut policy (A/C/X/V/Z/Shift+Z/Y). The app allocates a
  caller-owned history arena with `zinui_core::edit_init` and calls
  `zinui_core::frame_ext(ui, text, hist)`. Cmd+A/Z/redo go through core key
  events; the app consumes all Command keys and implements copy/cut/paste with
  `zinui_core::edit_copy`/`edit_cut`/`edit_paste`. Clipboard bytes cross as
  explicit UTF-8 buffers through `zinui_metal_pasteboard_set` and
  `zinui_metal_pasteboard_copy` (writable byte view); cut records one undo snapshot
  and paste is an atomic bounded edit.
- **Cursor shapes.** After each frame the app calls `zinui_core::cursor_at(ui, x,
  y)`, so disabled/readonly nodes and scrollbar hits share the same policy as
  the Linux/headless core; the pure-Zincar host applies `NSCursor`
  arrow/I-beam/hand and records the requested kind for the self-test.
- **IME and text-input state.** The dynamic `NSView` subclass conforms to
  `NSTextInputClient`; `insertText:`, `setMarkedText:selectedRange:...`,
  `unmarkText`, range queries, `firstRectForCharacterRange:...` and
  `doCommandBySelector:` are direct Zincar IMPs using by-value
  `ZcRange`/`ZcPoint`/`ZcRect` C aggregates. They push preedit/commit/cancel
  events with UTF-8 payload bytes. Zincar drains them into
  `zinui_core::ime_update_preedit`/`ime_commit`/`ime_cancel` and stores focused
  field text, caret UTF-16 offset and caret rectangle in host state each frame.
  `keyDown:` calls `NSTextInputContext handleEvent:` for non-Command keys.
- **Minimize / occlusion recovery.** `zinui_metal_window_visible` reports
  visible, non-miniaturized and (when the app is active) occlusion-visible;
  `zinui_metal_wait_events_for` waits up to a bounded time. When the layer
  returns no drawable, `metal_render` returns `METAL_SKIP` (never a fatal
  error); the interactive loop remembers the skipped frame, polls briefly and
  retries with an invalidated UI until a drawable is available again.
- Verification in `ZINUI_SELFTEST=1`: Cmd+A/C/X/V plus shared Cmd+Z and
  Shift+Cmd+Z over synthetic Command-key events (selection/copy/cut/paste
  cycles through NSPasteboard), IME preedit/commit/cancel through the dynamic
  direct `NSTextInputClient` IMPs into `zinui_core::ime_*`, cursor kind over
  button/field/background, and programmatic miniaturize/deminiaturize with
  visibility flip, skipped frame and recovered render.

### Limits of this first cut

- Window rendering uses full redraws (`partial = 0`), like the Linux prototype: `CAMetalLayer`
  drawables rotate and are not guaranteed preserved. Partial-damage rendering is implemented and
  verified on a persistent offscreen target, not on the rotating drawable.
- MSL is compiled at runtime via `newLibraryWithSource` (startup cost; no offline `.metallib`).
- No MSAA; SDF edges are analytic AA and may differ from the software rasterizer by about a pixel at
  rounded/border boundaries. Interiors, flat areas, opaque glyph pixels and clear regions are exact
  and asserted against `zinui_sw`/constants.
- The 5x7 bitmap atlas is the only font path; no shaping, rich text or proportional metrics. The
  Metal host wires single-line editing/history and direct `NSTextInputClient` IMPs, but
  an actual system input-method candidate session is not driven by the automated selftest; there
  is no accessibility bridge, drag-and-drop/multi-touch, or multi-line widget scene; text and
  candidate rendering use the 5x7 bitmap path. Cursor policy is verified by the requested host
  cursor kind, not by a screen capture of the system cursor.
- Retina is verified at scale 2; non-integer scales round logical scissor rectangles to drawable
  pixels. Live-resize flooding is not stress-tested.
- Only macOS arm64 is built and linked (`emit-c-abi --c-entry` native support); macOS x86-64 has no
  hosted C ABI target and is not supported.
- Verification synthesizes real NSEvent objects through direct typed `objc_msgSend` calls and delivers them through
  the same dynamic responder/protocol methods plus real window resize/close/miniaturize;
  production mode dequeues NSApplication events and calls `sendEvent:` (AppKit callbacks drive
  the view/delegate). This keeps tests deterministic when an unbundled process is not the
  frontmost app. No human interactive driving session or screen-capture baseline was recorded.
  Clipboard reads use writable Zincar byte views; no host-owned string buffer is returned.
  `phys_footprint` diagnostics print 0 in the pure-Zincar host; `/usr/bin/time -l` provides the
  memory numbers.

### FFI and language gaps exposed by Metal/AppKit

The hosted C ABI now covers C scalars, opaque handles, borrowed strings/byte
buffers, `mut cbytes` output buffers, `out` handle slots, extern C struct/union
pointer access with `sizeof`/`alignof`/`offsetof`, callbacks, typed
function-pointer/pointer casts (`c_fncast`/`c_ptrcast` in `spec/c-abi.md`) and
Mach-O arm64 GOT loads for taking addresses of imported C functions. The whole
macOS AppKit/Metal host is now Zincar; remaining gaps are:

1. **No Objective-C language-level class/protocol syntax**: dynamic classes,
   protocol registration and IMPs use the runtime C API (`objc_allocateClassPair`,
   `class_addMethod`, `class_addProtocol`) plus `c_fncast`/`c_ptrcast` in Zincar.
   Struct-valued protocol IMPs use the by-value extern C aggregate ABI; no
   `forwardInvocation:` fallback is needed.
2. **C ABI coverage includes aggregates and variadics**: whole-value aggregate
   arrays, `extern "C"` enums/constants, packed/aligned records, direct
   variadic C calls, typed function-pointer casts and hosted f32/f64 literals
   and arithmetic are implemented; remaining limits are tracked in
   `spec/c-abi.md`.
3. **Hosted formatting is minimal**: `objc_msgSend` uses typed function
   pointers (`c_fncast`); printf-style helpers are unavailable, so diagnostics
   write through libc `write`/`puts`.
4. **Float literal rules stay mode-specific**: standalone programs keep the
   documented explicit-conversion restrictions, while hosted code may use
   f32/f64 literals and arithmetic; shader math remains in MSL/GLSL.
5. **Callbacks have no closures/capture and module globals are scalar-only**;
   caller-owned state is passed explicitly through Zincar helper parameters and
   `alloc`-backed extern C structs, not closures.
6. **No aggregate globals/heap escape across hosted calls**: `alloc` is
   function-frame scoped and Objective-C object lifetimes use explicit
   retain/release with autorelease pools around host calls.
7. **`--c-entry` is native Linux x86-64/macOS arm64 only**: macOS x86-64
   hosted C ABI is explicitly rejected; LLVM and Windows need a small host
   forwarding `hosted_entry`.
8. **No wasm/WebGPU host imports or linear-memory bindings**; no allocator/
   threading ownership protocol; no module-level string constants or hosted
   f-string/number formatting.

## Portable shader/batch mapping across backends

The GPU contract is the batch table + 48-byte instance stream + R8 glyph atlas
+ caller-owned RGBA8 image arena, not GLFW/GL specifically:

| Concept | OpenGL 3.3 (Linux prototype) | Metal (macOS backend) | Vulkan / D3D12 / WebGPU |
| --- | --- | --- | --- |
| Instance stream | 3 `ivec4` attributes, stride 48 | `device const int32_t*` indexed by `[[instance_id]]`, buffer offset per batch | storage/vertex buffer with `int4` loads, `instance_index`, or wasm linear-memory slice |
| Quad | `gl_VertexID` 6 vertices, `glDrawArraysInstanced` | `[[vertex_id]]` 6 vertices, instanced draw | `vertex_index` 6 vertices, instanced draw |
| Viewport | `ivec2` uniform | `constant int2` buffer/argument | uniform/storage buffer integer viewport |
| SDF shapes | rounded-box SDF smoothstep coverage; border inset | same algorithm in MSL fragment function | same shader math in SPIR-V/HLSL/WGSL |
| Glyphs | R8 atlas + `texelFetch` | R8Unorm texture + `read`/nearest sample | R8 texture + integer texel fetch/nearest sample |
| Images | cached `GL_RGBA8` upload per texture key + `texelFetch`/tint | cached `RGBA8Unorm` upload per texture key + `read`/tint | RGBA8 texture + integer texel fetch/tint |
| Clip/layer | per-batch scissor + opacity in instance | `setScissorRect` + opacity in instance | scissor rect per batch, opacity attribute |
| Clear/damage | clear color + optional scissor | clear color from RGBA8 + optional damage rect | clear value + scissor/partial pass |
| Layer opacity | per-instance alpha for alpha layers; bounded offscreen RGBA8 FBO stack + premultiplied group composite for group layers | per-instance alpha for alpha layers; bounded cached BGRA8 group targets + premultiplied `fs_group` composite | per-instance alpha; offscreen group targets |

The software renderer remains the deterministic reference oracle; GPU
rendering intentionally differs by anti-aliased coverage and normalized
blending.

## WebGPU / wasm path (planned)

`zinui_core`, `zinui_sw` and `zinui_gpu` use only integers, slices and fixed arrays,
so they remain suitable for a wasm target. WebGPU maps the same stream to
render passes/pipelines, scissor rects, instance data with integer attributes,
an R8 atlas texture, RGBA8 image textures and damage rects; wasm needs bounded linear-memory arenas
(`arena_words` already makes sizing explicit), 32-bit pointer/usize awareness
at the FFI boundary, host imports for surface/device/queue/pipeline creation,
and a thin JS/WASI bridge for input events and `requestAnimationFrame` pacing.
No wasm/WebGPU code is implemented or tested here.

## Current scope limits and next steps

These foundations deliberately still omit: Windows and WebGPU/wasm backends,
hardware-GPU Linux RSS, a met 50 MB target, text shaping/rich text, absolute
positioning, rounded clip masks, scrollbar
theming/momentum scrolling, multi-touch and native macOS/Linux accessibility
bridges. Shared editing/history/IME/scrollbar/disabled-readonly/accessibility-query
APIs are implemented and tested in `zinui_editing`; the macOS Metal host wires
editing history, clipboard, native IME, cursor policy, text-input state,
coalesced resize, debug FPS overlay and a shared gallery. The Linux GL host
wires the shared history, clipboard, cursor, IME and accessibility-query
integration as well. Shared image commands, core image nodes, nearest-neighbor
software rendering, GPU image batch/instance encoding and actual GL/Metal
texture upload + shader sampling are implemented (`OP_IMAGE`,
`zinui_sw::render_ex`, `zinui_gpu::encode_tex`, `BATCH_IMAGE`/`SHAPE_IMAGE`,
`PIPELINE_IMAGE`, `fs_image`, GL `GL_RGBA8` uploads, and the backend-neutral
persistent texture cache with LRU eviction). Group-mode layers have a full
draw-list contract, a software oracle (`LAYER_MODE_GROUP`,
`zinui_sw::render_ex_layers`), GPU batch markers
(`BATCH_GROUP_BEGIN`/`BATCH_GROUP_END`), real Linux GL offscreen rendering and
bounded cached Metal offscreen targets, both with a four-level bound and
pixel-checked overlap/nested compositing. The headless core tree still only
emits `LAYER_MODE_ALPHA` for `FLAG_LAYER` nodes; group scenes are currently
built as explicit draw lists (tests and the GL/Metal validation) until a
node-level group flag lands. Backends reuse uploaded image textures
across frames; remaining gaps are texture atlasing, mipmaps and linear
filtering, and each source dimension is limited to 15 bits by the packed `dims`
word. Concrete next steps:

1. **Done in this cut:** the entire macOS AppKit/Metal host lives in pure
   Zincar (no C or Objective-C host source), with `c_fncast`, direct Objective-C
   IMPs, native `NSTextInputClient` composition and Mach-O GOT function-address
   support in the C ABI, MSL shaders, offscreen pixel assertions, synthetic
   NSEvent input/resize/close/minimize checks, coalesced live resize, debug F12
   FPS overlay, shared clipboard/history/IME/cursor integration and measured
   memory on macOS arm64. Next for macOS: native NSAccessibility bridge,
   persistent drawable damage, an offline metallib, and a real-hardware run of
   the group-layer self-test (the group path is compile-checked but has not
   executed on a Mac yet).
2. Run the Linux GL prototype and its `ZINUI_VALIDATE=1` checks on real
   hardware GPU drivers (not only Xvfb/Mesa llvmpipe) and record the
   driver/hardware max RSS alongside the explicit buffer accounting; keep
   `run_gl_linux.sh` optional/manual only (never required CI). Windows and the
   50 MB target remain open until measured on their native backends.
3. Keep the hosted C ABI and Linux GL shim minimal as remaining platform seams
   are ported.
4. Expand the widget subset with text measurement/dynamic atlas and texture
   atlasing, add a node-level group-layer flag so core trees can emit
   `LAYER_MODE_GROUP`, and add rounded clipping masks when needed.
5. Validate WebGPU/wasm once a wasm C ABI/host-import target is available,
   keeping `zinui_sw` as the pixel oracle and `tests/zinui_gpu.zcr` as the structural
   contract.
