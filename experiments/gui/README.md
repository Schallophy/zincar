# Pure-Zincar GUI (headless UI core + GPU instance encoder core)

Status: **experimental headless core and GPU encoder foundation with a
practical widget/interaction subset**. The headless core is a portable
retained-UI core and deterministic software renderer written entirely in
checked-safe Zincar with no OS, window, GPU or allocator calls. New widgets add
clipping scroll containers, a caret/selection-aware UTF-8 text input, and
button/toggle/slider controls while reusing the existing tree, event queue,
draw-list command set and software/GPU backends. The GPU encoder adds a
backend-neutral, checked-safe GPU instance encoder (`gui_gpu.zcr`, 48-byte
instances, scissor-aware batches, a 128x48 R8 glyph atlas and damage handling)
plus an **optional Linux GLFW + OpenGL 3.3 prototype** (`gui_gl_app.zcr` with a
small C shim). The Linux prototype is compile-tested with the native and LLVM
C ABI backends and executed against a deterministic host stub in CI. On Linux
with GLFW/OpenGL and a display (or `xvfb-run`), `run_gl_linux.sh` also runs a
real GLFW/OpenGL 3.3 rendered-output and interaction validation plus a bounded
3-frame present smoke; this optional local check has been verified under
Xvfb + Mesa llvmpipe (software rendering) and prints `SKIP` where the
libraries or display are unavailable, so it is never a CI requirement.
**macOS's final path is native Cocoa/AppKit + CAMetalLayer/Metal, not
GLFW/OpenGL**; that host boundary is documented below but is not implemented
or executed. Windows, WebGPU/wasm, hardware-GPU Linux RSS and the **50 MB GPU
RSS target remain unimplemented or unverified**; the software-Mesa/Xvfb RSS
baseline is recorded below and is not a GPU memory-budget claim.

## Files

| File | Role |
| --- | --- |
| `gui_draw.zcr` | Draw-list format constants, packed RGBA helpers and FNV-1a 64-bit hashing. |
| `gui_font.zcr` | Built-in 5x7 bitmap font for printable ASCII 32..126 (column-major, bit 0 = top row). |
| `gui_core.zcr` | Arena header, retained tree, flex layout, style, hit testing, focus, input queue, frame/damage state, scroll/input/control widgets and draw-list emission. |
| `gui_sw.zcr` | Integer-only software rasterizer for `gui_draw` command lists into an RGBA8888 framebuffer. |
| `gui_gpu.zcr` | Checked-safe backend-neutral GPU encoder: draw-list to batches/instances, clip/offset/layer scissor and alpha, glyph atlas, damage flags and bounded capacities. |
| `smoke.zcr` | Silent checked-safe smoke fixture (exit 42) used by native core acceptance; covers core, widgets, software renderer and GPU encoder. |
| `demo.zcr` | Runnable frame-stepping example with deterministic log, checksum and optional binary PPM output. |
| `gui_gl_app.zcr` | Optional Linux-only hosted GLFW + OpenGL 3.3 prototype: FFI declarations, callbacks, shaders, pipeline, uploads, draw loop, `glReadPixels` validation (with inline pixel/region checks and synthetic events) and `hosted_entry` in pure Zincar. |
| `gui_host_shim.c` | Minimal unavoidable C glue for the Linux GL prototype: three GL wrappers, a fixed input event queue and two integer validation push helpers; no UI or renderer logic. |
| `run_gl_linux.sh` | Optional gated Linux GL check: compiles, runs rendered-output/interaction validation and a bounded 3-frame smoke; prints `SKIP` when libraries or a display are missing. Never a CI dependency. |
| `tests/gui.zcr` | headless UI suite registered in `tests/runner.zcr` as `gui` (460 items). |
| `tests/gui_widgets.zcr` | widget/interaction companion suite registered as `gui_widgets` (195 items; separate so each compiled suite stays inside the runner capture budget). |
| `tests/gpu.zcr` | GPU encoder suite registered in `tests/runner.zcr` as `gpu` (110 structural/behavioral items, no golden files). |
| `../../tests/fixtures/c-abi/gui_gl_stub.c` | Test-only fake GLFW/OpenGL host used by `tests/c_abi_linux.py` to validate the emitted shaders, pipeline calls, uploads, draws and callback bridge without a GPU. |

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
`render_status=0 commands=30 checksum=1244657001703896849 sentinel=-555` and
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
text capacity/used bytes, clear color, wheel hit/delta/scroll snapshots and
dropped-event count. The last three node words (previously reserved) are shared
by disjoint widget roles: scroll offset (scroll containers), control value
(toggle/slider), slider maximum, text caret byte offset and selection anchor.
No new arenas, text slots or draw-list commands are required by the widget
subset.

Error codes: `ERR_INVALID = -1` (bad handle), `ERR_FULL = -2` (capacity), and
`ERR_ARG = -3` (bad argument). Node-add and query functions that cannot return
a negative status return `-1` / zero `Rect` / an empty slice instead.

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

Layout runs inside `gui_core::frame`. `node_rect` / `node_content_rect` return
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
`gui_draw::rgba(r, g, b, a)`. Flags: `FLAG_CLIP` (clip children to content
rect), `FLAG_INTERACTIVE` (pointer hit target and state overlays),
`FLAG_FOCUSABLE` (Tab order, focus ring), `FLAG_EDITABLE` (text input on the
focused node), `FLAG_HIDDEN`, `FLAG_LAYER` (wrap node and children in a layer
command with its bounds and opacity), `FLAG_SCROLL` (scroll container on a
ROW/COLUMN; implies content-rect clipping), `FLAG_TOGGLE` (0/1 toggle leaf) and
`FLAG_SLIDER` (integer slider leaf). Widget flags are mutually exclusive on one
node; helper constructors set the matching defaults.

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
  next focusable visible node in pre-order (wrapping; `MOD_SHIFT` moves
  backwards and scrolls the newly focused node into view), `KEY_ESCAPE`
  clears focus, and focused controls receive keys. Editable nodes: `BACKSPACE`
  and `DELETE` remove one UTF-8 scalar (or the selection), `LEFT`/`RIGHT` move
  by scalar, `HOME`/`END` jump to text edges, `MOD_SHIFT` extends a selection
  from the anchor, and `ENTER` commits (reports `clicked` for the frame and
  blurs). Sliders: `LEFT`/`DOWN` and `RIGHT`/`UP` nudge by 1 (10 with Shift),
  `HOME`/`END` jump to 0/max. Toggle and other interactive non-editable nodes
  activate on `ENTER`/`SPACE` (setting `active`/`clicked`; toggles also flip
  their value). Key up for Enter/Space clears `active`.
