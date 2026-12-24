/* zinui_gl_stub.c — test-only host stub for the pure-Zincar GLFW/OpenGL app.
 *
 * This is NOT a GPU or a real window system. It links the compiled
 * zinui_gl_app.zcr object without GLFW/OpenGL development packages, records the
 * FFI calls, injects deterministic GLFW callbacks (cursor, button, key, char,
 * scroll, resize, close) and validates the shader sources, pipeline setup,
 * instance uploads, offscreen group targets and draw calls the Zincar backend
 * makes.
 *
 * Success exits from glfwTerminate() with status 0; any mismatch prints a
 * diagnostic and exits with a distinct nonzero code.
 */
#define _POSIX_C_SOURCE 200809L
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static void fail(int code) {
    fprintf(stderr, "zinui_gl_stub: check %d failed\n", code);
    exit(code);
}

static int str_has(const char *haystack, const char *needle) {
    return haystack != NULL && strstr(haystack, needle) != NULL;
}

/* ---- Fake window and callback state ----------------------------------- */

static int window_token;
static int current_window_ok;
static int should_close;
static int32_t fb_w = 640;
static int32_t fb_h = 360;
static uint32_t cur_vw;
static uint32_t cur_vh;

typedef void (*ckey)(void *, int32_t, int32_t, int32_t, int32_t);
typedef void (*cchar)(void *, uint32_t);
typedef void (*ccursor)(void *, double, double);
typedef void (*cbutton)(void *, int32_t, int32_t, int32_t);
typedef void (*cscroll)(void *, double, double);
typedef void (*cresize)(void *, int32_t, int32_t);
typedef void (*cclose)(void *);

static ckey cb_key;
static cchar cb_char;
static ccursor cb_cursor;
static cbutton cb_button;
static cscroll cb_scroll;
static cresize cb_resize;
static cclose cb_close;

static int saw_key, saw_char, saw_cursor, saw_button, saw_scroll, saw_resize, saw_close;
static int hint_index;
static int saw_swap_interval;
static int swap_count;
static int destroyed;
static int tick;
static char clipboard[256];
static int32_t cursor_shape;
static int cursor_objects;

int32_t glfwInit(void) {
    /* Drive one deterministic group-layer pass in the gallery smoke so the
     * offscreen framebuffer/blend entry points below are exercised without a
     * rasterizer. The pixel-level group checks run only in the real Linux GL
     * validation path. */
    setenv("ZINUI_GROUP_SMOKE", "1", 1);
    return 1;
}
void glfwWindowHint(int32_t hint, int32_t value) {
    if (hint_index == 0 && (hint != 0x00022002 || value != 3)) fail(1);
    if (hint_index == 1 && (hint != 0x00022003 || value != 3)) fail(2);
    if (hint_index == 2 && (hint != 0x00022008 || value != 0x00032001)) fail(3);
    if (hint_index == 3 && (hint != 0x00022006 || value != 1)) fail(4);
    hint_index++;
}
void *glfwCreateWindow(int32_t width, int32_t height, const char *title,
                       void *monitor, void *share) {
    if (width != 640 || height != 360) fail(5);
    if (title == NULL || strcmp(title, "Zinui Gallery") != 0) fail(6);
    if (monitor != NULL || share != NULL) fail(7);
    if (hint_index != 4) fail(8);
    current_window_ok = 1;
    return &window_token;
}
void glfwMakeContextCurrent(void *window) {
    if (window != &window_token) fail(9);
}
void glfwSwapInterval(int32_t interval) {
    if (interval != 1) fail(10);
    saw_swap_interval = 1;
}
void glfwSetKeyCallback(void *w, ckey cb) { if (w != &window_token || !cb) fail(11); cb_key = cb; }
void glfwSetCharCallback(void *w, cchar cb) { if (w != &window_token || !cb) fail(12); cb_char = cb; }
void glfwSetCursorPosCallback(void *w, ccursor cb) { if (w != &window_token || !cb) fail(13); cb_cursor = cb; }
void glfwSetMouseButtonCallback(void *w, cbutton cb) { if (w != &window_token || !cb) fail(14); cb_button = cb; }
void glfwSetScrollCallback(void *w, cscroll cb) { if (w != &window_token || !cb) fail(15); cb_scroll = cb; }
void glfwSetFramebufferSizeCallback(void *w, cresize cb) { if (w != &window_token || !cb) fail(16); cb_resize = cb; }
void glfwSetWindowCloseCallback(void *w, cclose cb) { if (w != &window_token || !cb) fail(17); cb_close = cb; }

