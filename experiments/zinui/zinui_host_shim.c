/* zinui_host_shim.c — minimal unavoidable C glue for the pure-Zincar
 * GLFW + OpenGL 3.3 backend (experiments/zinui/zinui_gl_app.zcr).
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
 * calls, scissor math and event-to-zinui_core translation stay in Zincar.
 * This file has no GLFW or OpenGL headers so it compiles even where the
 * development packages are absent; the three GL entry points are declared
 * with their stable C prototypes and linked from libGL (or OpenGL.framework).
 */
#include <stddef.h>
#include <stdint.h>

/* ---- OpenGL wrapper boundaries ---------------------------------------- */

extern void glShaderSource(uint32_t shader, int32_t count,
                           const char *const *string, const int32_t *length);
extern void glClearColor(float r, float g, float b, float a);
extern void glVertexAttribIPointer(uint32_t index, int32_t size, uint32_t type,
                                   int32_t stride, const void *pointer);

void zinui_gl_shader_source(uint32_t shader, const char *src) {
    const char *one = src;
    glShaderSource(shader, 1, &one, NULL);
}

void zinui_gl_clear_color_rgba(uint32_t c) {
    float r = (float)((c >> 24) & 255u) / 255.0f;
    float g = (float)((c >> 16) & 255u) / 255.0f;
    float b = (float)((c >> 8) & 255u) / 255.0f;
    float a = (float)(c & 255u) / 255.0f;
    glClearColor(r, g, b, a);
}

void zinui_gl_vertex_attrib_ip_offset(uint32_t index, int32_t size, uint32_t type,
                                   int32_t stride, int64_t offset) {
    glVertexAttribIPointer(index, size, type, stride,
                           (const void *)(uintptr_t)offset);
}

/* ---- Input callback bridge -------------------------------------------- */

/* Event kinds shared with zinui_gl_app.zcr. */
enum {
    ZINUI_EV_MOVE = 1,
    ZINUI_EV_BUTTON = 2,
    ZINUI_EV_KEY = 3,
    ZINUI_EV_CHAR = 4,
    ZINUI_EV_SCROLL = 5,
    ZINUI_EV_RESIZE = 6,
    ZINUI_EV_CLOSE = 7
};

typedef struct {
    int32_t kind;
    int32_t a;
    int32_t b;
    int32_t c;
    int32_t d;
} ZcHostEvent;

#define ZINUI_HOST_EVENT_CAP 128
static ZcHostEvent zinui_events[ZINUI_HOST_EVENT_CAP];
static int32_t zinui_head;
static int32_t zinui_tail;
static int32_t zinui_count;
static int32_t zinui_cursor_x;
static int32_t zinui_cursor_y;

static int32_t zinui_round_coord(double v) {
    return (int32_t)(v >= 0.0 ? v + 0.5 : v - 0.5);
}

static void zinui_push(int32_t kind, int32_t a, int32_t b, int32_t c, int32_t d) {
    if (zinui_count >= ZINUI_HOST_EVENT_CAP) { return; }
    zinui_events[zinui_tail].kind = kind;
    zinui_events[zinui_tail].a = a;
    zinui_events[zinui_tail].b = b;
    zinui_events[zinui_tail].c = c;
    zinui_events[zinui_tail].d = d;
    zinui_tail = (zinui_tail + 1) % ZINUI_HOST_EVENT_CAP;
    zinui_count++;
}

void zinui_host_push_cursor(double x, double y) {
    zinui_cursor_x = zinui_round_coord(x);
    zinui_cursor_y = zinui_round_coord(y);
    zinui_push(ZINUI_EV_MOVE, zinui_cursor_x, zinui_cursor_y, 0, 0);
}

/* Validation-only integer equivalents of the f64 cursor/scroll callbacks. */
void zinui_host_push_move_px(int32_t x, int32_t y) {
    zinui_cursor_x = x;
    zinui_cursor_y = y;
    zinui_push(ZINUI_EV_MOVE, x, y, 0, 0);
}

void zinui_host_push_scroll_px(int32_t x, int32_t y) {
    zinui_push(ZINUI_EV_SCROLL, x, y, 0, 0);
}

void zinui_host_push_button(int32_t button, int32_t action) {
    zinui_push(ZINUI_EV_BUTTON, button, action, zinui_cursor_x, zinui_cursor_y);
}

void zinui_host_push_key(int32_t key, int32_t action, int32_t mods) {
    zinui_push(ZINUI_EV_KEY, key, action, mods, 0);
}

void zinui_host_push_char(uint32_t codepoint) {
    zinui_push(ZINUI_EV_CHAR, (int32_t)codepoint, 0, 0, 0);
}

void zinui_host_push_scroll(double x, double y) {
    zinui_push(ZINUI_EV_SCROLL, zinui_round_coord(x), zinui_round_coord(y), 0, 0);
}

void zinui_host_push_resize(int32_t width, int32_t height) {
    zinui_push(ZINUI_EV_RESIZE, width, height, 0, 0);
}

void zinui_host_push_close(void) {
    zinui_push(ZINUI_EV_CLOSE, 0, 0, 0, 0);
}

int32_t zinui_host_next_event(int32_t *kind, int32_t *a, int32_t *b,
                           int32_t *c, int32_t *d) {
    if (zinui_count == 0) { return 0; }
    const ZcHostEvent *ev = &zinui_events[zinui_head];
    *kind = ev->kind;
    *a = ev->a;
    *b = ev->b;
    *c = ev->c;
    *d = ev->d;
    zinui_head = (zinui_head + 1) % ZINUI_HOST_EVENT_CAP;
    zinui_count--;
    return 1;
}