- `text_event(codepoint)`: validates a Unicode scalar value (control codes,
  surrogates and values above `0x10FFFF` are ignored) and inserts its UTF-8
  encoding at the focused editable node's caret, replacing any selection while
  the 64-byte slot has room. A full slot rejects the edit without dirtying.
- `resize_event(width, height)`: updates the viewport, relayouts, clamps scroll
  offsets and damages the full new viewport.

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
capacity measured by `init`. Programmatic text replacement via
`node_set_text`/`node_append_text` and inspection via `node_text` keep the
caret and selection anchor at the new byte length.

## Widgets and interaction subset

All widget logic is pure checked-safe Zincar in `gui_core`; widgets reuse
existing node kinds, fixed-size state words, the event queue and existing draw
commands. There are no per-frame allocations, timers or OS calls.

### Scrolling containers

- `scroll_add(ui, parent, vertical, w, h)` creates a fixed-size `COLUMN`
  (`vertical != 0`) or `ROW` scroll container with `FLAG_SCROLL | FLAG_CLIP`
  and a default border. Any `ROW`/`COLUMN` with `FLAG_SCROLL` gets the same
  behavior (clipping is implied even without `FLAG_CLIP`).
- APIs: `node_scroll(ui, id)`, `scroll_max(ui, id)`, `scroll_set(ui, id, off)`
  (clamps to `0..max`, no-op when unchanged), `scroll_by(ui, id, delta)`
  (saturating add then clamp), `scroll_ensure_visible(ui, id)` and
  `wheel_scroll_target(ui)`. Invalid/non-scroll nodes return `ERR_ARG` from
  mutators and 0 from inspection helpers.
- Wheel routing, clipped hit testing, clipped draw-list `OP_CLIP_PUSH`/`POP`,
  content layout offset, conservative scroll damage and Tab focus
  auto-scrolling are described in the layout/input sections above. Scroll
  arithmetic uses saturating add/sub/multiply helpers.
- Not implemented yet: scrollbar rendering/dragging, momentum/inertia,
  programmatic scroll before the first layout frame, scroll-to-node for pointer
  selection beyond focus traversal, and horizontal/vertical mixed-axis wheel
  translation.

### Editable text input

- `text_input_add(ui, parent, w, h)` creates a fixed-size interactive,
  focusable, editable leaf with four-sided padding and a default field style.
  Existing nodes can enable the same behavior with
  `FLAG_INTERACTIVE | FLAG_FOCUSABLE | FLAG_EDITABLE`.
- Storage is one caller-owned 64-byte UTF-8 byte slot in the text arena
  (bounded capacity; no heap). Editing is codepoint-aware: insert UTF-8 text
  events at the caret, replace the selection, Backspace/Delete remove one
  UTF-8 scalar or the selected byte range, and Left/Right/Home/End snap caret
  and selection endpoints to UTF-8 scalar boundaries. Shift+Left/Right/Home/
  End extend selection from the anchor. Clicking places the caret by nearest
  byte boundary and collapses selection; blur (Escape, focus change, Enter
  commit) collapses selection. Enter on an editable node sets `clicked` for
  that frame and blurs.
- Inspection/mutation APIs: `text_caret(ui, id)`,
  `text_selection_start(ui, id)`, `text_selection_end(ui, id)` (byte offsets;
  equal when there is no selection), `text_set_caret(ui, text, id, pos)`,
  `text_select(ui, text, id, anchor, caret)`, `text_measure(ui, id)` and
  `text_caret_x(ui, id)`. Measurement and caret x use the built-in 5x7 font's
  fixed 6-pixel byte advance, so non-ASCII bytes count once per byte and render
  with the existing fallback glyph.
- Draw-list behavior: editable nodes push a content clip, draw the selection
  highlight (`OP_RECT` with `COLOR_SELECTION`) before text, draw text with
  `OP_TEXT`, draw the 1-pixel focused caret (`OP_RECT` with `COLOR_CARET`) and
  pop the clip. No new opcodes are needed, so `gui_gpu` consumes widget draw
  lists unchanged.
- Not implemented yet: IME/composition, clipboard, undo/redo, horizontal
  scrolling inside long fields (content is clipped), multi-line editing,
  shaped glyphs/wrapping, rich text, and per-byte Unicode text measurement
  beyond the ASCII bitmap font.

### Button, toggle and slider controls

- `button_add(ui, parent, w, h)` creates an interactive, focusable `KIND_BOX`
  leaf with default control background/border/radius/padding. It uses the
  existing state machine: hover (`COLOR_HOVER`), pressed (`COLOR_ACTIVE`),
  focus ring (`COLOR_FOCUS`), pointer press/release-inside click, drag-out
  cancel and Enter/Space keyboard activation. Set a label with
  `node_set_text`; labels draw at the content origin (no centering yet).
- `toggle_add(ui, parent, w, h)` creates a 0/1 toggle (`FLAG_TOGGLE`). Click
  release inside, or Enter/Space while focused, flips the value; press-and-drag
  out cancels. Draw: default node background/border plus a 12-pixel indicator
  border at the content origin (clamped to content height) and a 6-pixel inset
  accent square when checked; optional text is shifted 16 pixels right.