static void inject_events(void) {
    void *w = &window_token;
    if (tick == 0) {
        cb_cursor(w, 121.25, 80.75);
        saw_cursor = 1;
        cb_button(w, 0, 1, 0);
        cb_button(w, 0, 0, 0);
        saw_button = 1;
        cb_key(w, 258, 0, 1, 0);
        cb_key(w, 258, 0, 0, 0);
        saw_key = 1;
        cb_char(w, 65);
        saw_char = 1;
        cb_scroll(w, 0.0, 1.0);
        saw_scroll = 1;
        tick = 1;
    } else if (tick == 1) {
        fb_w = 800;
        fb_h = 480;
        cb_resize(w, fb_w, fb_h);
        saw_resize = 1;
        tick = 2;
    } else {
        cb_close(w);
        saw_close = 1;
        should_close = 1;
        tick = 3;
    }
}

void glfwPollEvents(void) {
    if (!cb_key || !cb_char || !cb_cursor || !cb_button || !cb_scroll ||
        !cb_resize || !cb_close) fail(18);
    inject_events();
}
void glfwWaitEvents(void) {
    inject_events();
}
int32_t glfwWindowShouldClose(void *window) {
    if (window != &window_token) fail(19);
    return should_close;
}
void glfwSwapBuffers(void *window) {
    if (window != &window_token) fail(20);
    if (!cur_vw || !cur_vh) fail(21);
    swap_count++;
}
void glfwGetFramebufferSize(void *window, int32_t *width, int32_t *height) {
    if (window != &window_token || !width || !height) fail(22);
    *width = fb_w;
    *height = fb_h;
}
void glfwSetWindowSize(void *window, int32_t width, int32_t height) {
    if (window != &window_token || width <= 0 || height <= 0) fail(109);
    fb_w = width;
    fb_h = height;
}
void glfwDestroyWindow(void *window) {
    if (window != &window_token || !current_window_ok) fail(23);
    destroyed = 1;
}
void *glfwCreateStandardCursor(int32_t shape) {
    if (shape != 0x00036001 && shape != 0x00036002 && shape != 0x00036004) fail(120);
    cursor_objects++;
    return (void *)(intptr_t)(shape & 0xffff);
}
void glfwDestroyCursor(void *cursor) {
    if (!cursor || cursor_objects <= 0) fail(121);
    cursor_objects--;
}
void glfwSetCursor(void *window, void *cursor) {
    if (window != &window_token || !cursor) fail(122);
    cursor_shape = (int32_t)(intptr_t)cursor;
}
void glfwSetClipboardString(void *window, const char *text) {
    if (window != &window_token || !text) fail(123);
    strncpy(clipboard, text, sizeof(clipboard) - 1);
    clipboard[sizeof(clipboard) - 1] = 0;
}
const char *glfwGetClipboardString(void *window) {
    if (window != &window_token) fail(124);
    return clipboard;
}

/* ---- Fake OpenGL state and validation --------------------------------- */

static int shader_count;
static int vertex_shaders;
static int sdf_fragments;
static int glyph_fragments;
static int image_fragments;
static int group_fragments;
static int program_count;
static int links;
static int textures;
static int textures_deleted;
static int image_tex_images;
static int vaos;
static int vbos;
static int gl_buffer_data_calls;
static int gl_buffer_subdata_calls;
static int gl_draw_calls;
static int gl_clear_calls;
static int gl_scissor_calls;
static int gl_viewport_calls;
static int gl_blend_set;
static int gl_uniform1i_calls;
static int gl_uniform2i_calls;
static uint32_t gl_attrib_divisors;
static int gl_pixel_store_ok;
static int gl_tex_image_ok;
static int gl_tex_params;
static int saw_viewport_640;
static int saw_viewport_800;
static int saw_sdf_draw;
static int saw_glyph_draw;
static int saw_image_draw;
static int image_draws;
static int group_composite_draws;
static int latest_instances;
static int latest_shape;
static int clear_color_ok;
static int clear_color_transparent_ok;
static int saw_opaque_clear;
static int saw_transparent_clear;
static int active_program;
static int active_texture_ok;
static uint32_t current_texture;

