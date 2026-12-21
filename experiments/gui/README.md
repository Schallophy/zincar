# Pure-Zincar GUI headless core (Phase 1)

Status: **experimental Phase 1 foundation**. This is a portable retained-UI
core and deterministic software renderer written entirely in checked-safe
Zincar. It makes no OS, window, GPU or allocator calls and has no platform
dependencies. A GPU backend, C ABI/FFI bridge, wasm target integration and the
50 MB GPU application budget are **not implemented here**; see
[Future GPU backend](#future-gpu-backend-not-implemented) for the planned
boundary and requirements.

The library modules contain **zero `unsafe` blocks**. All state lives in
caller-owned `[]i64` / `[]u8` storage, so the same code runs on every Zincar
target and in CI without a display.

## Files

| File | Role |
| --- | --- |
| `gui_draw.zcr` | Draw-list format constants, packed RGBA helpers and FNV-1a 64-bit hashing. |
| `gui_font.zcr` | Built-in 5x7 bitmap font for printable ASCII 32..126 (column-major, bit 0 = top row). |
| `gui_core.zcr` | Arena header, retained tree, flex layout, style, hit testing, focus, input queue, frame/damage state and draw-list emission. |
| `gui_sw.zcr` | Integer-only software rasterizer for `gui_draw` command lists into an RGBA8888 framebuffer. |
| `smoke.zcr` | Silent checked-safe smoke fixture (exit 42) used by native core acceptance. |
| `demo.zcr` | Runnable frame-stepping example with deterministic log, checksum and optional binary PPM output. |
| `tests/gui.zcr` | Suite registered in `tests/runner.zcr` as `gui`. |

All modules are local (`use gui_core` etc.) and must be listed explicitly when
building:

```sh
./bin/zincar build experiments/gui/demo.zcr --safe \
    --module-source experiments/gui/gui_draw.zcr \
    --module-source experiments/gui/gui_font.zcr \
    --module-source experiments/gui/gui_core.zcr \
    --module-source experiments/gui/gui_sw.zcr -o /tmp/gui-demo
/tmp/gui-demo                   # deterministic log + framebuffer checksum
/tmp/gui-demo /tmp/gui-demo.ppm # also write the final 160x80 RGBA->RGB PPM
```

The demo prints one line per frame, ends with
`render_status=0 commands=27 checksum=60327779171493597 sentinel=-555` and
returns 0; the checksum is FNV-1a over the final RGBA framebuffer.

Run the suite with `./bin/zincar test gui` (or `./bin/zincar test docs`, etc.
for other suites). The suite is compiled by the runner's raw `zincar1` for the
legacy `tests/lib/suite.zcr` reporter; `smoke.zcr` is built with `--safe` by
`tests/core_acceptance.py` and proves the checked-safe path.

## Memory model and arena layout

The core never allocates. The caller owns three buffers:

- `ui []mut i64` — one arena holding header, node table, draw list and event ring.
- `text []mut u8` — byte arena for node labels (fixed 64-byte slots).
- `framebuffer []mut u8` — RGBA8888 bytes, `width * height * 4` for the software renderer.

`gui_core::arena_words(nodes, cmds, events)` computes the required `i64` word
count. `gui_core::init(mem, text, width, height, nodes, cmds, events)` zeroes
exactly the used subrange and returns it as a `[]mut i64`; an undersized buffer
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
text capacity/used bytes, clear color, wheel snapshot and dropped-event count.

Error codes: `ERR_INVALID = -1` (bad handle), `ERR_FULL = -2` (capacity), and
`ERR_ARG = -3` (bad argument). Node-add and query functions that cannot return
a negative status return `-1` / zero `Rect` / an empty slice instead.

## Retained tree, layout and style

Node kinds: `KIND_BOX = 0` (leaf), `KIND_ROW = 1`, `KIND_COLUMN = 2`,
`KIND_LABEL = 3` (leaf). Only `ROW`/`COLUMN` nodes accept children; the root is
always a clipping `COLUMN` filling the viewport.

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

Layout runs inside `gui_core::frame`. `node_rect` / `node_content_rect` return
the last laid-out rectangles (zero before the first frame or for hidden nodes).

Style fields per node: background `bg`, foreground/text `fg`, border color,
`border_w`, corner `radius`, `pad`, `gap`, flags, `opacity` (0..255) and text
bytes. Colors are packed RGBA in the low 32 bits: `0xRRGGBBAA`, built with
`gui_draw::rgba(r, g, b, a)`. Flags: `FLAG_CLIP` (clip children to content
rect), `FLAG_INTERACTIVE` (pointer hit target and state overlays),
`FLAG_FOCUSABLE` (Tab order, focus ring), `FLAG_EDITABLE` (text input on the
focused node), `FLAG_HIDDEN`, `FLAG_LAYER` (wrap node and children in a layer
command with its bounds and opacity).

The framework draws default state feedback on interactive nodes: hover adds
`COLOR_HOVER` (`0xFFFFFF40`), active adds `COLOR_ACTIVE` (`0x00000040`), and
the focus node gets a 2 px `COLOR_FOCUS` (`0x4C8DFFFF`) ring. Applications can
query `hot`, `active`, `focus` and `clicked`.

## Input queue, focus and deterministic frames

Events are fixed 8-word records in a ring buffer inside the arena. Typed
helpers push them (`pointer_move`, `pointer_down`, `pointer_up`,
`pointer_wheel`, `key_event`, `text_event`, `resize_event`); `event_push` takes
raw fields. A full ring returns `ERR_FULL`, increments `dropped_events` and
leaves existing events intact. Pushing does not modify UI state; the next
`frame(ui, text)` drains the queue in FIFO order.

Event semantics (primary button is `BUTTON_LEFT = 0`):

- `pointer_move(x, y)`: hit test; update `hot`; damage old/new node rects if it changed.
- `pointer_down(x, y, button)`: hit test; left button sets `focus` to the hit
  focusable node (or clears it) and `active` to the hit interactive node (or
  clears it). Non-left buttons only update `hot`.
- `pointer_up(x, y, button)`: hit test; left button clicks if `active` equals
  the hit node, then clears `active`. Releasing elsewhere cancels the click.
- `pointer_wheel(x, y, dx, dy)`: records `wheel_target` (hit node or -1) and
  accumulates `wheel_dx`/`wheel_dy` for this frame. It does not dirty the frame;
  call `invalidate` if the application reacts visually. The snapshot resets at
  the start of each frame.
- `key_event(key, mods, down)`: on key down, `KEY_TAB` moves focus to the
  next focusable visible node in pre-order (wrapping; `MOD_SHIFT` moves
  backwards), `KEY_ESCAPE` clears focus, `KEY_BACKSPACE` deletes one UTF-8
  scalar from a focused editable node, and `KEY_ENTER`/`KEY_SPACE` activates
  the focused interactive non-editable node (sets `active` and `clicked`).
  Key up for Enter/Space clears `active`. Editable nodes ignore Space/Enter
  activation; text arrives through `text_event`.
- `text_event(codepoint)`: validates a Unicode scalar value (control codes,
  surrogates and values above `0x10FFFF` are ignored) and appends its UTF-8
  encoding to the focused editable node while its 64-byte slot has room.
- `resize_event(width, height)`: updates the viewport, relayouts and damages
  the full new viewport.

Hit testing walks the tree front-to-back (last child subtree first, then the
node itself), skips hidden subtrees, intersects clip rectangles against
ancestors with `FLAG_CLIP`, and returns the frontmost visible unclipped
interactive node containing the point. Non-interactive nodes do not block
children, siblings or earlier overflowing subtrees. Events queued before the
first frame are hit-tested after a fresh layout pass.

`frame(ui, text)` clears the per-frame `clicked` and wheel snapshot, drains
events, and returns:

- `1` when the draw list was rebuilt (dirty was set by init, input state,
  text, tree/style/layout changes, `invalidate` or resize);
- `0` when no redraw was needed (the draw list is reused unchanged);
- a negative error (`ERR_INVALID`, `ERR_ARG`, or `ERR_FULL` when the command
  capacity is exhausted; an overflow leaves the arena dirty and records
  `last_error`).

Damage tracking is conservative: pending damage is the union of clipped node
rects for changed state/text, or the full viewport for explicit invalidation,
tree/style/layout changes and resize. After the frame, `last_damage()` returns
that frame's rectangle. `frame_count()` advances on every call. Rendering with
no events and no dirty state never rebuilds and leaves pixels unchanged.

Text edits are bounded: `node_set_text` / `node_append_text` copy up to 64
bytes into a lazily allocated slot in the caller's text arena (one slot per
node, reused on replacement). `node_text` returns a read-only view into the
caller's `text` slice. Caller must pass a text arena at least as long as the
capacity measured by `init`.

