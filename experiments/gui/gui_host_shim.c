/* gui_host_shim.c — minimal unavoidable C glue for the pure-Zincar
 * GLFW + OpenGL 3.3 backend (experiments/gui/gui_gl_app.zcr).
 *
 * Everything in this file exists because the current hosted C ABI cannot
 * express the operation directly:
 *
 *   1. glShaderSource takes `const GLchar *const *` (pointer to pointer to
 *      string); the ABI has no pointer-to-pointer or address-of local pointer.
 *   2. glClearColor takes float values; hosted Zincar has f32/f64 transport
 *      only (no float literals or arithmetic).
 *   3. glVertexAttribIPointer takes an integer byte offset as `const void *`;
 *      the ABI cannot turn an integer offset into a pointer.
 *   4. GLFW input callbacks need a destination shared with the main loop.
 *      Hosted Zincar callbacks have no closures, module globals are scalar
 *      only, and opaque handles cannot be created from pointers to caller
 *      storage, so callbacks forward primitive events into this fixed ring.
 *      Cursor/scroll callbacks deliver f64 values; this file rounds the cursor
 *      to integer pixels and remembers the last cursor for button events.
 *   5. Hosted Zincar has f64 transport only (no float literals or locals), so
 *      the validation path cannot pass synthetic f64 coordinates to the
 *      cursor/scroll callbacks. Two tiny integer push helpers inject the same
 *      MOVE/SCROLL ring entries for synthetic pointer checks.
 *
 * All UI state, batching, shader sources, pipeline setup, GPU upload, draw
 * calls, scissor math and event-to-gui_core translation stay in Zincar.
 * This file has no GLFW or OpenGL headers so it compiles even where the
 * development packages are absent; the three GL entry points are declared
 * with their stable C prototypes and linked from libGL (or OpenGL.framework).
 */
#include <stddef.h>
#include <stdint.h>
#include <string.h>

/* ---- OpenGL wrapper boundaries ---------------------------------------- */

extern void glShaderSource(uint32_t shader, int32_t count,
                           const char *const *string, const int32_t *length);
extern void glClearColor(float r, float g, float b, float a);
extern void glVertexAttribIPointer(uint32_t index, int32_t size, uint32_t type,
                                   int32_t stride, const void *pointer);

void zc_gl_shader_source(uint32_t shader, const char *src) {
    const char *one = src;
    glShaderSource(shader, 1, &one, NULL);
}

void zc_gl_clear_color_rgba(uint32_t c) {
    float r = (float)((c >> 24) & 255u) / 255.0f;
    float g = (float)((c >> 16) & 255u) / 255.0f;
    float b = (float)((c >> 8) & 255u) / 255.0f;
    float a = (float)(c & 255u) / 255.0f;
    glClearColor(r, g, b, a);
}

void zc_gl_vertex_attrib_ip_offset(uint32_t index, int32_t size, uint32_t type,
                                   int32_t stride, int64_t offset) {
    glVertexAttribIPointer(index, size, type, stride,
                           (const void *)(uintptr_t)offset);
}

/* ---- Input callback bridge -------------------------------------------- */

/* Event kinds shared with gui_gl_app.zcr. */
enum {
    ZC_EV_MOVE = 1,
    ZC_EV_BUTTON = 2,
    ZC_EV_KEY = 3,
    ZC_EV_CHAR = 4,
    ZC_EV_SCROLL = 5,
    ZC_EV_RESIZE = 6,
    ZC_EV_CLOSE = 7,
    ZC_EV_PREEDIT = 8,
    ZC_EV_COMMIT = 9
};

static uint8_t zc_ime_preedit[64];
static int32_t zc_ime_preedit_len;
static int32_t zc_ime_preedit_caret;
static uint8_t zc_ime_commit[64];
static int32_t zc_ime_commit_len;

typedef struct {
    int32_t kind;
    int32_t a;
    int32_t b;
    int32_t c;
    int32_t d;
} ZcHostEvent;

#define ZC_HOST_EVENT_CAP 128
static ZcHostEvent zc_events[ZC_HOST_EVENT_CAP];
static int32_t zc_head;
static int32_t zc_tail;
static int32_t zc_count;
static int32_t zc_cursor_x;
static int32_t zc_cursor_y;

static int32_t zc_round_coord(double v) {
    return (int32_t)(v >= 0.0 ? v + 0.5 : v - 0.5);
}