static uint32_t atlas_tex_id;
static uint32_t image_tex_ids[8];
static int image_tex_count;
static uint32_t group_tex_ids[8];
static int group_tex_count;

static uint32_t framebuffers;
static uint32_t framebuffers_deleted;
static int framebuffer_attaches;
static int framebuffer_status_checks;
static int framebuffer_binds;
static uint32_t bound_framebuffer;
static uint32_t pending_framebuffer;
static int pending_framebuffer_attached;
static int saw_fbo_content_blend;
static int saw_group_composite_blend;
static int blend_func_separate_calls;

static uint32_t gl_get_u32(const uint8_t *p) {
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) |
           ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

void glClearColor(float r, float g, float b, float a) {
    if (!(r >= 0.0f && r <= 1.0f && g >= 0.0f && g <= 1.0f &&
          b >= 0.0f && b <= 1.0f && (a == 1.0f || a == 0.0f))) fail(30);
    if (a == 1.0f) {
        if (!(r > 0.0f && g > 0.0f && b > 0.0f)) fail(31);
        clear_color_ok = 1;
        return;
    }
    /* Transparent clear for a group target: rgba(0, 0, 0, 0). */
    if (r != 0.0f || g != 0.0f || b != 0.0f) fail(31);
    if (bound_framebuffer == 0) fail(138);
    clear_color_transparent_ok = 1;
}

void glShaderSource(uint32_t shader, int32_t count,
                    const char *const *strings, const int32_t *length) {
    if (shader == 0 || count != 1 || strings == NULL || strings[0] == NULL ||
        length != NULL) fail(32);
    const char *src = strings[0];
    if (!str_has(src, "#version 330 core")) fail(33);
    if (str_has(src, "gl_VertexID") && str_has(src, "uniform ivec2 u_viewport") &&
        str_has(src, "flat out ivec4 v_shape")) {
        vertex_shaders++;
    } else if (str_has(src, "sd_round_box") && str_has(src, "smoothstep")) {
        sdf_fragments++;
    } else if (str_has(src, "texelFetch(u_atlas") && str_has(src, "ivec2 cell")) {
        glyph_fragments++;
    } else if (str_has(src, "texelFetch(u_image") && str_has(src, "u_image") &&
               str_has(src, "v_params.y")) {
        image_fragments++;
    } else if (str_has(src, "texelFetch(u_group") && str_has(src, "u_group") &&
               str_has(src, "th - 1 - sy")) {
        group_fragments++;
    } else {
        fail(34);
    }
}

uint32_t glCreateShader(uint32_t type) {
    shader_count++;
    if (type != 0x8B31 && type != 0x8B30) fail(35);
    return 100u + (uint32_t)shader_count;
}
void glCompileShader(uint32_t shader) {
    if (shader < 101u || shader > 100u + (uint32_t)shader_count) fail(36);
}
void glGetShaderiv(uint32_t shader, uint32_t pname, int32_t *params) {
    if (shader < 101u || pname != 0x8B81 || params == NULL) fail(37);
    *params = 1;
}
void glDeleteShader(uint32_t shader) {
    if (shader < 101u || shader > 100u + (uint32_t)shader_count) fail(38);
}
uint32_t glCreateProgram(void) { program_count++; return 200u + (uint32_t)program_count; }
void glAttachShader(uint32_t program, uint32_t shader) {
    if (program < 201u || shader < 101u) fail(39);
}
void glLinkProgram(uint32_t program) {
    if (program < 201u) fail(40);
    links++;
}
void glGetProgramiv(uint32_t program, uint32_t pname, int32_t *params) {
    if (program < 201u || pname != 0x8B82 || params == NULL) fail(41);
    *params = 1;
}
void glDeleteProgram(uint32_t program) {
    if (program < 201u) fail(42);
}
int32_t glGetUniformLocation(uint32_t program, const char *name) {
    if (program < 201u || name == NULL) fail(43);
    if (strcmp(name, "u_viewport") == 0) return 100;
    if (strcmp(name, "u_atlas") == 0) return 200;
    if (strcmp(name, "u_image") == 0) return 300;
    if (strcmp(name, "u_group") == 0) return 400;
    fail(44);
    return -1;
}
void glUseProgram(uint32_t program) {
    if (program < 201u) fail(45);
    active_program = (int)program;
}
void glUniform1i(int32_t location, int32_t value) {
    if (value != 0 || active_program == 0) fail(46);
    if (location == 200 || location == 300 || location == 400) {
        gl_uniform1i_calls++;
        return;
    }
    fail(46);
}
void glUniform2i(int32_t location, int32_t x, int32_t y) {
    if (location != 100 || x <= 0 || y <= 0 || active_program == 0) fail(47);
    if ((uint32_t)x != cur_vw || (uint32_t)y != cur_vh) fail(48);
    gl_uniform2i_calls++;
}