## Draw-list format

`gui_draw::CMD_WORDS = 8`: word 0 is the opcode and words 1..7 are arguments.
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
| `OP_LAYER_PUSH` / `OP_LAYER_POP` | `layer_id, x, y, w, h, opacity` / `layer_id` |
| `OP_TEXT` | `x, y, color, text_offset, text_len, scale` |

`OP_TEXT` offsets index the caller's text arena; the 5x7 font supplies glyphs
for printable ASCII, with `?` for other bytes, a 6-pixel advance and scalable
pixel blocks. `draw_cmds(ui)` returns the current command words as a read-only
`[]i64`; `draw_count(ui)` is the command count. A container with `FLAG_CLIP`
wraps its children in `OP_CLIP_PUSH(content rect)`/`OP_CLIP_POP`. A node with
`FLAG_LAYER` wraps its own drawing and children in `OP_LAYER_PUSH`/`OP_LAYER_POP`;
the layer bounds clip enclosed draws and scale their alpha by `opacity / 255`.

## Software renderer (`gui_sw`)

`gui_sw::render(cmds, text, fb, width, height)` executes a complete command
list into a caller-owned RGBA8888 framebuffer (`width * height * 4` bytes).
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
- Stacks: 32 nested clip/offset scopes, 16 nested layers, text scale 1..16.
  Unknown opcodes, malformed stream lengths, stack underflow/unbalanced
  stacks and out-of-range text/opacity/scale values return a negative status
  (`ERR_INVALID = -1`, `ERR_RANGE = -2`, `ERR_DEPTH = -3`, `ERR_STACK = -4`)
  instead of corrupting state.