- `slider_add(ui, parent, w, h, max_value)` creates an integer slider
  (`FLAG_SLIDER`) with `max_value` in `0..MAX_SLIDER` (`1,000,000`). Value is
  stored in 0..max and clamped by `node_set_value` / `node_value` /
  `slider_max`. Pointer press selects the proportional value; dragging while
  active updates it; release inside reports `clicked`. Keyboard Left/Down and
  Right/Up nudge by 1 (10 with Shift); Home/End jump to 0/max. Draw: default
  track background/border, accent fill proportional to value and a 4-pixel
  foreground thumb positioned at the value (with overflow-safe rounding).
- Not implemented yet: disabled states, checkbox checkmark glyph, centered
  button labels, slider labels/ticks, pointer-cancel revert for sliders, and
  hover-only vs pressed color theming beyond the existing overlays.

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
   and untouched arena sentinels constant;
7. a compact widget integration smoke covering a scroll container with wheel
   scrolling/damage/clipping, text field click/caret/insertion/selection
   highlight plus toggle/slider/button values, draw commands and rendered
   pixels.

`tests/gui_widgets.zcr` is the companion headless widget suite (kept separate
so each compiled suite remains within the runner's 2 MiB capture budget):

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

`experiments/gui/smoke.zcr` is the checked-safe, silent native acceptance
fixture (exit status 42) wired into `tests/core_acceptance.py`; it exercises
the original core/software/GPU scene plus the scroll/text-input/toggle/slider
widget slice, including GPU encoding of the widget draw list.

`tests/gpu.zcr` is the GPU encoder suite:

1. GPU arena/instance sizing, handle validation, viewport resize and error
   reset behavior;
2. deterministic atlas construction, zero padding and per-glyph bit checks
   against `gui_font` for sample characters;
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

Run the suites with:

```sh
./bin/zincar test gui --strict --trust          # 460 headless UI items
./bin/zincar test gui_widgets --strict --trust  # 195 widget/interaction items
./bin/zincar test gpu --strict --trust          # 110 GPU encoder items
python3 -I -B tests/c_abi_linux.py              # C ABI suite; also emits, links
                                                # and host-stub-executes the GL app
sh experiments/gui/run_gl_linux.sh              # optional real GL check under
                                                # display/xvfb-run; SKIP if unavailable
```

## Memory budget and the 50 MB target

The headless core and GPU encoder allocate nothing themselves: every byte
comes from caller buffers. The headless demo uses a 1472-word arena (11,776
bytes), a 256-byte text arena and a 160x80 RGBA framebuffer (51,200 bytes) —
63,232 bytes of explicit state in total. On Linux x86-64 the `--safe --opt`
demo measured **392 KB maximum RSS** with `/usr/bin/time -v` (local
observation, not a CI guarantee; most of it is the process image and runtime
stack).

The Linux GL prototype fixes all storage at startup in `hosted_entry`:

| Buffer | Size |
| --- | --- |
| UI arena (`[4096]i64`, 2880 used) | 32,768 bytes (23,040 used) |
| Text arena (`[512]u8`) | 512 bytes |
| GPU state (`[1024]i64`, 544 used) | 8,192 bytes (4,352 used) |
| Instance buffer (2048 × 48 B) | 98,304 bytes |
| Glyph atlas (128 × 48 R8) | 6,144 bytes |
| GL context words (`[32]i64`) | 256 bytes |
| GPU instance VBO capacity | 98,304 bytes |
| Glyph texture | 6,144 bytes |
| Validation readback strip (`[8 * 640 * 4]u8`, only with `ZC_GUI_VALIDATE=1`) | 20,480 bytes on stack |

That is about 146 KB of explicit CPU state plus ~104 KB of GPU resources before
the platform/GL/driver baseline; no hidden per-frame allocations occur. The
host-stub executable (pure-Zincar app + C shim + test stub, **not a GPU or
window system**) measured **2,076 KB maximum RSS** locally with
`/usr/bin/time -v`.

**Real Linux GL baseline (software Mesa llvmpipe under Xvfb, local
observation, not CI):** measured on Ubuntu 26.04.1 LTS, Linux
7.0.0-48-generic x86_64, Intel Xeon E5-2650L v4 (4 vCPU), Xvfb
2:21.1.22-1ubuntu1.3, Mesa 26.2.4-1ubuntu1~26.04.1 `llvmpipe` (LLVM 22.1.2,
256 bits; requested OpenGL 3.3 core, driver reports 4.6 core), GLFW 3.4-4,
with `/usr/bin/time -v` run inside `xvfb-run -a`:

| Binary (`--safe`, native x86-64) | Mode | Maximum RSS (`time -v`) |
| --- | --- | --- |
| default | `ZC_GUI_VALIDATE=1` | 108,028 KB (~105.5 MiB) |
| default | `ZC_GUI_SMOKE_FRAMES=3` | 107,656 KB (~105.1 MiB) |
| `--opt` | `ZC_GUI_VALIDATE=1` | 107,680 KB (~105.2 MiB) |
| `--opt` | `ZC_GUI_SMOKE_FRAMES=3` | 107,440 KB (~104.9 MiB) |

Example command (binaries built with the documented `emit-c-abi` + `cc`
recipe into a temp directory):

```sh
xvfb-run -a /usr/bin/time -v env ZC_GUI_VALIDATE=1 ./gui_gl_opt
xvfb-run -a /usr/bin/time -v env ZC_GUI_SMOKE_FRAMES=3 ./gui_gl_opt
```

The Xvfb server process is separate and is not included in these per-client
values; the ~105 MiB is dominated by the software Mesa/llvmpipe/GLX/GLFW stack
(shader JIT, driver allocations and shared libraries), not the ~146 KB of
explicit application buffers. The **50 MB RSS target for a real native GPU
application is not claimed as achieved** by this software-rendering baseline:
hardware-GPU Linux drivers, macOS Metal and Windows/WGPU remain unverified or
unimplemented. Only a measurement on the target native backend can close the
50 MB budget item.

The plan to stay inside the budget once real backends run:

- Keep one caller-owned UI arena, text arena, GPU state arena, instance buffer
  and glyph atlas sized at startup; reuse them across frames and never
  allocate in the frame/event/draw path. Use the dirty flag and damage rects
  to skip idle redraws and, where the backend can preserve buffers, to scissor
  partial updates.
- Use fixed instance capacity and a single reusable GPU buffer (or a small
  ring of 2–3 buffers) matching `gui_gpu::instance_bytes`; upload each batch
  with a buffer offset rather than growing storage.
- Keep the glyph atlas as a 128×48 R8 texture (6,144 bytes) and prefer no MSAA
  and no full-viewport offscreen layers. Layers currently match `gui_sw`
  semantics with per-instance alpha plus scissor; true group opacity would
  need a bounded offscreen target, enabled only when required.
- Limit platform resources explicitly: Linux GLFW/OpenGL context baseline;
  macOS `CAMetalLayer.maximumDrawableCount = 2`, shared `MTLBuffer`s, one
  pipeline pair, no per-frame Objective-C allocations beyond the frame encoder
  and drawable, and an `@autoreleasepool` per frame.
- Account for the GPU/display driver baseline separately from UI/GPU buffers.
  Measure peak RSS on a fixed scene and input script with `/usr/bin/time -v`
  on Linux, `/usr/bin/time -l` plus `task_vm_info.phys_footprint` on macOS and
  Job Object/`GetProcessMemoryInfo` `PeakWorkingSetSize` on Windows, in both
  default and optimized builds, and publish per-subsystem buffer sizes next to
  the measurement. Only a real backend run can close the 50 MB budget item.

## GPU encoder core (`gui_gpu`)

`gui_gpu` consumes the unchanged headless-core draw list (`[]i64`, 8-word commands)
and `[]u8` text arena and converts them into GPU-oriented batches and
fixed-stride instance bytes. It is checked-safe (no `unsafe`, no OS/GPU calls,
no allocator) and caller-owned:

```
gui_core draw list + text
        |
        v
gui_gpu::encode(state, inst, cmds, text, damage_x, damage_y, damage_w, damage_h)
        |
        +--> state header: clear color, viewport, damage rect/flags, counts, error
        +--> batch table: kind, scissor clip, layer id/depth, opacity, instance range
        +--> instance bytes: 48-byte records uploaded verbatim by a backend
```

Public API highlights: `arena_words(max_batches)`, `instance_bytes(n)`,
`init(mem, inst, width, height, max_batches)`, `resize(state, w, h)`,
`build_atlas(atlas)`, `encode(...)`, plus read-only accessors (`valid`,
`batch_count`, `instance_count`, `batch_word`, `instance_i32`, `damage`,
`damage_flags`, `has_clear`, `clear_color`, `last_error`, `viewport_w/h`).
Errors: `ERR_INVALID = -1`, `ERR_FULL = -2`, `ERR_RANGE = -3`,
`ERR_DEPTH = -4`, `ERR_STACK = -5`, `ERR_SEQUENCE = -6`.

### Instance layout (48 bytes, 12 little-endian i32 words)

| Word | Byte offset | Field |
| --- | --- | --- |
| 0 | 0 | `x` (absolute pixel, offset already folded in) |
| 1 | 4 | `y` |
| 2 | 8 | `w` |
| 3 | 12 | `h` |
| 4 | 16 | `radius` (clamped rounded radius, 0 for rect/glyph) |
| 5 | 20 | `thickness` (border thickness, 0 otherwise) |
| 6 | 24 | `color` packed `0xRRGGBBAA` |
| 7 | 28 | `opacity` (accumulated layer alpha 0..255) |
| 8 | 32 | `shape`: 0 rect, 1 rounded, 2 border, 3 glyph |
| 9 | 36 | `glyph` atlas cell 0..94 (shapes: 0) |
| 10 | 40 | `scale` 1..16 for glyphs (shapes: 0) |
| 11 | 44 | reserved 0 |

The data stays integral so the encoder never needs hosted float arithmetic:
backends convert coordinates/colors to floats in the vertex/fragment shader or
maps these exact i32 fields to Metal/Vulkan/D3D12/WebGPU integer attributes.

### Batch layout (16 i64 words)

| Word | Field |
| --- | --- |
| 0 | `kind`: 0 SDF (rect/rounded/border), 1 glyph |
| 1–4 | scissor clip `x0, y0, x1, y1` (half-open viewport pixels) |
| 5 | innermost layer id (`-1` outside layers) |
| 6 | layer depth |
| 7 | accumulated opacity 0..255 |
| 8 | first instance index |
| 9 | instance count |
| 10 | first draw-list command index that created an instance |
| 11–15 | reserved 0 |

A new batch starts when kind, clip, layer id, layer depth or opacity changes.
Stack pushes/pops that emit no visible instance never create empty batches.
`CLIP_PUSH`/`LAYER_PUSH` intersect the active clip; `OFFSET_PUSH` folds into
instance coordinates; layer opacity multiplies with truncating integer
division (`(alpha * opacity) / 255`) matching `gui_sw`; text uses the 5x7 font,
maps non-printable bytes to `?`, advances `6 * scale` per byte and skips fully
clipped glyphs without skipping the pen advance. Degenerate/transparent/fully
clipped shapes are culled. Encoding is bounded by caller batch/instance
capacities (`ERR_FULL` leaves the completed prefix and records the error), and
coordinates outside i32 return `ERR_RANGE`. `CLEAR` is recorded in the header
and must precede geometry (`ERR_SEQUENCE` otherwise), which matches the core's
draw-list contract. Damage rectangles are clamped to the viewport and
classified as `DAMAGE_NONE`, `DAMAGE_PARTIAL` or `DAMAGE_FULL`; they do not
alter batching.

### Glyph atlas

`gui_gpu::build_atlas(out)` fills a deterministic `128x48` single-channel
image: 16 columns × 6 rows of 8×8 cells, each holding one 5×7 `gui_font` glyph
in its top-left corner (non-printable bytes map to the `?` cell index 31).
Padding bytes are zero; the caller uploads the 6,144-byte buffer as an R8
texture and samples it with `texelFetch`.

## Optional Linux GLFW + OpenGL 3.3 prototype

`gui_gl_app.zcr` is a hosted pure-Zincar translation unit (entry file, so C
import names stay exact; see the module-mangling FFI gap below). It declares
GLFW and OpenGL 3.3 core functions through the current C ABI and owns all
window setup, scene construction, shader sources, pipeline compilation/linking
logic, texture/VBO setup, event translation, batch decoding, scissor math,
draw calls and `hosted_entry`. `gui_host_shim.c` is a tiny, header-free C
boundary (see below) with no UI or renderer logic.

Shaders are compiled from pure-Zincar `str` sources in `gui_gl_app.zcr`:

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

The loop polls GLFW, drains the callback event ring, maps keys/pointer/wheel/
char/resize/close events into `gui_core` input events, calls
`gui_core::frame`, and when dirty calls `gui_gpu::encode` followed by GL
viewport/scissor/clear/pipeline/uniform/buffer/draw calls and `glfwSwapBuffers`.
Idle frames block in `glfwWaitEvents`. Clear color conversion is done in the
shim from packed RGBA8; clipping, offset and layer opacity are resolved by
`gui_gpu` and encoded in scissor/opacity values. The app currently requests
full redraws (`partial = 0`) for swapchain correctness; `gl_render` also
supports partial-damage scissoring when the caller guarantees the drawable is
preserved.

Build and run on Linux x86-64 (requires GLFW/OpenGL development libraries and
a display; not a CI requirement):

```sh
./bin/zincar emit-c-abi --c-entry --safe --opt experiments/gui/gui_gl_app.zcr \
    --module-source experiments/gui/gui_draw.zcr \
    --module-source experiments/gui/gui_font.zcr \
    --module-source experiments/gui/gui_core.zcr \
    --module-source experiments/gui/gui_gpu.zcr > /tmp/gui_gl.s
cc -std=c11 -c experiments/gui/gui_host_shim.c -o /tmp/gui_shim.o
cc -std=c11 -no-pie /tmp/gui_gl.s /tmp/gui_shim.o \
    -lglfw -lGL -lpthread -ldl -lm -o /tmp/gui_gl
/tmp/gui_gl                              # interactive: close the window
ZC_GUI_VALIDATE=1 timeout 20 /tmp/gui_gl # rendered-output + interaction checks
ZC_GUI_SMOKE_FRAMES=3 /tmp/gui_gl        # bounded startup/present smoke
sh experiments/gui/run_gl_linux.sh       # optional gated check; SKIP if no deps/display
```

Without a display but with `xvfb-run`, wrap the two checks as
`xvfb-run -a timeout 20 env ZC_GUI_VALIDATE=1 /tmp/gui_gl` and
`xvfb-run -a timeout 20 env ZC_GUI_SMOKE_FRAMES=3 /tmp/gui_gl`.
`run_gl_linux.sh` does exactly this gating and runs both checks.

For the LLVM backend, emit a library translation unit (no `--c-entry`), compile
with `clang -O2 -c`, and link it with a tiny C host that forwards `main` to
`int32_t hosted_entry(void)` plus the shim and GL libraries.

**What is actually executed:** `tests/c_abi_linux.py` emits the app for native
(`--c-entry`) and LLVM, checks required symbols and absence of direct
`glShaderSource` in Zincar, assembles/compiles objects, and links/runs both
against `tests/fixtures/c-abi/gui_gl_stub.c`. The stub records shader sources,
program links, `glVertexAttribDivisor` instancing setup, atlas upload, VBO
allocation/instance uploads, scissor and draw calls and injects
cursor/button/key/char/scroll/resize/close callback events. This fake-host
path needs no GLFW/OpenGL development packages and stays in CI.

`sh experiments/gui/run_gl_linux.sh` is the optional real Linux path. It builds
with `--safe --opt`, runs `ZC_GUI_VALIDATE=1` and then the bounded 3-frame
smoke against real GLFW + OpenGL 3.3 core, under `xvfb-run -a` when no display
is set, with a 20-second timeout per check. On the environment listed in the
RSS baseline above both checks pass locally; when the compiler, link libraries
or display are absent it prints `SKIP` and exits 0. Wired-in validation
(`ZC_GUI_VALIDATE=1`) covers:

1. A deterministic 640x360 `gui_core` scene with clear color, opaque rect,
   rounded rect, border rect, 128/255 layer opacity, a clipped overflowing
   child and bitmap text (`Hi`, `Aa`, `Go`). Layout rectangles are asserted
   before pixel checks.
2. Inline `glReadPixels` checks (declared directly in Zincar with a `*u8`
   pointer to a fixed array; no shim readback helper) for exact clear/fill/
   glyph colors, all four rounded corners staying clear, border ring vs inner
   fill vs outer corner, layer alpha blended over clear, scissor/clip edges,
   and per-pixel comparison of `H`, `i`, `A`/`B` glyph cells against
   `gui_font` bitmaps. No golden or whole-frame snapshot files are stored.
3. A repeated full-frame render after `gui_core::invalidate` compared by
   FNV-1a hash read back in bounded strips (self-consistency, not a committed
   hash), plus a clean-frame check that no redraw/encode/draw occurs.
4. Synthetic interaction through the real callback bridge/shim event ring:
   pointer move hover-over-button pixel blend, button press/release focus and
   click, TAB focus transfer, character callback appending `B` to the editable
   field with rendered `B` pixels checked, wheel event target/delta, and hover
   clearing on move-away.
5. Real `glfwSetWindowSize` 640x360 -> 400x240: framebuffer-size callback
   through the shim ring updates `gui_core`/`gui_gpu` viewports, redraws at the
   new size and re-checks clear, rect, rounded corner, border fill, clip,
   layer and field glyph pixels.
6. Synthetic close callback consumed from the ring, close flag set, no
   redraw, then normal GL/window teardown.

Real readback caught one pipeline bug the fake GL stub could not see: the
instanced attributes were never given `glVertexAttribDivisor(..., 1)`, so the
quad geometry was scrambled; the Shader/GL setup now sets divisor 1 for all
three instance attributes and the host stub checks for it. `gui_host_shim.c`
also gained two validation-only integer push helpers (`zc_host_push_move_px`,
`zc_host_push_scroll_px`) because hosted Zincar has no f64 literals/locals and
therefore cannot synthesize the f64 cursor/scroll callback arguments; see the
shim boundary below. **The validation still does not prove hardware-GPU
behavior, macOS/Metal, Windows or the 50 MB target**; see the memory baseline
caveats above.

### Linux host/FFI shim boundary (`gui_host_shim.c`)

Everything except these narrow gaps is pure Zincar:

1. `zc_gl_shader_source(shader, src)` — GLSL source parameters are
   `const GLchar *const *`, a pointer-to-pointer; the current C ABI cannot take
   the address of a local string pointer or form pointer arrays.
2. `zc_gl_clear_color_rgba(rgba)` — `glClearColor` takes floats; hosted Zincar
   has f32/f64 transport only (no literals/arithmetic/conversions). The shim
   turns the packed RGBA8 integer into four floats.
3. `zc_gl_vertex_attrib_ip_offset(index, size, type, stride, offset)` —
   `glVertexAttribIPointer` takes an integer byte offset as `const void *`;
   the ABI cannot cast an integer offset to a pointer.
4. `zc_host_push_*` / `zc_host_next_event` — a 128-entry integer event ring.
   GLFW callbacks need shared callback state, but hosted Zincar callbacks have
   no closures, module globals are scalar-only, and opaque handles cannot be
   created from pointers to caller storage. Pure-Zincar `export "C"` callbacks
   forward primitive events (the cursor/scroll f64 arguments are passed
   unchanged to the shim, which rounds cursor coordinates to pixels and
   remembers the last cursor for button events). Event-to-`gui_core`
   translation remains in Zincar.
5. `zc_host_push_move_px(x, y)` / `zc_host_push_scroll_px(x, y)` —
   validation-only integer ring pushes for synthetic pointer/wheel checks.
   Hosted Zincar has no f64 literals/locals, so it cannot call the f64
   cursor/scroll callbacks or push f64 values itself; these helpers inject the
   same MOVE/SCROLL entries that the real callbacks would produce. Other input
   callbacks (`key`, `char`, `mouse_button`, `framebuffer_size`, `close`) are
   invoked directly as exported Zincar functions in validation mode.

`glReadPixels` itself is declared directly in `gui_gl_app.zcr` and called with
`ptr()` of a fixed `[N]u8` array; no shim readback wrapper was needed. The
remaining FFI friction observed for readback is the lack of a general mutable
byte-buffer borrow (`cbytes` is read-only and `*u8` borrows a fixed array with
no explicit length), so validation reads in a bounded fixed-size strip.

The shim declares only the three GL prototypes it needs and has no GLFW/OpenGL
headers, so it compiles on systems without development headers; linking still
requires the GL library (`-lGL`).

## macOS plan: native AppKit + CAMetalLayer + Metal host boundary

macOS is **not** built on GLFW + OpenGL in this design: earlier experiments
measured high memory with that stack. The final macOS backend targets native
Cocoa/AppKit views and `CAMetalLayer`/Metal through a deliberately minimal
Objective-C/C host shim (planned file `gui_metal_host.m`, not implemented or
executed here). `gui_core`, `gui_gpu`, the 48-byte instance stream, batch
table, atlas and shader/batch/scissor logic remain pure Zincar and portable.
No macOS GLFW support or macOS GPU RSS is claimed.

### Responsibility split

**Pure Zincar (reused/extended for macOS):**

- `gui_core` tree/layout/input/damage and `gui_gpu` batching, transforms,
  scissor stack, layer alpha, culling, damage and capacity bounds.
- The app loop (`hosted_entry` with `--c-entry` is already supported on macOS
  arm64), event mapping into `gui_core`, idle redraw decisions and buffer
  reuse policy.
- Metal Shading Language source strings and pipeline configuration parameters
  (vertex/fragment function names, blend flag, atlas/texture format constants,
  instance layout constants). The MSL shaders mirror the GLSL pipeline:
  `[[vertex_id]]` generates the six-vertex quad, `[[instance_id]]` selects one
  48-byte instance record, colors/coords are converted in-shader, two fragment
  functions implement SDF shapes and R8 atlas glyph coverage with
  `texelFetch`-style vs `texture2d::read`, and standard source-alpha blending.
- All batch iteration, scissor intersection, viewport/damage decisions,
  pipeline selection and `draw_instances` calls.

**Minimal Objective-C/C host shim (`gui_metal_host.m`):**

- AppKit startup and window lifecycle: `NSApplication` activation policy,
  `NSWindow` + layer-backed content view, `CAMetalLayer` configuration
  (`BGRA8Unorm`, `maximumDrawableCount = 2`, drawable size), resize and close.
- Event pump: `NSEvent` queue polling/blocking converted into the same integer
  event ring shape used on Linux (cursor `double` rounded to pixels inside the
  shim, key/char/button/scroll/resize/close as integers). No Objective-C event
  objects cross the FFI boundary. Where callback delivery fits better (for
  example close/resize/frame notifications), pure-Zincar `export "C"`
  callbacks receive only the opaque window handle and scalar parameters and
  forward them into that bounded ring; callbacks cannot capture Zincar state
  or take Objective-C objects/records, so the shim stays the single owner of
  callback registration and de-duplication.
- Metal object creation from scalar/handle/string arguments supplied by
  Zincar: `MTLCreateSystemDefaultDevice`, command queue, Metal library compiled
  from MSL source passed as a `str` (the `NSError **` is a local variable in
  the shim and is never exposed), `MTLRenderPipelineState` from scalar
  pipeline options, R8 atlas texture upload from `cbytes`, shared `MTLBuffer`
  allocation/write from `cbytes`.
- Per-frame Metal plumbing inside an `@autoreleasepool`: acquire
  `CAMetalLayer` drawable, create command buffer/render pass descriptor
  (`MTLClearColor` constructed from packed RGBA8; `MTLScissorRect` and
  `MTLViewport` constructed from integers), set pipeline/texture/buffer,
  `drawPrimitives:vertexStart:vertexCount:instanceCount:`, present/commit, and
  release temporary objects. No UI state, batching, shader parameters, text
  layout or event translation live here.

### Proposed FFI boundary (scalars, opaque handles and borrows only)

Opaque types: `MApp`, `MWindow`, `MDevice`, `MQueue`, `MLibrary`, `MPipeline`,
`MTexture`, `MBuffer`, `MFrame`. Functions take only opaque handles, fixed
integers, `str`/`cbytes` borrowed buffers and call-scoped single-element
integer out pointers, matching the current C ABI:

| Area | Representative shim entry points |
| --- | --- |
| App/window | `zc_metal_app_create() MApp`, `zc_metal_window_create(app, w:i32, h:i32, title:str) MWindow`, `zc_metal_window_width/height(window) i32`, `zc_metal_window_should_close`, `zc_metal_window_destroy`, `zc_metal_app_destroy` |
| Events | `zc_metal_pump_events(app)`, `zc_metal_wait_events(app)`, `zc_metal_next_event(kind:*i32, a:*i32, b:*i32, c:*i32, d:*i32) i32` |
| Metal setup | `zc_metal_device_create() MDevice`, `zc_metal_queue_create(device) MQueue`, `zc_metal_library_create(device, msl:str) MLibrary`, `zc_metal_pipeline_create(device, library, vs:str, fs:str, blend:i32) MPipeline`, `zc_metal_last_status() i64` |
| Resources | `zc_metal_texture_create_r8(device, w:i32, h:i32, pixels:cbytes) MTexture`, `zc_metal_buffer_create(device, capacity:i64) MBuffer`, `zc_metal_buffer_write(buffer, offset:i64, data:cbytes, length:i64) i32` |
| Frame | `zc_metal_frame_begin(device, queue, window, clear_rgba:u32, has_clear:i32) MFrame`, `zc_metal_frame_set_scissor(frame, x:i32, y:i32, w:i32, h:i32)`, `zc_metal_frame_bind_pipeline(frame, pipeline)`, `zc_metal_frame_bind_atlas(frame, texture)`, `zc_metal_frame_draw_instances(frame, buffer, offset:i64, instance_count:i32)`, `zc_metal_frame_present(frame) i32` |

All shim calls are synchronous scalar/handle operations; `cbytes`/`str` are
copied into Metal/AppKit storage before return, never retained. Opaque handles
are created and owned by the shim; status codes are explicit integers and nil
drawables return a scalar failure so Zincar can skip the frame. Pipeline and
resource creation happen once at startup; per-frame calls are limited to
encoder operations and one buffer write.

To minimize the host: use a plain `NSWindow` with a layer-backed root view and
`+layerClass = CAMetalLayer` (no xib/storyboard, no custom widget hierarchy, no
GLFW/OpenGL), keep every API one-to-one with a Metal/AppKit scalar operation,
compile MSL from Zincar-provided strings once, store descriptors/errors in
stack locals, reuse pipeline/texture/buffer handles, and keep the loop,
scene, event translation, batching, scissor/opacity/damage logic, shader
sources and parameters in Zincar.

### Memory-conscious Metal choices

- Preallocate one/two shared `MTLBuffer`s sized from
  `gui_gpu::instance_bytes(max_instances)` (e.g. 98,304 bytes for 2048
  instances) and update them in place; draw each batch with a buffer offset
  (`first_instance * 48`), so Metal's `[[instance_id]]` needs no base-instance
  emulation and no per-batch copies are required.
- One 128×48 `R8Unorm` atlas texture (6,144 bytes), two render pipelines (SDF
  and glyph) created once, `BGRA8Unorm` drawable, no MSAA, `maximumDrawableCount
  = 2`, no offscreen layer targets by default (layers remain scissor +
  per-instance alpha until a bounded offscreen path is justified).
- Reuse command/encoder objects per frame only inside the necessary
  `@autoreleasepool`; avoid ObjC autoreleased temporaries in per-batch loops by
  batching scalar calls. Prefer on-demand rendering (wait for events when
  clean) over a continuous 60 Hz loop.
- Measure real peak RSS with `/usr/bin/time -l` and
  `task_vm_info.phys_footprint` on a fixed scene/input script, publishing
  driver/window-server baseline separately. Until that measurement exists the
  50 MB target stays open.

### FFI and language gaps exposed by Metal/AppKit

The current hosted C ABI intentionally exposes C scalars, opaque handles,
borrowed const strings/buffers, single-element integer pointer borrows,
callbacks and `--c-entry` (Linux/macOS native). The following gaps keep the
Objective-C/Metal boundary in a shim:

1. **No Objective-C runtime/message dispatch**: `objc_msgSend` is variadic,
   requires typed casts and often ABI-dependent struct returns; there is no
   class/selector/IMP or block syntax. Objective-C objects must stay behind
   opaque handles in the shim.
2. **No C structs/unions/enums/arrays, `sizeof`, `_Alignof` or `offsetof`**:
   AppKit/Metal APIs take structs by value or pointer (`NSRect`, `NSPoint`,
   `NSRange`, `MTLClearColor`, `MTLScissorRect`, `MTLViewport`, `NSError **`),
   and Metal/WebGPU descriptor APIs are struct-heavy. The shim converts
   integers/scalars to these structs.
3. **Out parameters are limited to single, synchronous borrowed `*iN`**:
   no `NSError **` (pointer-to-pointer), no `double *`/float pointers, no
   general mutable buffers or multi-element arrays; `cbytes` is const. The
   shim owns `NSError *` locals and copies results into scalars.
4. **No pointer-to-pointer or address-of local pointer**: blocks
   `glShaderSource`-style `const char *const *`, arrays of pointers and
   `NSError **`; `dlsym`/`GetProcAddress` results also lack a typed
   function-pointer cast for dynamic loaders (relevant to Windows WGL/GLAD).
5. **Hosted floats are transport-only**: no literals, locals, arithmetic,
   comparisons, casts or float pointers; the shim converts RGBA8 clear colors
   and cursor/scroll `double`s, while vertex/color math runs in shaders.
6. **No variadic C declarations/calls**: prevents `objc_msgSend`, `printf`
   style helpers and variadic descriptor APIs from being expressed directly.
7. **Callbacks have no closures/capture and module globals are scalar-only**;
   opaque userdata cannot be constructed from a pointer to caller-owned state.
   Callbacks take no pointer/record/array parameters. The fixed integer event
   ring remains the practical bridge until a typed context pointer/userdata
   contract exists.
8. **No aggregate globals or heap/local escape across hosted calls**:
   `alloc` is function-frame scoped; caller state stays in the entry frame or
   is owned by the shim.
9. **C ABI declarations inside named modules are renamed**:
   `extern "C"` imports in a module are lowered to `mod.<module>.<name>`
   symbols, so the linker cannot resolve the exact C symbol (we observed
   `.extern mod.glmod4.c_push`). Keep hosted FFI declarations in the entry
   translation unit for now, or fix module lowering to preserve exact C names.
10. **`--c-entry` is native Linux x86-64/macOS arm64 only**: LLVM and Windows
    need a tiny C host forwarding to `hosted_entry`; Windows also needs a
    dynamic loader or host shim for OpenGL beyond 1.1.
11. **No wasm/WebGPU host imports or linear-memory bindings**: a WebGPU path
    still needs wasm-target ABI work and a thin JS/WASI surface/input bridge.
12. **No allocator/threading/ownership protocol**: the shim must copy borrowed
    buffers synchronously and document which handles own GPU objects.

## Portable shader/batch mapping across backends

The GPU contract is the batch table + 48-byte instance stream + R8 atlas, not
GLFW/GL specifically:

| Concept | OpenGL 3.3 (Linux prototype) | Metal (macOS plan) | Vulkan / D3D12 / WebGPU |
| --- | --- | --- | --- |
| Instance stream | 3 `ivec4` attributes, stride 48 | `device const int32_t*` indexed by `[[instance_id]]`, buffer offset per batch | storage/vertex buffer with `int4` loads, `instance_index`, or wasm linear-memory slice |
| Quad | `gl_VertexID` 6 vertices, `glDrawArraysInstanced` | `[[vertex_id]]` 6 vertices, instanced draw | `vertex_index` 6 vertices, instanced draw |
| Viewport | `ivec2` uniform | `constant int2` buffer/argument | uniform/storage buffer integer viewport |
| SDF shapes | rounded-box SDF smoothstep coverage; border inset | same algorithm in MSL fragment function | same shader math in SPIR-V/HLSL/WGSL |
| Glyphs | R8 atlas + `texelFetch` | R8Unorm texture + `read`/nearest sample | R8 texture + integer texel fetch/nearest sample |
| Clip/layer | per-batch scissor + opacity in instance | `setScissorRect` + opacity in instance | scissor rect per batch, opacity attribute |
| Clear/damage | clear color + optional scissor | clear color from RGBA8 + optional damage rect | clear value + scissor/partial pass |
| Layer opacity | per-instance alpha (matches `gui_sw`) | per-instance alpha; optional bounded offscreen later | same |

The software renderer remains the deterministic reference oracle; GPU
rendering intentionally differs by anti-aliased coverage and normalized
blending.

## WebGPU / wasm path (planned)

`gui_core`, `gui_sw` and `gui_gpu` use only integers, slices and fixed arrays,
so they remain suitable for a wasm target. WebGPU maps the same stream to
render passes/pipelines, scissor rects, instance data with integer attributes,
an R8 atlas texture and damage rects; wasm needs bounded linear-memory arenas
(`arena_words` already makes sizing explicit), 32-bit pointer/usize awareness
at the FFI boundary, host imports for surface/device/queue/pipeline creation,
and a thin JS/WASI bridge for input events and `requestAnimationFrame` pacing.
No wasm/WebGPU code is implemented or tested here.

## Current scope limits and next steps

These foundations deliberately still omit: real macOS Metal implementation, Windows
backend, WebGPU/wasm backend, hardware-GPU RSS measurement, true offscreen group
layers, text shaping/wrapping, cross-axis alignment, absolute positioning,
rounded clip masks, scrollbars/momentum scrolling, IME/clipboard/undo/rich
text, disabled widget states, multi-touch, image/texture draw commands and
accessibility. Concrete next steps:

1. Implement `gui_metal_host.m` + pure-Zincar macOS entry against the boundary
   above, port the two shaders to MSL, and run it on macOS arm64 with a fixed
   scene/input script and RSS measurement.
2. Run the Linux GL prototype and its `ZC_GUI_VALIDATE=1` checks on real
   hardware GPU drivers (not only Xvfb/Mesa llvmpipe) and record the
   driver/hardware max RSS alongside the explicit buffer accounting; keep
   `run_gl_linux.sh` optional/manual only (never required CI). macOS Metal,
   Windows and the 50 MB target remain open until measured on their native
   backends.
3. Extend FFI for structs/out parameters/pointer-to-pointer, typed function
   pointer casts/dynamic loaders, callback userdata/state, hosted floats and
   fix named-module C symbol mangling; then shrink shims and enable Windows.
4. Expand the widget subset with IME/clipboard/undo, scrollbars, disabled
   states, text measurement/dynamic atlas, images/textures, rounded clipping
   masks and true offscreen layers when needed.
5. Validate WebGPU/wasm once a wasm C ABI/host-import target is available,
   keeping `gui_sw` as the pixel oracle and `tests/gpu.zcr` as the structural
   contract.