void glViewport(int32_t x, int32_t y, int32_t width, int32_t height) {
    if (x != 0 || y != 0 || width <= 0 || height <= 0) fail(49);
    cur_vw = (uint32_t)width;
    cur_vh = (uint32_t)height;
    if (width == 640 && height == 360) saw_viewport_640 = 1;
    if (width == 800 && height == 480) saw_viewport_800 = 1;
    gl_viewport_calls++;
}
void glEnable(uint32_t cap) {
    if (cap == 0x0BE2) { gl_blend_set = 1; return; }
    if (cap == 0x0C11) { return; }
    fail(50);
}
void glDisable(uint32_t cap) {
    if (cap != 0x0C11) fail(51);
}
void glBlendFunc(uint32_t src, uint32_t dst) {
    if (src != 0x0302 || dst != 0x0303) fail(52);
}
void glBlendFuncSeparate(uint32_t src_rgb, uint32_t dst_rgb,
                         uint32_t src_alpha, uint32_t dst_alpha) {
    if (src_alpha != 0x0001 || dst_alpha != 0x0303) fail(139);
    if (src_rgb == 0x0302 && dst_rgb == 0x0303) {
        saw_fbo_content_blend = 1;   /* straight rgb + premultiplied alpha */
    } else if (src_rgb == 0x0001 && dst_rgb == 0x0303) {
        saw_group_composite_blend = 1; /* premultiplied source-over */
    } else {
        fail(140);
    }
    blend_func_separate_calls++;
}
void glScissor(int32_t x, int32_t y, int32_t width, int32_t height) {
    if (x < 0 || y < 0 || width < 0 || height < 0) fail(53);
    if ((uint32_t)x + (uint32_t)width > cur_vw ||
        (uint32_t)y + (uint32_t)height > cur_vh) fail(54);
    gl_scissor_calls++;
}
void glClear(uint32_t mask) {
    if (mask != 0x00004000) fail(55);
    if (clear_color_ok) {
        clear_color_ok = 0;
        saw_opaque_clear = 1;
    } else if (clear_color_transparent_ok) {
        clear_color_transparent_ok = 0;
        saw_transparent_clear = 1;
    } else {
        fail(55);
    }
    gl_clear_calls++;
}
void glPixelStorei(uint32_t pname, int32_t param) {
    if (pname != 0x0CF5 || param != 1) fail(56);
    gl_pixel_store_ok = 1;
}
void glActiveTexture(uint32_t texture) {
    if (texture != 0x84C0) fail(57);
    active_texture_ok = 1;
}
void glGenTextures(int32_t count, uint32_t *out) {
    if (count != 1 || out == NULL) fail(58);
    textures++;
    *out = 300u + (uint32_t)textures;
}
void glBindTexture(uint32_t target, uint32_t texture) {
    if (target != 0x0DE1 || texture < 301u) fail(59);
    current_texture = texture;
}
void glDeleteTextures(int32_t count, uint32_t *ids) {
    if (count != 1 || ids == NULL || ids[0] < 301u) fail(133);
    textures_deleted++;
}
void glGenFramebuffers(int32_t count, uint32_t *out) {
    if (count != 1 || out == NULL) fail(142);
    framebuffers++;
    *out = 600u + framebuffers;
    pending_framebuffer = *out;
    pending_framebuffer_attached = 0;
}
void glBindFramebuffer(uint32_t target, uint32_t framebuffer) {
    if (target != 0x8D40) fail(144);
    if (framebuffer != 0) {
        int known = 0;
        for (uint32_t i = 1; i <= framebuffers; i++) {
            if (framebuffer == 600u + i) known = 1;
        }
        if (!known) fail(145);
    }
    bound_framebuffer = framebuffer;
    framebuffer_binds++;
}
void glFramebufferTexture2D(uint32_t target, uint32_t attachment,
                            uint32_t textarget, uint32_t texture, int32_t level) {
    if (target != 0x8D40 || attachment != 0x8CE0 ||
        textarget != 0x0DE1 || level != 0) fail(146);
    int group_tex = 0;
    for (int i = 0; i < group_tex_count; i++) {
        if (group_tex_ids[i] == texture) group_tex = 1;
    }
    if (!group_tex) fail(147);
    if (bound_framebuffer == 0 || bound_framebuffer != pending_framebuffer) fail(148);
    pending_framebuffer_attached = 1;
    framebuffer_attaches++;
}
uint32_t glCheckFramebufferStatus(uint32_t target) {
    if (target != 0x8D40 || bound_framebuffer == 0 ||
        bound_framebuffer != pending_framebuffer || !pending_framebuffer_attached) {
        fail(149);
    }
    framebuffer_status_checks++;
    return 0x8CD5; /* GL_FRAMEBUFFER_COMPLETE */
}
void glDeleteFramebuffers(int32_t count, uint32_t *ids) {
    if (count != 1 || ids == NULL) fail(150);
    int known = 0;
    for (uint32_t i = 1; i <= framebuffers; i++) {
        if (ids[0] == 600u + i) known = 1;
    }
    if (!known) fail(151);
    framebuffers_deleted++;
}
void glTexParameteri(uint32_t target, uint32_t pname, int32_t param) {
    if (target != 0x0DE1) fail(60);
    if (pname == 0x2801 || pname == 0x2800) {
        if (param != 0x2600) fail(61);
    } else if (pname == 0x2802 || pname == 0x2803) {
        if (param != 0x812F) fail(62);
    } else {
        fail(63);
    }
    gl_tex_params++;
}
void glTexImage2D(uint32_t target, int32_t level, int32_t internal,
                  int32_t width, int32_t height, int32_t border,
                  uint32_t format, uint32_t kind, const void *pixels) {
    if (target != 0x0DE1 || level != 0 || border != 0) fail(64);
    if (internal == 0x8229) {
        if (pixels == NULL) fail(64);
        if (width != 128 || height != 48 || format != 0x1903 ||
            kind != 0x1401) fail(64);
        const uint8_t *p = (const uint8_t *)pixels;
        int nonzero = 0;
        for (int i = 0; i < 128 * 48; i++) {
            if (p[i] != 0 && p[i] != 255) fail(65);
            if (p[i] == 255) nonzero++;
        }
        if (nonzero < 200) fail(66);
        if (p[0] != 0 || p[7] != 0 || p[7 * 128 + 7] != 0) fail(67);
        if (p[10] != 255) fail(68); /* '!' glyph cell (8,0), column 2, row 0 */
        atlas_tex_id = current_texture;
        gl_tex_image_ok = 1;
        return;
    }
    if (internal != 0x8058 || format != 0x1908 || kind != 0x1401) fail(126);
    if (width == 2 && height == 2) {
        if (pixels == NULL) fail(126);
        static const uint8_t demo_tex[16] = {
            255, 0, 0, 255, 0, 255, 0, 255,
            0, 0, 255, 255, 255, 255, 255, 255
        };
        if (memcmp(pixels, demo_tex, sizeof(demo_tex)) != 0) fail(127);
        if (image_tex_count < 8) { image_tex_ids[image_tex_count++] = current_texture; }
        image_tex_images++;
        return;
    }
    /* Full-viewport premultiplied offscreen group target (allocation only). */
    if (pixels != NULL || width != fb_w || height != fb_h) fail(141);
    if (group_tex_count < 8) { group_tex_ids[group_tex_count++] = current_texture; }
}
void glGenVertexArrays(int32_t count, uint32_t *out) {
    if (count != 1 || out == NULL) fail(69);
    vaos++;
    *out = 400u + (uint32_t)vaos;
}
void glBindVertexArray(uint32_t array) {
    if (array < 401u) fail(70);
}
void glEnableVertexAttribArray(uint32_t index) {
    if (index > 2) fail(71);
}
void glVertexAttribDivisor(uint32_t index, uint32_t divisor) {
    if (index > 2 || divisor != 1) fail(111);
    gl_attrib_divisors |= (1u << index);
}
void glDeleteVertexArrays(int32_t count, uint32_t *arrays) {
    if (count != 1 || arrays == NULL || arrays[0] < 401u) fail(72);
}
void glGenBuffers(int32_t count, uint32_t *out) {
    if (count != 1 || out == NULL) fail(73);
    vbos++;
    *out = 500u + (uint32_t)vbos;
}
void glBindBuffer(uint32_t target, uint32_t buffer) {
    if (target != 0x8892 || buffer < 501u) fail(74);
}
void glBufferData(uint32_t target, int64_t size, const void *data, uint32_t usage) {
    if (target != 0x8892 || size != 2048 * 48 || data != NULL || usage != 0x88E8) {
        fail(75);
    }
    gl_buffer_data_calls++;
}
void glBufferSubData(uint32_t target, int64_t offset, int64_t size, const void *data) {
    if (target != 0x8892 || offset != 0 || size <= 0 || (size % 48) != 0 ||
        data == NULL) fail(76);
    const uint8_t *p = (const uint8_t *)data;
    int32_t x = (int32_t)gl_get_u32(p + 0);
    int32_t y = (int32_t)gl_get_u32(p + 4);
    int32_t w = (int32_t)gl_get_u32(p + 8);
    int32_t h = (int32_t)gl_get_u32(p + 12);
    int32_t radius = (int32_t)gl_get_u32(p + 16);
    int32_t thickness = (int32_t)gl_get_u32(p + 20);
    uint32_t color = gl_get_u32(p + 24);
    int32_t opacity = (int32_t)gl_get_u32(p + 28);
    int32_t shape = (int32_t)gl_get_u32(p + 32);
    int32_t glyph = (int32_t)gl_get_u32(p + 36);
    int32_t scale = (int32_t)gl_get_u32(p + 40);
    if (x < -100000 || y < -100000 || w <= 0 || h <= 0) fail(77);
    if (radius < 0 || thickness < 0) fail(78);
    if ((color & 255u) == 0 || opacity < 1 || opacity > 255) fail(79);
    if (shape < 0 || shape > 4) fail(80);
    if (shape == 3) {
        if (glyph < 0 || glyph > 94 || scale < 1 || scale > 16) fail(81);
        saw_glyph_draw = 1;
    } else if (shape == 4) {
        if (glyph != 0 || scale != 0 || radius < 0 || thickness <= 0) fail(129);
        saw_image_draw = 1;
    } else {
        saw_sdf_draw = 1;
    }
    latest_shape = shape;
    latest_instances = (int)(size / 48);
    gl_buffer_subdata_calls++;
}
void glDrawArraysInstanced(uint32_t mode, int32_t first, int32_t count,
                           int32_t instances) {
    if (mode != 0x0004 || first != 0 || count != 6 || instances <= 0) fail(82);
    if (instances != latest_instances) fail(83);
    if (!active_texture_ok) fail(84);
    if (latest_shape == 3 && current_texture != atlas_tex_id) fail(130);
    if (latest_shape == 4) {
        int group_tex = 0;
        for (int i = 0; i < group_tex_count; i++) {
            if (group_tex_ids[i] == current_texture) group_tex = 1;
        }
        if (group_tex) {
            /* Composite of a finished group target into its parent. */
            group_composite_draws++;
        } else {
            int image_tex = 0;
            for (int i = 0; i < image_tex_count; i++) {
                if (image_tex_ids[i] == current_texture) image_tex = 1;
            }
            if (!image_tex || image_tex_images <= 0) fail(131);
            image_draws++;
        }
    }
    gl_draw_calls++;
}
void glDeleteBuffers(int32_t count, uint32_t *buffers) {
    if (count != 1 || buffers == NULL || buffers[0] < 501u) fail(85);
}
uint32_t glGetError(void) { return 0; }
void glReadPixels(int32_t x, int32_t y, int32_t width, int32_t height,
                  uint32_t format, uint32_t kind, uint8_t *pixels) {
    /* The fake host has no rasterizer; real readback assertions run only in
     * the gated Linux GLFW/OpenGL check (experiments/zinui/run_gl_linux.sh). */
    (void)x; (void)y; (void)width; (void)height; (void)format; (void)kind;
    (void)pixels;
    fail(110);
}