static void zc_push(int32_t kind, int32_t a, int32_t b, int32_t c, int32_t d) {
    if (zc_count >= ZC_HOST_EVENT_CAP) { return; }
    zc_events[zc_tail].kind = kind;
    zc_events[zc_tail].a = a;
    zc_events[zc_tail].b = b;
    zc_events[zc_tail].c = c;
    zc_events[zc_tail].d = d;
    zc_tail = (zc_tail + 1) % ZC_HOST_EVENT_CAP;
    zc_count++;
}

void zc_host_push_cursor(double x, double y) {
    zc_cursor_x = zc_round_coord(x);
    zc_cursor_y = zc_round_coord(y);
    zc_push(ZC_EV_MOVE, zc_cursor_x, zc_cursor_y, 0, 0);
}

/* Validation-only integer equivalents of the f64 cursor/scroll callbacks. */
void zc_host_push_move_px(int32_t x, int32_t y) {
    zc_cursor_x = x;
    zc_cursor_y = y;
    zc_push(ZC_EV_MOVE, x, y, 0, 0);
}

void zc_host_push_scroll_px(int32_t x, int32_t y) {
    zc_push(ZC_EV_SCROLL, x, y, 0, 0);
}

void zc_host_push_button(int32_t button, int32_t action) {
    zc_push(ZC_EV_BUTTON, button, action, zc_cursor_x, zc_cursor_y);
}

void zc_host_push_key(int32_t key, int32_t action, int32_t mods) {
    zc_push(ZC_EV_KEY, key, action, mods, 0);
}

void zc_host_push_char(uint32_t codepoint) {
    zc_push(ZC_EV_CHAR, (int32_t)codepoint, 0, 0, 0);
}

void zc_host_push_scroll(double x, double y) {
    zc_push(ZC_EV_SCROLL, zc_round_coord(x), zc_round_coord(y), 0, 0);
}

void zc_host_push_resize(int32_t width, int32_t height) {
    zc_push(ZC_EV_RESIZE, width, height, 0, 0);
}

void zc_host_push_close(void) {
    zc_push(ZC_EV_CLOSE, 0, 0, 0, 0);
}

/* Host-neutral IME bridge: a future platform text-input layer can call these
 * with marked/preedit bytes and committed text; the ring carries the lengths
 * and the buffers are read by the Zincar host in order. */
void zc_host_push_preedit(const uint8_t *data, int32_t len, int32_t caret) {
    if (len < 0) { len = 0; }
    if (len > 64) { len = 64; }
    if (caret < 0) { caret = 0; }
    if (caret > len) { caret = len; }
    if (data && len > 0) { memcpy(zc_ime_preedit, data, (size_t)len); }
    zc_ime_preedit_len = len;
    zc_ime_preedit_caret = caret;
    zc_push(ZC_EV_PREEDIT, len, caret, 0, 0);
}

void zc_host_push_commit(const uint8_t *data, int32_t len) {
    if (len < 0) { len = 0; }
    if (len > 64) { len = 64; }
    if (data && len > 0) { memcpy(zc_ime_commit, data, (size_t)len); }
    zc_ime_commit_len = len;
    zc_push(ZC_EV_COMMIT, len, 0, 0, 0);
}

int32_t zc_host_preedit_len(void) { return zc_ime_preedit_len; }
int32_t zc_host_preedit_caret(void) { return zc_ime_preedit_caret; }
int32_t zc_host_preedit_byte(int32_t index) {
    if (index < 0 || index >= zc_ime_preedit_len) { return 0; }
    return zc_ime_preedit[index];
}

int32_t zc_host_commit_len(void) { return zc_ime_commit_len; }
int32_t zc_host_commit_byte(int32_t index) {
    if (index < 0 || index >= zc_ime_commit_len) { return 0; }
    return zc_ime_commit[index];
}

int32_t zc_host_next_event(int32_t *kind, int32_t *a, int32_t *b,
                           int32_t *c, int32_t *d) {
    if (zc_count == 0) { return 0; }
    const ZcHostEvent *ev = &zc_events[zc_head];
    *kind = ev->kind;
    *a = ev->a;
    *b = ev->b;
    *c = ev->c;
    *d = ev->d;
    zc_head = (zc_head + 1) % ZC_HOST_EVENT_CAP;
    zc_count--;
    return 1;
}