`gui_sw::pixel(fb, width, height, x, y)` returns the packed `0xRRGGBBAA` pixel
or 0 out of bounds. `gui_draw::fnv1a64(bytes)` provides a deterministic
64-bit checksum (verified against the standard FNV-1a vectors for empty, `"a"`
and `"foobar"`). The demo writes its final framebuffer as a binary P6 PPM when
given a path argument; PPM is only an optional convenience and is not part of
the core library.

## Tests

`tests/gui.zcr` runs headless with no arguments and reports through
`tests/lib/suite.zcr`:

1. arena sizing, handle validation, tree construction, fixed/percent/auto
   layout, remainder distribution, overflow, padding clamp and capacity errors;
2. exact draw-list command emission, relative offsets, clip/layer pairing,
   hover/active/focus overlays, invalidation, clear color and command overflow;
3. hit testing through clips, overflow, hidden subtrees and overlapping
   parents/children; Tab/Shift+Tab/Escape, pointer click/cancel, Enter/Space,
   wheel snapshot, resize, state clearing on hide and event ring capacity;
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
   and untouched arena sentinels constant.

`experiments/gui/smoke.zcr` is the checked-safe, silent native acceptance
fixture (exit status 42) wired into `tests/core_acceptance.py`.

## Memory budget and the 50 MB target

The headless core allocates nothing itself: every byte comes from caller
buffers. The demo uses a 1472-word arena (11,776 bytes), a 256-byte text arena
and a 160x80 RGBA framebuffer (51,200 bytes) — 63,232 bytes of explicit state
in total. On Linux x86-64 the `--safe --opt` demo measured **392 KB maximum
RSS** with `/usr/bin/time -v` (local observation, not a CI guarantee; most of
it is the process image and runtime stack).

The **50 MB RSS target is for a future native GPU application**, not this
headless core, and is not claimed as achieved here. The plan to stay inside it:

- Keep one caller-owned arena sized at startup for UI state, commands and
  events; never allocate in the frame/event/draw path. Use the dirty flag and
  damage rectangles to skip idle redraws and, once a GPU backend exists, to
  scissor or partially render only damaged regions.