void glVertexAttribIPointer(uint32_t index, int32_t size, uint32_t type,
                            int32_t stride, const void *pointer) {
    if (index > 2 || size != 4 || type != 0x1404 || stride != 48) fail(86);
    uintptr_t off = (uintptr_t)pointer;
    if (index == 0 && off != 0) fail(87);
    if (index == 1 && off != 16) fail(88);
    if (index == 2 && off != 32) fail(89);
}

/* ---- Final validation -------------------------------------------------- */

static void validate_and_exit(void) {
    if (!current_window_ok || !destroyed) fail(90);
    if (!saw_swap_interval) fail(91);
    if (hint_index != 4) fail(92);
    if (vertex_shaders != 1 || sdf_fragments != 1 || glyph_fragments != 1 ||
        image_fragments != 1 || group_fragments != 1) fail(93);
    if (program_count != 4 || links != 4) fail(94);
    if (textures != 4 || vaos != 1 || vbos != 1) fail(95);
    if (gl_buffer_data_calls != 1) fail(96);
    if (!gl_pixel_store_ok || !gl_tex_image_ok || gl_tex_params != 16) fail(97);
    if (gl_attrib_divisors != 7u) fail(112);
    if (!active_texture_ok || !gl_blend_set) fail(98);
    if (gl_uniform1i_calls != 4) fail(99);
    if (!saw_viewport_640 || !saw_viewport_800) fail(100);
    if (gl_viewport_calls < 2) fail(101);
    if (!saw_sdf_draw || !saw_glyph_draw || !saw_image_draw) fail(102);
    /* The persistent texture cache must upload the unchanged gallery image
     * exactly once across the frames driven by inject_events(). */
    if (image_draws < 2 || image_tex_images != 1) fail(132);
    if (textures_deleted != 4) fail(134);
    /* Group targets: two nested full-viewport FBOs created, attached, status
     * checked, composited (inner into outer, outer into the window) and deleted
     * once on the 800x480 resize (they are not needed again afterwards). */
    if (framebuffers != 2 || framebuffers_deleted != 2) fail(152);
    if (framebuffer_attaches != 2 || framebuffer_status_checks != 2) fail(153);
    if (framebuffer_binds < 4) fail(154);
    if (group_composite_draws != 2) fail(155);
    if (!saw_fbo_content_blend || !saw_group_composite_blend) fail(156);
    if (blend_func_separate_calls < 3) fail(157);
    if (!saw_opaque_clear || !saw_transparent_clear) fail(158);
    if (gl_draw_calls < 3 || gl_buffer_subdata_calls < 3) fail(103);
    if (gl_clear_calls < 2) fail(104);
    if (gl_scissor_calls < 2) fail(105);
    if (gl_uniform2i_calls < gl_draw_calls) fail(106);
    if (swap_count < 2) fail(107);
    if (!saw_cursor || !saw_button || !saw_key || !saw_char ||
        !saw_scroll || !saw_resize || !saw_close) fail(108);
    if (cursor_objects != 0 || cursor_shape == 0) fail(125);
    exit(0);
}

void glfwTerminate(void) {
    validate_and_exit();
}

#ifdef ZINUI_STUB_HOST_MAIN
int32_t hosted_entry(void);
int main(void) {
    return (int)hosted_entry();
}
#endif