- Bound text storage and the event ring; reuse glyph atlas textures and GPU
  buffers across frames; preallocate vertex/instance capacity and pipelines at
  startup.
- Avoid full-viewport offscreen layers by default; use layers only where
  opacity/grouping requires them, and release transient targets immediately.
- Account for the platform GPU/display driver baseline separately from the
  UI arena, text, framebuffer/swapchain and backend buffers. Measure peak RSS
  on a fixed scene + input script with `/usr/bin/time -v` on Linux,
  `/usr/bin/time -l` on macOS and Job Object/`GetProcessMemoryInfo`
  `PeakWorkingSetSize` on Windows, in both default and optimized builds, and
  publish per-subsystem buffer sizes alongside it.

## Future GPU backend (not implemented)

The draw list is the backend contract. A GPU backend should consume the same
fixed-stride `[]i64` commands plus the `[]u8` text arena without changing the
core:

- `CLEAR` → clear pass; `RECT`/`ROUNDED_RECT` → instanced quad batch
  (rounded shapes via a signed-distance shader); `BORDER` → inset/ring SDF
  batch; `TEXT` → glyph quads sampled from a 5x7 atlas built from
  `gui_font` (or a later dynamic atlas); `CLIP_PUSH/POP` → scissor stack;
  `OFFSET_PUSH/POP` → per-instance origin or a small transform uniform;
  `LAYER_PUSH/POP` → render pass/offscreen group with opacity uniform (bounds
  double as scissor); damage rectangles → partial viewport/scissor updates.
- A backend-neutral interface (implemented later per platform) needs:
  `create/destroy(width, height)`, `begin_frame`, `submit(cmds, text)`,
  `present`, `resize`, and error/status returns. Surface/window creation and
  event polling stay outside the core; the host feeds the existing event queue.

### Needs from the C ABI / FFI

Zincar's C ABI currently accepts scalar arguments and raw pointers, not record
values or slices. A future FFI module should therefore:

- expose flat pointer + length pairs (`cmds: *u8/i64`, `cmd_words: i64`,
  `text: *u8`, `text_len: i64`) and scalar handles (opaque context/surface
  ids as `i64`) rather than structs by value;
- define explicit status codes and ownership rules for context, surface,
  pipeline and buffer handles, including who frees them and what happens on
  device-lost/resize;
- keep callbacks minimal and allocation-free, or use a polled model
  (`begin_frame`/`submit`/`present`) matching the deterministic frame loop;
- place all `unsafe`/FFI declarations in one audited module so `gui_core`,
  `gui_draw`, `gui_font` and `gui_sw` remain checked-safe. The planned C ABI
  entry points are only the narrow submission surface; see
  [`spec/c-abi.md`](../../spec/c-abi.md) for the current ABI boundary.

### WebGPU / wasm path

The core and software renderer use only integers, slices and fixed arrays, so
they are suitable for a future wasm target. The same command stream maps
naturally onto WebGPU: render passes for layers, scissor rects for clips,
offsets folded into instance data or a viewport uniform, an atlas texture for
glyphs, and damage rects for partial passes. A wasm build will need a bounded
linear-memory arena (the existing `arena_words` accounting makes the budget
explicit), 32-bit pointer/`usize` awareness at the FFI boundary, and a thin
JS or WASI bridge for surface creation, input events and `requestAnimationFrame`
pacing. Because the command list is deterministic, the software renderer stays
the reference oracle for GPU golden tests on every target.

## Current scope limits and next steps

Phase 1 deliberately omits: GPU/FFI/wasm implementations, windowing and OS
input backends, the 50 MB GPU-app measurement, text shaping/wrapping/scroll
containers, cross-axis alignment/distribution, absolute positioning, rounded
clip masks (clips are rectangles), anti-aliasing, image/texture draw commands,
IME/multi-touch and accessibility. Next steps: (1) add the backend-neutral
interface and a C ABI/FFI module plus a WebGPU backend prototype; (2) expand
widgets with scroll offsets and rounded clipping; (3) add text measurement and
a reusable glyph atlas; (4) add a release RSS measurement harness that tracks
arena, text, framebuffer and backend memory against the 50 MB budget; (5)
validate the wasm/WebGPU path once a wasm code-generation target is available.
