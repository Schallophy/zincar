// gui_metal_host.c — C-only AppKit/CAMetalLayer/Metal host boundary for
// experiments/gui/gui_metal_app.zcr. No Objective-C source or compiler flags
// are used: framework classes and selectors are reached through the
// Objective-C runtime C API and typed objc_msgSend calls.

#include <objc/runtime.h>
#include <objc/message.h>
#include <mach/mach.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef unsigned long NSUInteger;
typedef long NSInteger;
typedef double CGFloat;

typedef struct { CGFloat x; CGFloat y; } NSPoint;
typedef struct { CGFloat width; CGFloat height; } NSSize;
typedef struct { NSPoint origin; NSSize size; } NSRect;
typedef struct { unsigned long location; unsigned long length; } NSRange;
typedef struct { NSUInteger x, y, z; } MTLOrigin;
typedef struct { NSUInteger width, height, depth; } MTLSize;
typedef struct { MTLOrigin origin; MTLSize size; } MTLRegion;
typedef struct { CGFloat originX, originY, width, height, znear, zfar; } MTLViewport;
typedef struct { NSUInteger x, y, width, height; } MTLScissorRect;
typedef struct { double red, green, blue, alpha; } MTLClearColor;

#define ZC_YES ((BOOL)1)
#define ZC_NO ((BOOL)0)
#define ZC_NSNOTFOUND ((unsigned long)0x7fffffffffffffffUL)
#define ZC_UTF8_ENCODING ((unsigned long)4)
#define ZC_NSRECT(x, y, w, h) ((NSRect){ { (CGFloat)(x), (CGFloat)(y) }, { (CGFloat)(w), (CGFloat)(h) } })
#define ZC_NSRANGE(loc, len) ((NSRange){ (unsigned long)(loc), (unsigned long)(len) })
#define ZC_NSPOINT(x, y) ((NSPoint){ (CGFloat)(x), (CGFloat)(y) })

#define ZC_STYLE_TITLED 1UL
#define ZC_STYLE_CLOSABLE 2UL
#define ZC_STYLE_MINIATURIZABLE 4UL
#define ZC_STYLE_RESIZABLE 8UL
#define ZC_BACKING_BUFFERED 2UL
#define ZC_ACTIVATION_REGULAR 0
#define ZC_EVENT_MASK_ANY (~0UL)
#define ZC_MOD_SHIFT (1UL << 17)
#define ZC_MOD_CONTROL (1UL << 18)
#define ZC_MOD_OPTION (1UL << 19)
#define ZC_MOD_COMMAND (1UL << 20)
#define ZC_OCCLUSION_VISIBLE (1UL << 1)

#define ZC_PIXEL_BGRA8 80UL
#define ZC_PIXEL_R8 10UL
#define ZC_USAGE_SHADER_READ 1UL
#define ZC_USAGE_RENDER_TARGET 4UL
#define ZC_STORAGE_SHARED 0UL
#define ZC_LOAD_LOAD 1UL
#define ZC_LOAD_CLEAR 2UL
#define ZC_STORE_STORE 1UL
#define ZC_PRIM_TRIANGLE 3UL
#define ZC_BLEND_ONE 1UL
#define ZC_BLEND_SRC_ALPHA 4UL
#define ZC_BLEND_ONE_MINUS_SRC_ALPHA 5UL
#define ZC_CMD_STATUS_ERROR 5UL

extern id objc_retain(id value);
extern id objc_autorelease(id value);
extern void objc_release(id value);
extern void *objc_autoreleasePoolPush(void);
extern void objc_autoreleasePoolPop(void *pool);
extern void *MTLCreateSystemDefaultDevice(void);
extern id NSDefaultRunLoopMode;

static inline SEL zc_sel(const char *name) { return sel_registerName(name); }
static inline id zc_cls(const char *name) { return (id)objc_getClass(name); }

static id zc_msg0(id o, const char *s) {
    return ((id (*)(id, SEL))objc_msgSend)(o, zc_sel(s));
}
static id zc_msg1(id o, const char *s, id a) {
    return ((id (*)(id, SEL, id))objc_msgSend)(o, zc_sel(s), a);
}
static void zc_void0(id o, const char *s) {
    ((void (*)(id, SEL))objc_msgSend)(o, zc_sel(s));
}
static void zc_void1id(id o, const char *s, id a) {
    ((void (*)(id, SEL, id))objc_msgSend)(o, zc_sel(s), a);
}
static void zc_void1u(id o, const char *s, NSUInteger a) {
    ((void (*)(id, SEL, NSUInteger))objc_msgSend)(o, zc_sel(s), a);
}
static void zc_void1b(id o, const char *s, BOOL a) {
    ((void (*)(id, SEL, BOOL))objc_msgSend)(o, zc_sel(s), a);
}
static void zc_void1i(id o, const char *s, NSInteger a) {
    ((void (*)(id, SEL, NSInteger))objc_msgSend)(o, zc_sel(s), a);
}
static void zc_void1d(id o, const char *s, double a) {
    ((void (*)(id, SEL, double))objc_msgSend)(o, zc_sel(s), a);
}
static BOOL zc_bool0(id o, const char *s) {
    return ((BOOL (*)(id, SEL))objc_msgSend)(o, zc_sel(s));
}
static NSUInteger zc_uint0(id o, const char *s) {
    return ((NSUInteger (*)(id, SEL))objc_msgSend)(o, zc_sel(s));
}
static NSInteger zc_int0(id o, const char *s) {
    return ((NSInteger (*)(id, SEL))objc_msgSend)(o, zc_sel(s));
}
static double zc_double0(id o, const char *s) {
    return ((double (*)(id, SEL))objc_msgSend)(o, zc_sel(s));
}
static void *zc_ptr0(id o, const char *s) {
    return ((void *(*)(id, SEL))objc_msgSend)(o, zc_sel(s));
}

static id zc_nsstring_utf8(const char *text) {
    return ((id (*)(id, SEL, const char *))objc_msgSend)(
        zc_cls("NSString"), zc_sel("stringWithUTF8String:"), text ? text : "");
}
static id zc_nsstring_bytes(const uint8_t *data, int64_t length) {
    id alloc = zc_msg0(zc_cls("NSString"), "alloc");
    return ((id (*)(id, SEL, const void *, NSUInteger, NSUInteger))objc_msgSend)(
        alloc, zc_sel("initWithBytes:length:encoding:"),
        data, (NSUInteger)length, ZC_UTF8_ENCODING);
}

// ---------------------------------------------------------------------------
// Error / status surface.

static char zc_metal_error[512];
static int64_t zc_metal_status;

static void zc_set_status(int64_t status, const char *message) {
    zc_metal_status = status;
    if (message) {
        snprintf(zc_metal_error, sizeof(zc_metal_error), "%s", message);
    } else {
        zc_metal_error[0] = '\0';
    }
}

static void zc_clear_error(void) {
    zc_metal_status = 0;
    zc_metal_error[0] = '\0';
}

int64_t zc_metal_last_status(void) { return zc_metal_status; }
const char *zc_metal_last_error(void) { return zc_metal_error; }

// ---------------------------------------------------------------------------
// Host event ring shared with gui_metal_app.zcr.

enum {
    ZC_MEV_MOVE = 1,
    ZC_MEV_BUTTON = 2,
    ZC_MEV_KEY = 3,
    ZC_MEV_CHAR = 4,
    ZC_MEV_SCROLL = 5,
    ZC_MEV_RESIZE = 6,
    ZC_MEV_CLOSE = 7,
    ZC_MEV_IME_PREEDIT = 8,
    ZC_MEV_IME_COMMIT = 9,
    ZC_MEV_IME_CANCEL = 10
};

#define ZC_METAL_TEXT_CAP 64
typedef struct {
    int32_t kind;
    int32_t a;
    int32_t b;
    int32_t c;
    int32_t d;
    int32_t text_length;
    uint8_t text[ZC_METAL_TEXT_CAP];
} ZcMetalEvent;

#define ZC_METAL_EVENT_CAP 256
static ZcMetalEvent zc_events[ZC_METAL_EVENT_CAP];
static int32_t zc_ev_head;
static int32_t zc_ev_tail;
static int32_t zc_ev_count;
static int32_t zc_cursor_x;
static int32_t zc_cursor_y;
static int32_t zc_current_text_length;
static uint8_t zc_current_text[ZC_METAL_TEXT_CAP];

static void zc_push_event(int32_t kind, int32_t a, int32_t b, int32_t c, int32_t d) {
    if (zc_ev_count >= ZC_METAL_EVENT_CAP) { return; }
    zc_events[zc_ev_tail].kind = kind;
    zc_events[zc_ev_tail].a = a;
    zc_events[zc_ev_tail].b = b;
    zc_events[zc_ev_tail].c = c;
    zc_events[zc_ev_tail].d = d;
    zc_events[zc_ev_tail].text_length = 0;
    zc_ev_tail = (zc_ev_tail + 1) % ZC_METAL_EVENT_CAP;
    zc_ev_count++;
}

static void zc_push_text_event(int32_t kind, int32_t caret,
                               const uint8_t *text, int32_t length) {
    if (zc_ev_count >= ZC_METAL_EVENT_CAP || length < 0 ||
        length > ZC_METAL_TEXT_CAP || (length > 0 && !text)) { return; }
    zc_events[zc_ev_tail].kind = kind;
    zc_events[zc_ev_tail].a = caret;
    zc_events[zc_ev_tail].b = 0;
    zc_events[zc_ev_tail].c = 0;
    zc_events[zc_ev_tail].d = 0;
    zc_events[zc_ev_tail].text_length = length;
    if (length > 0) {
        memcpy(zc_events[zc_ev_tail].text, text, (size_t)length);
    }
    zc_ev_tail = (zc_ev_tail + 1) % ZC_METAL_EVENT_CAP;
    zc_ev_count++;
}

static int32_t zc_round_i32(double v) { return (int32_t)llround(v); }

// ---------------------------------------------------------------------------
// Window/view state and dynamic AppKit classes.

typedef struct ZcMetalWindowHandle {
    id window;
    id view;
    id layer;
    id delegate;
    BOOL closed;
    int32_t last_w;
    int32_t last_h;
    BOOL reported;
} ZcMetalWindowHandle;

static ZcMetalWindowHandle *zc_active_window;

static id zc_input_text;
static id zc_marked_text;
static NSUInteger zc_document_caret_utf16;
static NSUInteger zc_marked_start_utf16;
static NSRange zc_marked_selection;
static NSRect zc_input_caret_rect;
static BOOL zc_input_focused;

static void zc_replace_string(id *slot, id value) {
    id old = *slot;
    *slot = value ? objc_retain(value) : NULL;
    if (old) { objc_release(old); }
}

static void zc_view_update_drawable_size(ZcMetalWindowHandle *handle) {
    if (!handle || !handle->window || !handle->view || !handle->layer) { return; }
    CGFloat scale = zc_double0(handle->window, "backingScaleFactor");
    if (scale <= 0.0) { scale = 1.0; }
    NSRect bounds = ((NSRect (*)(id, SEL))objc_msgSend)(handle->view, zc_sel("bounds"));
    zc_void1d(handle->layer, "setContentsScale:", scale);
    NSSize drawable = { round(bounds.size.width * scale), round(bounds.size.height * scale) };
    if (drawable.width < 1.0) { drawable.width = 1.0; }
    if (drawable.height < 1.0) { drawable.height = 1.0; }
    ((void (*)(id, SEL, NSSize))objc_msgSend)(handle->layer, zc_sel("setDrawableSize:"), drawable);
}

static BOOL zc_view_is_flipped(id self, SEL _cmd) {
    (void)self; (void)_cmd;
    return ZC_YES;
}
static BOOL zc_view_accepts_first_responder(id self, SEL _cmd) {
    (void)self; (void)_cmd;
    return ZC_YES;
}
static id zc_view_make_backing_layer(id self, SEL _cmd) {
    (void)self; (void)_cmd;
    return zc_msg0((id)objc_getClass("CAMetalLayer"), "layer");
}

static void zc_view_set_frame_size(id self, SEL _cmd, NSSize new_size) {
    Class super_class = class_getSuperclass(object_getClass(self));
    IMP super_imp = class_getMethodImplementation(super_class, _cmd);
    if (super_imp) {
        ((void (*)(id, SEL, NSSize))super_imp)(self, _cmd, new_size);
    }
    ZcMetalWindowHandle *handle = zc_active_window;
    if (!handle) { return; }
    zc_view_update_drawable_size(handle);
    int32_t w = zc_round_i32(new_size.width);
    int32_t h = zc_round_i32(new_size.height);
    if (!handle->reported) {
        handle->reported = ZC_YES;
        handle->last_w = w;
        handle->last_h = h;
        return;
    }
    if (w != handle->last_w || h != handle->last_h) {
        handle->last_w = w;
        handle->last_h = h;
        if (w > 0 && h > 0) {
            zc_push_event(ZC_MEV_RESIZE, w, h, 0, 0);
        }
    }
}

static NSPoint zc_view_point_for_event(id self, id event) {
    NSPoint window_point = ((NSPoint (*)(id, SEL))objc_msgSend)(
        event, zc_sel("locationInWindow"));
    return ((NSPoint (*)(id, SEL, NSPoint, id))objc_msgSend)(
        self, zc_sel("convertPoint:fromView:"), window_point, NULL);
}

static void zc_view_push_move(id self, id event) {
    NSPoint p = zc_view_point_for_event(self, event);
    zc_cursor_x = zc_round_i32(p.x);
    zc_cursor_y = zc_round_i32(p.y);
    zc_push_event(ZC_MEV_MOVE, zc_cursor_x, zc_cursor_y, 0, 0);
}

static void zc_view_push_button(id self, id event, int32_t button, int32_t down) {
    NSPoint p = zc_view_point_for_event(self, event);
    zc_cursor_x = zc_round_i32(p.x);
    zc_cursor_y = zc_round_i32(p.y);
    zc_push_event(ZC_MEV_BUTTON, button, down, zc_cursor_x, zc_cursor_y);
}

static int32_t zc_mods_for_event(id event) {
    NSUInteger flags = zc_uint0(event, "modifierFlags");
    int32_t mods = 0;
    if ((flags & ZC_MOD_SHIFT) != 0) { mods |= 1; }
    if ((flags & ZC_MOD_CONTROL) != 0) { mods |= 2; }
    if ((flags & ZC_MOD_OPTION) != 0) { mods |= 4; }
    if ((flags & ZC_MOD_COMMAND) != 0) { mods |= 8; }
    return mods;
}

static void zc_view_mouse_moved(id self, SEL _cmd, id event) {
    (void)_cmd; zc_view_push_move(self, event);
}
static void zc_view_mouse_dragged(id self, SEL _cmd, id event) {
    (void)_cmd; zc_view_push_move(self, event);
}
static void zc_view_mouse_entered(id self, SEL _cmd, id event) {
    (void)_cmd; zc_view_push_move(self, event);
}
static void zc_view_mouse_down(id self, SEL _cmd, id event) {
    (void)_cmd; zc_view_push_button(self, event, 0, 1);
}
static void zc_view_mouse_up(id self, SEL _cmd, id event) {
    (void)_cmd; zc_view_push_button(self, event, 0, 0);
}
static void zc_view_right_mouse_down(id self, SEL _cmd, id event) {
    (void)_cmd; zc_view_push_button(self, event, 1, 1);
}
static void zc_view_right_mouse_up(id self, SEL _cmd, id event) {
    (void)_cmd; zc_view_push_button(self, event, 1, 0);
}

static void zc_view_scroll_wheel(id self, SEL _cmd, id event) {
    (void)self; (void)_cmd;
    double dx = 0.0;
    double dy = 0.0;
    if (zc_bool0(event, "hasPreciseScrollingDeltas")) {
        dx = zc_double0(event, "scrollingDeltaX");
        dy = zc_double0(event, "scrollingDeltaY");
    } else {
        dx = zc_double0(event, "deltaX");
        dy = zc_double0(event, "deltaY");
    }
    int32_t ix = zc_round_i32(dx);
    int32_t iy = zc_round_i32(dy);
    if (ix != 0 || iy != 0) {
        zc_push_event(ZC_MEV_SCROLL, ix, iy, 0, 0);
    }
}

static void zc_view_key_down(id self, SEL _cmd, id event) {
    (void)_cmd;
    NSUInteger flags = zc_uint0(event, "modifierFlags");
    int32_t mods = zc_mods_for_event(event);
    zc_push_event(ZC_MEV_KEY, (int32_t)zc_uint0(event, "keyCode"), 1, mods, 0);
    if ((flags & (ZC_MOD_COMMAND | ZC_MOD_CONTROL)) != 0) { return; }
    id context = zc_msg0(self, "inputContext");
    if (context) { zc_void1id(context, "handleEvent:", event); }
}

static void zc_view_key_up(id self, SEL _cmd, id event) {
    (void)self; (void)_cmd;
    zc_push_event(ZC_MEV_KEY, (int32_t)zc_uint0(event, "keyCode"), 0,
                  zc_mods_for_event(event), 0);
}

static id zc_string_for_input(id value) {
    if (!value) { return NULL; }
    Class attributed = (Class)objc_getClass("NSAttributedString");
    if (attributed && ((BOOL (*)(id, SEL, Class))objc_msgSend)(
            value, zc_sel("isKindOfClass:"), attributed)) {
        return zc_msg0(value, "string");
    }
    return value;
}

static void zc_push_ime_text(int32_t kind, int32_t caret, id string) {
    if (!string) { return; }
    id data = ((id (*)(id, SEL, NSUInteger))objc_msgSend)(
        string, zc_sel("dataUsingEncoding:"), ZC_UTF8_ENCODING);
    if (!data) { return; }
    NSUInteger length = zc_uint0(data, "length");
    if (length > ZC_METAL_TEXT_CAP) { return; }
    const uint8_t *bytes = (const uint8_t *)zc_ptr0(data, "bytes");
    zc_push_text_event(kind, caret, bytes, (int32_t)length);
}

static void zc_view_insert_text(id self, SEL _cmd, id value, NSRange replacement) {
    (void)self; (void)_cmd; (void)replacement;
    id string = zc_string_for_input(value);
    zc_push_ime_text(ZC_MEV_IME_COMMIT, 0, string);
    zc_replace_string(&zc_marked_text, NULL);
    zc_marked_selection = ZC_NSRANGE(0, 0);
}

static void zc_view_set_marked_text(id self, SEL _cmd, id value,
                                    NSRange selected, NSRange replacement) {
    (void)self; (void)_cmd; (void)replacement;
    id string = zc_string_for_input(value);
    if (!string) { return; }
    id data = ((id (*)(id, SEL, NSUInteger))objc_msgSend)(
        string, zc_sel("dataUsingEncoding:"), ZC_UTF8_ENCODING);
    if (!data || zc_uint0(data, "length") > ZC_METAL_TEXT_CAP) { return; }
    NSUInteger string_len = zc_uint0(string, "length");
    NSUInteger location = selected.location;
    if (location == ZC_NSNOTFOUND || location > string_len) { location = string_len; }
    id prefix = ((id (*)(id, SEL, NSUInteger))objc_msgSend)(
        string, zc_sel("substringToIndex:"), location);
    id prefix_data = prefix ? ((id (*)(id, SEL, NSUInteger))objc_msgSend)(
        prefix, zc_sel("dataUsingEncoding:"), ZC_UTF8_ENCODING) : NULL;
    int32_t caret = prefix_data ? (int32_t)zc_uint0(prefix_data, "length") : 0;
    if (!zc_marked_text) { zc_marked_start_utf16 = zc_document_caret_utf16; }
    zc_replace_string(&zc_marked_text, string);
    NSUInteger selection_length = selected.length;
    if (selection_length > string_len - location) {
        selection_length = string_len - location;
    }
    zc_marked_selection = ZC_NSRANGE(location, selection_length);
    const uint8_t *bytes = (const uint8_t *)zc_ptr0(data, "bytes");
    zc_push_text_event(ZC_MEV_IME_PREEDIT, caret, bytes, (int32_t)zc_uint0(data, "length"));
}

static void zc_view_unmark_text(id self, SEL _cmd) {
    (void)self; (void)_cmd;
    if (zc_marked_text) {
        zc_push_ime_text(ZC_MEV_IME_COMMIT, 0, zc_marked_text);
        zc_replace_string(&zc_marked_text, NULL);
        zc_marked_selection = ZC_NSRANGE(0, 0);
    }
}

static BOOL zc_view_has_marked_text(id self, SEL _cmd) {
    (void)self; (void)_cmd;
    return zc_marked_text ? ZC_YES : ZC_NO;
}

static NSRange zc_view_marked_range(id self, SEL _cmd) {
    (void)self; (void)_cmd;
    if (!zc_marked_text) { return ZC_NSRANGE(ZC_NSNOTFOUND, 0); }
    return ZC_NSRANGE(zc_marked_start_utf16, zc_uint0(zc_marked_text, "length"));
}

static NSRange zc_view_selected_range(id self, SEL _cmd) {
    (void)self; (void)_cmd;
    if (zc_marked_text) {
        return ZC_NSRANGE(zc_marked_start_utf16 + zc_marked_selection.location,
                          zc_marked_selection.length);
    }
    return ZC_NSRANGE(zc_document_caret_utf16, 0);
}

static id zc_view_valid_attributes(id self, SEL _cmd) {
    (void)self; (void)_cmd;
    return zc_msg0((id)objc_getClass("NSArray"), "array");
}

static id zc_view_attributed_substring(id self, SEL _cmd, NSRange range,
                                      NSRange *actual_range) {
    (void)self; (void)_cmd;
    id full = zc_input_text ? zc_msg0(zc_input_text, "mutableCopy") : NULL;
    if (!full) {
        full = zc_msg0(zc_msg0((id)objc_getClass("NSMutableString"), "alloc"), "init");
    }
    if (zc_marked_text) {
        NSUInteger start = zc_marked_start_utf16;
        NSUInteger full_len = zc_uint0(full, "length");
        if (start > full_len) { start = full_len; }
        ((void (*)(id, SEL, id, NSUInteger))objc_msgSend)(
            full, zc_sel("insertString:atIndex:"), zc_marked_text, start);
    }
    NSUInteger full_len = zc_uint0(full, "length");
    if (range.location == ZC_NSNOTFOUND || range.location > full_len) {
        if (full) { objc_release(full); }
        return NULL;
    }
    NSUInteger length = range.length;
    if (length > full_len - range.location) { length = full_len - range.location; }
    NSRange actual = ZC_NSRANGE(range.location, length);
    if (actual_range) { *actual_range = actual; }
    id part = ((id (*)(id, SEL, NSRange))objc_msgSend)(
        full, zc_sel("substringWithRange:"), actual);
    id attributed_alloc = zc_msg0((id)objc_getClass("NSAttributedString"), "alloc");
    id result = attributed_alloc ? zc_msg1(attributed_alloc, "initWithString:", part) : NULL;
    if (full) { objc_release(full); }
    return result ? objc_autorelease(result) : NULL;
}

static NSUInteger zc_view_character_index(id self, SEL _cmd, NSPoint point) {
    (void)self; (void)_cmd; (void)point;
    return zc_view_selected_range(self, _cmd).location;
}

static NSRect zc_view_first_rect(id self, SEL _cmd, NSRange range,
                                 NSRange *actual_range) {
    (void)_cmd;
    if (actual_range) {
        *actual_range = ZC_NSRANGE(range.location == ZC_NSNOTFOUND
                                        ? zc_document_caret_utf16 : range.location,
                                    range.length);
    }
    id win = zc_msg0(self, "window");
    if (!win) { return ZC_NSRECT(0, 0, 0, 0); }
    return ((NSRect (*)(id, SEL, NSRect))objc_msgSend)(
        self, zc_sel("convertRectToScreen:"), zc_input_caret_rect);
}

static void zc_view_do_command(id self, SEL _cmd, SEL selector) {
    (void)self; (void)_cmd;
    if (selector == zc_sel("cancelOperation:")) {
        zc_replace_string(&zc_marked_text, NULL);
        zc_marked_selection = ZC_NSRANGE(0, 0);
        zc_push_event(ZC_MEV_IME_CANCEL, 0, 0, 0, 0);
    }
}

static Class zc_view_class;
static Class zc_delegate_class;

static void zc_install_view_methods(Class cls) {
    class_addMethod(cls, zc_sel("isFlipped"), (IMP)zc_view_is_flipped, "c@:");
    class_addMethod(cls, zc_sel("acceptsFirstResponder"),
                    (IMP)zc_view_accepts_first_responder, "c@:");
    class_addMethod(cls, zc_sel("makeBackingLayer"),
                    (IMP)zc_view_make_backing_layer, "@@:");
    class_addMethod(cls, zc_sel("setFrameSize:"), (IMP)zc_view_set_frame_size,
                    "v@:{CGSize=dd}");
    class_addMethod(cls, zc_sel("mouseMoved:"), (IMP)zc_view_mouse_moved, "v@:@");
    class_addMethod(cls, zc_sel("mouseDragged:"), (IMP)zc_view_mouse_dragged, "v@:@");
    class_addMethod(cls, zc_sel("mouseEntered:"), (IMP)zc_view_mouse_entered, "v@:@");
    class_addMethod(cls, zc_sel("mouseDown:"), (IMP)zc_view_mouse_down, "v@:@");
    class_addMethod(cls, zc_sel("mouseUp:"), (IMP)zc_view_mouse_up, "v@:@");
    class_addMethod(cls, zc_sel("rightMouseDown:"), (IMP)zc_view_right_mouse_down, "v@:@");
    class_addMethod(cls, zc_sel("rightMouseUp:"), (IMP)zc_view_right_mouse_up, "v@:@");
    class_addMethod(cls, zc_sel("scrollWheel:"), (IMP)zc_view_scroll_wheel, "v@:@");
    class_addMethod(cls, zc_sel("keyDown:"), (IMP)zc_view_key_down, "v@:@");
    class_addMethod(cls, zc_sel("keyUp:"), (IMP)zc_view_key_up, "v@:@");
    class_addMethod(cls, zc_sel("insertText:replacementRange:"),
                    (IMP)zc_view_insert_text, "v@:@{_NSRange=QQ}");
    class_addMethod(cls, zc_sel("setMarkedText:selectedRange:replacementRange:"),
                    (IMP)zc_view_set_marked_text, "v@:@{_NSRange=QQ}{_NSRange=QQ}");
    class_addMethod(cls, zc_sel("unmarkText"), (IMP)zc_view_unmark_text, "v@:");
    class_addMethod(cls, zc_sel("hasMarkedText"), (IMP)zc_view_has_marked_text, "c@:");
    class_addMethod(cls, zc_sel("markedRange"), (IMP)zc_view_marked_range, "{_NSRange=QQ}@:");
    class_addMethod(cls, zc_sel("selectedRange"), (IMP)zc_view_selected_range, "{_NSRange=QQ}@:");
    class_addMethod(cls, zc_sel("validAttributesForMarkedText"),
                    (IMP)zc_view_valid_attributes, "@@:");
    class_addMethod(cls, zc_sel("attributedSubstringForProposedRange:actualRange:"),
                    (IMP)zc_view_attributed_substring, "@@:{_NSRange=QQ}^{_NSRange=QQ}");
    class_addMethod(cls, zc_sel("characterIndexForPoint:"),
                    (IMP)zc_view_character_index, "Q@:{CGPoint=dd}");
    class_addMethod(cls, zc_sel("firstRectForCharacterRange:actualRange:"),
                    (IMP)zc_view_first_rect,
                    "{CGRect={CGPoint=dd}{CGSize=dd}}@:{_NSRange=QQ}^{_NSRange=QQ}");
    class_addMethod(cls, zc_sel("doCommandBySelector:"),
                    (IMP)zc_view_do_command, "v@::");
}

static void zc_window_will_close(id self, SEL _cmd, id notification) {
    (void)self; (void)_cmd; (void)notification;
    ZcMetalWindowHandle *handle = zc_active_window;
    if (handle && !handle->closed) {
        handle->closed = ZC_YES;
        zc_push_event(ZC_MEV_CLOSE, 0, 0, 0, 0);
    }
}

static Class zc_make_view_class(void) {
    if (zc_view_class) { return zc_view_class; }
    Class base = (Class)objc_getClass("NSView");
    Class cls = objc_allocateClassPair(base, "ZcMetalView", 0);
    if (!cls) { return NULL; }
    zc_install_view_methods(cls);
    Protocol *proto = objc_getProtocol("NSTextInputClient");
    if (proto) { class_addProtocol(cls, proto); }
    objc_registerClassPair(cls);
    zc_view_class = cls;
    return cls;
}

static Class zc_make_delegate_class(void) {
    if (zc_delegate_class) { return zc_delegate_class; }
    Class base = (Class)objc_getClass("NSObject");
    Class cls = objc_allocateClassPair(base, "ZcMetalWindowDelegate", 0);
    if (!cls) { return NULL; }
    class_addMethod(cls, zc_sel("windowWillClose:"), (IMP)zc_window_will_close, "v@:@");
    Protocol *proto = objc_getProtocol("NSWindowDelegate");
    if (proto) { class_addProtocol(cls, proto); }
    objc_registerClassPair(cls);
    zc_delegate_class = cls;
    return cls;
}

// ---------------------------------------------------------------------------
// Application and window lifecycle.

void *zc_metal_app_create(void) {
    void *pool = objc_autoreleasePoolPush();
    zc_clear_error();
    id app = zc_msg0(zc_cls("NSApplication"), "sharedApplication");
    zc_void1i(app, "setActivationPolicy:", ZC_ACTIVATION_REGULAR);
    id bar = zc_msg0(zc_msg0(zc_cls("NSMenu"), "alloc"), "init");
    id app_item = zc_msg0(zc_msg0(zc_cls("NSMenuItem"), "alloc"), "init");
    zc_void1id(bar, "addItem:", app_item);
    id app_menu = zc_msg0(zc_msg0(zc_cls("NSMenu"), "alloc"), "init");
    ((id (*)(id, SEL, id, SEL, id))objc_msgSend)(
        app_menu, zc_sel("addItemWithTitle:action:keyEquivalent:"),
        zc_nsstring_utf8("Quit"), zc_sel("terminate:"), zc_nsstring_utf8("q"));
    zc_void1id(app_item, "setSubmenu:", app_menu);
    zc_void1id(app, "setMainMenu:", bar);
    zc_void0(app, "finishLaunching");
    objc_release(app_menu);
    objc_release(app_item);
    objc_release(bar);
    void *handle = calloc(1, sizeof(void *));
    if (handle) { *(id *)handle = objc_retain(app); }
    objc_autoreleasePoolPop(pool);
    return handle;
}

void zc_metal_app_destroy(void *app) {
    if (!app) { return; }
    id app_obj = *(id *)app;
    if (app_obj) { objc_release(app_obj); }
    free(app);
}

void *zc_metal_window_create(void *app, void *device, int32_t width, int32_t height,
                             const char *title) {
    void *pool = objc_autoreleasePoolPush();
    zc_clear_error();
    (void)app;
    if (width < 1 || height < 1 || width > 16384 || height > 16384) {
        zc_set_status(-1, "window_create: invalid size");
        objc_autoreleasePoolPop(pool);
        return NULL;
    }
    id dev = (id)device;
    if (!dev) {
        zc_set_status(-1, "window_create: null device");
        objc_autoreleasePoolPop(pool);
        return NULL;
    }
    Class view_cls = zc_make_view_class();
    Class delegate_cls = zc_make_delegate_class();
    if (!view_cls || !delegate_cls) {
        zc_set_status(-1, "window_create: runtime class registration failed");
        objc_autoreleasePoolPop(pool);
        return NULL;
    }
    NSRect rect = ZC_NSRECT(0, 0, width, height);
    NSUInteger style = ZC_STYLE_TITLED | ZC_STYLE_CLOSABLE |
        ZC_STYLE_MINIATURIZABLE | ZC_STYLE_RESIZABLE;
    id window_alloc = zc_msg0(zc_cls("NSWindow"), "alloc");
    id window = ((id (*)(id, SEL, NSRect, NSUInteger, NSUInteger, BOOL))objc_msgSend)(
        window_alloc, zc_sel("initWithContentRect:styleMask:backing:defer:"),
        rect, style, ZC_BACKING_BUFFERED, ZC_NO);
    if (!window) {
        zc_set_status(-1, "window_create: NSWindow failed");
        objc_autoreleasePoolPop(pool);
        return NULL;
    }
    zc_void1b(window, "setReleasedWhenClosed:", ZC_NO);
    id title_string = zc_nsstring_utf8(title ? title : "Zinui");
    zc_void1id(window, "setTitle:", title_string);
    id view_alloc = zc_msg0((id)view_cls, "alloc");
    id view = ((id (*)(id, SEL, NSRect))objc_msgSend)(
        view_alloc, zc_sel("initWithFrame:"), rect);
    zc_void1b(view, "setWantsLayer:", ZC_YES);
    zc_void1id(window, "setContentView:", view);
    id layer = zc_msg0(view, "layer");
    if (!layer) {
        zc_set_status(-1, "window_create: content layer missing");
        objc_release(window);
        objc_release(view);
        objc_autoreleasePoolPop(pool);
        return NULL;
    }
    Class metal_layer_cls = (Class)objc_getClass("CAMetalLayer");
    if (metal_layer_cls && !((BOOL (*)(id, SEL, Class))objc_msgSend)(
            layer, zc_sel("isKindOfClass:"), metal_layer_cls)) {
        zc_set_status(-1, "window_create: content layer is not CAMetalLayer");
        objc_release(window);
        objc_release(view);
        objc_autoreleasePoolPop(pool);
        return NULL;
    }
    zc_void1id(layer, "setDevice:", dev);
    zc_void1u(layer, "setPixelFormat:", ZC_PIXEL_BGRA8);
    zc_void1b(layer, "setFramebufferOnly:", ZC_YES);
    zc_void1u(layer, "setMaximumDrawableCount:", 2);
    zc_void1b(window, "setAcceptsMouseMovedEvents:", ZC_YES);
    zc_void1id(window, "makeFirstResponder:", view);
    id delegate = class_createInstance(delegate_cls, 0);
    ZcMetalWindowHandle *handle = (ZcMetalWindowHandle *)calloc(1, sizeof(*handle));
    if (!handle) {
        objc_release(delegate);
        objc_release(window);
        objc_release(view);
        objc_autoreleasePoolPop(pool);
        return NULL;
    }
    handle->window = window;
    handle->view = view;
    handle->layer = objc_retain(layer);
    handle->delegate = delegate;
    handle->closed = ZC_NO;
    handle->last_w = width;
    handle->last_h = height;
    handle->reported = ZC_YES;
    zc_active_window = handle;
    zc_void1id(window, "setDelegate:", delegate);
    zc_void0(window, "center");
    zc_void1id(window, "makeKeyAndOrderFront:", NULL);
    zc_void1b(zc_msg0(zc_cls("NSApplication"), "sharedApplication"),
              "activateIgnoringOtherApps:", ZC_YES);
    zc_void0(window, "displayIfNeeded");
    // Tracking area so mouseMoved/mouseEntered reach the dynamic view.
    NSRect track_rect = ZC_NSRECT(0, 0, 0, 0);
    id track_alloc = zc_msg0(zc_cls("NSTrackingArea"), "alloc");
    id tracking = ((id (*)(id, SEL, NSRect, NSUInteger, id, id))objc_msgSend)(
        track_alloc, zc_sel("initWithRect:options:owner:userInfo:"),
        track_rect, 0x223UL, view, NULL);
    if (tracking) {
        zc_void1id(view, "addTrackingArea:", tracking);
        objc_release(tracking);
    }
    zc_view_update_drawable_size(handle);
    zc_replace_string(&zc_input_text, zc_nsstring_utf8(""));
    zc_replace_string(&zc_marked_text, NULL);
    zc_input_focused = ZC_NO;
    zc_document_caret_utf16 = 0;
    zc_marked_start_utf16 = 0;
    zc_marked_selection = ZC_NSRANGE(0, 0);
    zc_input_caret_rect = ZC_NSRECT(0, 0, 1, 1);
    objc_autoreleasePoolPop(pool);
    return handle;
}

void zc_metal_window_destroy(void *window) {
    if (!window) { return; }
    ZcMetalWindowHandle *handle = (ZcMetalWindowHandle *)window;
    void *pool = objc_autoreleasePoolPush();
    if (handle->window) {
        zc_void1id(handle->window, "setDelegate:", NULL);
        zc_void0(handle->window, "close");
    }
    if (zc_active_window == handle) { zc_active_window = NULL; }
    if (handle->delegate) { objc_release(handle->delegate); }
    if (handle->layer) { objc_release(handle->layer); }
    if (handle->window) { objc_release(handle->window); }
    if (handle->view) { objc_release(handle->view); }
    free(handle);
    zc_replace_string(&zc_input_text, NULL);
    zc_replace_string(&zc_marked_text, NULL);
    objc_autoreleasePoolPop(pool);
}

int32_t zc_metal_window_width(void *window) {
    ZcMetalWindowHandle *handle = (ZcMetalWindowHandle *)window;
    if (!handle || !handle->view) { return 0; }
    NSRect bounds = ((NSRect (*)(id, SEL))objc_msgSend)(handle->view, zc_sel("bounds"));
    return zc_round_i32(bounds.size.width);
}

int32_t zc_metal_window_height(void *window) {
    ZcMetalWindowHandle *handle = (ZcMetalWindowHandle *)window;
    if (!handle || !handle->view) { return 0; }
    NSRect bounds = ((NSRect (*)(id, SEL))objc_msgSend)(handle->view, zc_sel("bounds"));
    return zc_round_i32(bounds.size.height);
}

int32_t zc_metal_window_drawable_width(void *window) {
    ZcMetalWindowHandle *handle = (ZcMetalWindowHandle *)window;
    if (!handle || !handle->layer) { return 0; }
    NSSize size = ((NSSize (*)(id, SEL))objc_msgSend)(handle->layer, zc_sel("drawableSize"));
    return zc_round_i32(size.width);
}

int32_t zc_metal_window_drawable_height(void *window) {
    ZcMetalWindowHandle *handle = (ZcMetalWindowHandle *)window;
    if (!handle || !handle->layer) { return 0; }
    NSSize size = ((NSSize (*)(id, SEL))objc_msgSend)(handle->layer, zc_sel("drawableSize"));
    return zc_round_i32(size.height);
}

int32_t zc_metal_window_visible(void *window) {
    ZcMetalWindowHandle *handle = (ZcMetalWindowHandle *)window;
    if (!handle || !handle->window) { return 0; }
    if (!zc_bool0(handle->window, "isVisible") ||
        zc_bool0(handle->window, "isMiniaturized")) { return 0; }
    id app = zc_msg0(zc_cls("NSApplication"), "sharedApplication");
    if (zc_bool0(app, "isActive") &&
        (zc_uint0(handle->window, "occlusionState") & ZC_OCCLUSION_VISIBLE) == 0) {
        return 0;
    }
    return 1;
}

int32_t zc_metal_window_should_close(void *window) {
    ZcMetalWindowHandle *handle = (ZcMetalWindowHandle *)window;
    if (!handle) { return 1; }
    return handle->closed ? 1 : 0;
}

// ---------------------------------------------------------------------------
// Event pump.

static void zc_send_event(id event) {
    id app = zc_msg0(zc_cls("NSApplication"), "sharedApplication");
    zc_void1id(app, "sendEvent:", event);
}

void zc_metal_pump_events(void *app) {
    (void)app;
    void *pool = objc_autoreleasePoolPush();
    id ns_app = zc_msg0(zc_cls("NSApplication"), "sharedApplication");
    id past = zc_msg0(zc_cls("NSDate"), "distantPast");
    for (;;) {
        id event = ((id (*)(id, SEL, NSUInteger, id, id, BOOL))objc_msgSend)(
            ns_app, zc_sel("nextEventMatchingMask:untilDate:inMode:dequeue:"),
            ZC_EVENT_MASK_ANY, past, (id)NSDefaultRunLoopMode, ZC_YES);
        if (!event) { break; }
        zc_send_event(event);
    }
    objc_autoreleasePoolPop(pool);
}

void zc_metal_wait_events(void *app) {
    (void)app;
    void *pool = objc_autoreleasePoolPush();
    id ns_app = zc_msg0(zc_cls("NSApplication"), "sharedApplication");
    id future = zc_msg0(zc_cls("NSDate"), "distantFuture");
    id event = ((id (*)(id, SEL, NSUInteger, id, id, BOOL))objc_msgSend)(
        ns_app, zc_sel("nextEventMatchingMask:untilDate:inMode:dequeue:"),
        ZC_EVENT_MASK_ANY, future, (id)NSDefaultRunLoopMode, ZC_YES);
    if (event) { zc_send_event(event); }
    objc_autoreleasePoolPop(pool);
    zc_metal_pump_events(app);
}

void zc_metal_wait_events_for(void *app, int32_t milliseconds) {
    (void)app;
    if (milliseconds < 0) { milliseconds = 0; }
    void *pool = objc_autoreleasePoolPush();
    id ns_app = zc_msg0(zc_cls("NSApplication"), "sharedApplication");
    id until = ((id (*)(id, SEL, double))objc_msgSend)(
        zc_cls("NSDate"), zc_sel("dateWithTimeIntervalSinceNow:"),
        (double)milliseconds / 1000.0);
    id event = ((id (*)(id, SEL, NSUInteger, id, id, BOOL))objc_msgSend)(
        ns_app, zc_sel("nextEventMatchingMask:untilDate:inMode:dequeue:"),
        ZC_EVENT_MASK_ANY, until, (id)NSDefaultRunLoopMode, ZC_YES);
    if (event) { zc_send_event(event); }
    objc_autoreleasePoolPop(pool);
    zc_metal_pump_events(app);
}

int32_t zc_metal_next_event(int32_t *kind, int32_t *a, int32_t *b,
                            int32_t *c, int32_t *d) {
    if (zc_ev_count == 0) { return 0; }
    ZcMetalEvent *event = &zc_events[zc_ev_head];
    if (kind) { *kind = event->kind; }
    if (a) { *a = event->a; }
    if (b) { *b = event->b; }
    if (c) { *c = event->c; }
    if (d) { *d = event->d; }
    zc_current_text_length = event->text_length;
    if (event->text_length > 0) {
        memcpy(zc_current_text, event->text, (size_t)event->text_length);
    }
    zc_ev_head = (zc_ev_head + 1) % ZC_METAL_EVENT_CAP;
    zc_ev_count--;
    return 1;
}

int32_t zc_metal_event_text_length(void) { return zc_current_text_length; }

int32_t zc_metal_event_text_byte(int32_t index) {
    if (index < 0 || index >= zc_current_text_length) { return -1; }
    return zc_current_text[index];
}

// ---------------------------------------------------------------------------
// Metal device and objects.

void *zc_metal_device_create(void) {
    void *pool = objc_autoreleasePoolPush();
    zc_clear_error();
    id device = (id)MTLCreateSystemDefaultDevice();
    if (!device) {
        zc_set_status(-1, "MTLCreateSystemDefaultDevice returned nil");
        objc_autoreleasePoolPop(pool);
        return NULL;
    }
    objc_autoreleasePoolPop(pool);
    return device;
}

void zc_metal_device_destroy(void *device) {
    if (device) { objc_release((id)device); }
}

const char *zc_metal_device_name(void *device) {
    static char name_buffer[256];
    id dev = (id)device;
    if (!dev) {
        name_buffer[0] = '\0';
        return name_buffer;
    }
    void *pool = objc_autoreleasePoolPush();
    id name = zc_msg0(dev, "name");
    const char *utf8 = name ? (const char *)zc_ptr0(name, "UTF8String") : "";
    if (!utf8) { utf8 = ""; }
    snprintf(name_buffer, sizeof(name_buffer), "%s", utf8);
    objc_autoreleasePoolPop(pool);
    return name_buffer;
}

void *zc_metal_queue_create(void *device) {
    void *pool = objc_autoreleasePoolPush();
    id dev = (id)device;
    if (!dev) {
        zc_set_status(-1, "queue_create: null device");
        objc_autoreleasePoolPop(pool);
        return NULL;
    }
    id queue = zc_msg0(dev, "newCommandQueue");
    if (!queue) {
        zc_set_status(-1, "newCommandQueue failed");
    }
    objc_autoreleasePoolPop(pool);
    return queue;
}

void zc_metal_queue_destroy(void *queue) {
    if (queue) { objc_release((id)queue); }
}

void *zc_metal_library_create(void *device, const char *msl) {
    void *pool = objc_autoreleasePoolPush();
    zc_clear_error();
    id dev = (id)device;
    if (!dev || !msl) {
        zc_set_status(-1, "library_create: null device or source");
        objc_autoreleasePoolPop(pool);
        return NULL;
    }
    id source = zc_nsstring_utf8(msl);
    if (!source) {
        zc_set_status(-1, "library_create: source is not UTF-8");
        objc_autoreleasePoolPop(pool);
        return NULL;
    }
    id error = NULL;
    id library = ((id (*)(id, SEL, id, id, id *))objc_msgSend)(
        dev, zc_sel("newLibraryWithSource:options:error:"), source, NULL, &error);
    if (!library) {
        id message = error ? zc_msg0(error, "localizedDescription") : NULL;
        const char *utf8 = message ? (const char *)zc_ptr0(message, "UTF8String") : "unknown error";
        snprintf(zc_metal_error, sizeof(zc_metal_error), "Metal library: %s", utf8 ? utf8 : "unknown error");
        zc_metal_status = -1;
    }
    objc_autoreleasePoolPop(pool);
    return library;
}

void zc_metal_library_destroy(void *library) {
    if (library) { objc_release((id)library); }
}

void *zc_metal_pipeline_create(void *device, void *library, const char *vertex_name,
                               const char *fragment_name, int32_t blend) {
    void *pool = objc_autoreleasePoolPush();
    zc_clear_error();
    id dev = (id)device;
    id lib = (id)library;
    if (!dev || !lib || !vertex_name || !fragment_name) {
        zc_set_status(-1, "pipeline_create: null argument");
        objc_autoreleasePoolPop(pool);
        return NULL;
    }
    id vertex = zc_msg1(lib, "newFunctionWithName:", zc_nsstring_utf8(vertex_name));
    id fragment = zc_msg1(lib, "newFunctionWithName:", zc_nsstring_utf8(fragment_name));
    if (!vertex || !fragment) {
        snprintf(zc_metal_error, sizeof(zc_metal_error),
                 "pipeline_create: missing function %s/%s", vertex_name, fragment_name);
        zc_metal_status = -1;
        if (vertex) { objc_release(vertex); }
        if (fragment) { objc_release(fragment); }
        objc_autoreleasePoolPop(pool);
        return NULL;
    }
    id descriptor = zc_msg0(zc_msg0(zc_cls("MTLRenderPipelineDescriptor"), "alloc"), "init");
    zc_void1id(descriptor, "setVertexFunction:", vertex);
    zc_void1id(descriptor, "setFragmentFunction:", fragment);
    id attachments = zc_msg0(descriptor, "colorAttachments");
    id attachment = ((id (*)(id, SEL, NSUInteger))objc_msgSend)(
        attachments, zc_sel("objectAtIndexedSubscript:"), 0UL);
    zc_void1u(attachment, "setPixelFormat:", ZC_PIXEL_BGRA8);
    if (blend != 0) {
        zc_void1b(attachment, "setBlendingEnabled:", ZC_YES);
        zc_void1u(attachment, "setRgbBlendOperation:", 0UL);
        zc_void1u(attachment, "setAlphaBlendOperation:", 0UL);
        zc_void1u(attachment, "setSourceRGBBlendFactor:", ZC_BLEND_SRC_ALPHA);
        zc_void1u(attachment, "setDestinationRGBBlendFactor:", ZC_BLEND_ONE_MINUS_SRC_ALPHA);
        zc_void1u(attachment, "setSourceAlphaBlendFactor:", ZC_BLEND_ONE);
        zc_void1u(attachment, "setDestinationAlphaBlendFactor:", ZC_BLEND_ONE_MINUS_SRC_ALPHA);
    }
    id error = NULL;
    id pipeline = ((id (*)(id, SEL, id, id *))objc_msgSend)(
        dev, zc_sel("newRenderPipelineStateWithDescriptor:error:"), descriptor, &error);
    if (!pipeline) {
        id message = error ? zc_msg0(error, "localizedDescription") : NULL;
        const char *utf8 = message ? (const char *)zc_ptr0(message, "UTF8String") : "unknown error";
        snprintf(zc_metal_error, sizeof(zc_metal_error), "Metal pipeline: %s", utf8 ? utf8 : "unknown error");
        zc_metal_status = -1;
    }
    objc_release(descriptor);
    objc_release(vertex);
    objc_release(fragment);
    objc_autoreleasePoolPop(pool);
    return pipeline;
}

void zc_metal_pipeline_destroy(void *pipeline) {
    if (pipeline) { objc_release((id)pipeline); }
}

void *zc_metal_texture_create_r8(void *device, int32_t width, int32_t height,
                                 const uint8_t *pixels) {
    void *pool = objc_autoreleasePoolPush();
    zc_clear_error();
    id dev = (id)device;
    if (!dev || width < 1 || height < 1 || width > 16384 || height > 16384) {
        zc_set_status(-1, "texture_create_r8: invalid argument");
        objc_autoreleasePoolPop(pool);
        return NULL;
    }
    id descriptor = ((id (*)(id, SEL, NSUInteger, NSUInteger, NSUInteger, BOOL))objc_msgSend)(
        zc_cls("MTLTextureDescriptor"),
        zc_sel("texture2DDescriptorWithPixelFormat:width:height:mipmapped:"),
        ZC_PIXEL_R8, (NSUInteger)width, (NSUInteger)height, ZC_NO);
    zc_void1u(descriptor, "setUsage:", ZC_USAGE_SHADER_READ);
    zc_void1u(descriptor, "setStorageMode:", ZC_STORAGE_SHARED);
    id texture = zc_msg1(dev, "newTextureWithDescriptor:", descriptor);
    if (!texture) {
        zc_set_status(-1, "newTextureWithDescriptor failed");
        objc_autoreleasePoolPop(pool);
        return NULL;
    }
    if (pixels) {
        MTLRegion region = { { 0, 0, 0 }, { (NSUInteger)width, (NSUInteger)height, 1 } };
        ((void (*)(id, SEL, MTLRegion, NSUInteger, const void *, NSUInteger))objc_msgSend)(
            texture, zc_sel("replaceRegion:mipmapLevel:withBytes:bytesPerRow:"),
            region, 0UL, pixels, (NSUInteger)width);
    }
    objc_autoreleasePoolPop(pool);
    return texture;
}

void zc_metal_texture_destroy(void *texture) {
    if (texture) { objc_release((id)texture); }
}

void *zc_metal_buffer_create(void *device, int64_t capacity) {
    void *pool = objc_autoreleasePoolPush();
    zc_clear_error();
    id dev = (id)device;
    if (!dev || capacity < 1 || capacity > (int64_t)(1 << 30)) {
        zc_set_status(-1, "buffer_create: invalid capacity");
        objc_autoreleasePoolPop(pool);
        return NULL;
    }
    id buffer = ((id (*)(id, SEL, NSUInteger, NSUInteger))objc_msgSend)(
        dev, zc_sel("newBufferWithLength:options:"),
        (NSUInteger)capacity, ZC_STORAGE_SHARED);
    if (!buffer) {
        zc_set_status(-1, "newBufferWithLength failed");
    }
    objc_autoreleasePoolPop(pool);
    return buffer;
}

void zc_metal_buffer_destroy(void *buffer) {
    if (buffer) { objc_release((id)buffer); }
}

int32_t zc_metal_buffer_write(void *buffer, int64_t offset, const uint8_t *data,
                              int64_t length) {
    id buf = (id)buffer;
    if (!buf || offset < 0 || length < 0) {
        zc_set_status(-1, "buffer_write: out of range");
        return -1;
    }
    NSUInteger capacity = zc_uint0(buf, "length");
    if ((NSUInteger)offset > capacity ||
        (NSUInteger)length > capacity - (NSUInteger)offset) {
        zc_set_status(-1, "buffer_write: out of range");
        return -1;
    }
    if (length > 0) {
        if (!data) {
            zc_set_status(-1, "buffer_write: null data");
            return -1;
        }
        uint8_t *contents = (uint8_t *)zc_ptr0(buf, "contents");
        if (!contents) {
            zc_set_status(-1, "buffer_write: nil contents");
            return -1;
        }
        memcpy(contents + (size_t)offset, data, (size_t)length);
    }
    return 0;
}

void *zc_metal_target_create(void *device, int32_t width, int32_t height) {
    void *pool = objc_autoreleasePoolPush();
    zc_clear_error();
    id dev = (id)device;
    if (!dev || width < 1 || height < 1 || width > 8192 || height > 8192) {
        zc_set_status(-1, "target_create: invalid argument");
        objc_autoreleasePoolPop(pool);
        return NULL;
    }
    id descriptor = ((id (*)(id, SEL, NSUInteger, NSUInteger, NSUInteger, BOOL))objc_msgSend)(
        zc_cls("MTLTextureDescriptor"),
        zc_sel("texture2DDescriptorWithPixelFormat:width:height:mipmapped:"),
        ZC_PIXEL_BGRA8, (NSUInteger)width, (NSUInteger)height, ZC_NO);
    zc_void1u(descriptor, "setUsage:", ZC_USAGE_RENDER_TARGET | ZC_USAGE_SHADER_READ);
    zc_void1u(descriptor, "setStorageMode:", ZC_STORAGE_SHARED);
    id texture = zc_msg1(dev, "newTextureWithDescriptor:", descriptor);
    if (!texture) {
        zc_set_status(-1, "target texture failed");
    }
    objc_autoreleasePoolPop(pool);
    return texture;
}

void zc_metal_target_destroy(void *target) {
    if (target) { objc_release((id)target); }
}

// ---------------------------------------------------------------------------
// Frame object: one command buffer + one render encoder.

typedef struct ZcMetalFrameHandle {
    id command_buffer;
    id encoder;
    id drawable;
    id target_texture;
    double scale_x;
    double scale_y;
    BOOL presented;
    BOOL offscreen;
    NSUInteger tex_width;
    NSUInteger tex_height;
} ZcMetalFrameHandle;

void *zc_metal_frame_begin(void *device, void *queue, void *window, void *target,
                           int32_t clear_mode, uint32_t clear_rgba,
                           int32_t logical_w, int32_t logical_h) {
    (void)device;
    void *pool = objc_autoreleasePoolPush();
    zc_clear_error();
    id cmd_queue = (id)queue;
    if (!cmd_queue) {
        zc_set_status(-1, "frame_begin: null queue");
        objc_autoreleasePoolPop(pool);
        return NULL;
    }
    if (logical_w < 1 || logical_h < 1) {
        zc_set_status(-1, "frame_begin: non-positive logical viewport");
        objc_autoreleasePoolPop(pool);
        return NULL;
    }
    ZcMetalFrameHandle *frame = (ZcMetalFrameHandle *)calloc(1, sizeof(*frame));
    if (!frame) {
        zc_set_status(-1, "frame_begin: out of memory");
        objc_autoreleasePoolPop(pool);
        return NULL;
    }
    id texture = NULL;
    if (target) {
        id tex = (id)target;
        frame->target_texture = objc_retain(tex);
        frame->offscreen = ZC_YES;
        frame->tex_width = zc_uint0(tex, "width");
        frame->tex_height = zc_uint0(tex, "height");
        frame->scale_x = (double)frame->tex_width / (double)logical_w;
        frame->scale_y = (double)frame->tex_height / (double)logical_h;
        texture = tex;
    } else {
        ZcMetalWindowHandle *handle = (ZcMetalWindowHandle *)window;
        if (!handle || !handle->window || !handle->view || !handle->layer) {
            zc_set_status(-1, "frame_begin: null window");
            free(frame);
            objc_autoreleasePoolPop(pool);
            return NULL;
        }
        zc_view_update_drawable_size(handle);
        id drawable = zc_msg0(handle->layer, "nextDrawable");
        if (!drawable) {
            zc_clear_error();
            free(frame);
            objc_autoreleasePoolPop(pool);
            return NULL;
        }
        frame->drawable = objc_retain(drawable);
        texture = zc_msg0(drawable, "texture");
        frame->tex_width = zc_uint0(texture, "width");
        frame->tex_height = zc_uint0(texture, "height");
        frame->scale_x = (double)frame->tex_width / (double)logical_w;
        frame->scale_y = (double)frame->tex_height / (double)logical_h;
    }
    id command_buffer = zc_msg0(cmd_queue, "commandBuffer");
    if (!command_buffer) {
        zc_set_status(-1, "frame_begin: commandBuffer nil");
        if (frame->drawable) { objc_release(frame->drawable); }
        if (frame->target_texture) { objc_release(frame->target_texture); }
        free(frame);
        objc_autoreleasePoolPop(pool);
        return NULL;
    }
    frame->command_buffer = objc_retain(command_buffer);
    id pass = zc_msg0(zc_cls("MTLRenderPassDescriptor"), "renderPassDescriptor");
    id attachments = zc_msg0(pass, "colorAttachments");
    id attachment = ((id (*)(id, SEL, NSUInteger))objc_msgSend)(
        attachments, zc_sel("objectAtIndexedSubscript:"), 0UL);
    zc_void1id(attachment, "setTexture:", texture);
    zc_void1u(attachment, "setLoadAction:", clear_mode != 0 ? ZC_LOAD_CLEAR : ZC_LOAD_LOAD);
    zc_void1u(attachment, "setStoreAction:", ZC_STORE_STORE);
    MTLClearColor color = {
        (double)((clear_rgba >> 24) & 255u) / 255.0,
        (double)((clear_rgba >> 16) & 255u) / 255.0,
        (double)((clear_rgba >> 8) & 255u) / 255.0,
        (double)(clear_rgba & 255u) / 255.0
    };
    ((void (*)(id, SEL, MTLClearColor))objc_msgSend)(
        attachment, zc_sel("setClearColor:"), color);
    id encoder = zc_msg1(command_buffer, "renderCommandEncoderWithDescriptor:", pass);
    if (!encoder) {
        zc_set_status(-1, "frame_begin: renderCommandEncoder nil");
        if (frame->command_buffer) { objc_release(frame->command_buffer); }
        if (frame->drawable) { objc_release(frame->drawable); }
        if (frame->target_texture) { objc_release(frame->target_texture); }
        free(frame);
        objc_autoreleasePoolPop(pool);
        return NULL;
    }
    frame->encoder = objc_retain(encoder);
    MTLViewport viewport = { 0.0, 0.0, (double)frame->tex_width, (double)frame->tex_height, 0.0, 1.0 };
    ((void (*)(id, SEL, MTLViewport))objc_msgSend)(
        frame->encoder, zc_sel("setViewport:"), viewport);
    MTLScissorRect full = { 0, 0, frame->tex_width, frame->tex_height };
    ((void (*)(id, SEL, MTLScissorRect))objc_msgSend)(
        frame->encoder, zc_sel("setScissorRect:"), full);
    int32_t viewport_size[2] = { logical_w, logical_h };
    ((void (*)(id, SEL, const void *, NSUInteger, NSUInteger))objc_msgSend)(
        frame->encoder, zc_sel("setVertexBytes:length:atIndex:"),
        viewport_size, sizeof(viewport_size), 1UL);
    objc_autoreleasePoolPop(pool);
    return frame;
}

void zc_metal_frame_set_scissor(void *frame, int32_t x, int32_t y, int32_t w, int32_t h) {
    ZcMetalFrameHandle *handle = (ZcMetalFrameHandle *)frame;
    if (!handle || !handle->encoder) { return; }
    int64_t x0 = llround((double)x * handle->scale_x);
    int64_t y0 = llround((double)y * handle->scale_y);
    int64_t x1 = llround((double)(x + w) * handle->scale_x);
    int64_t y1 = llround((double)(y + h) * handle->scale_y);
    int64_t max_w = (int64_t)handle->tex_width;
    int64_t max_h = (int64_t)handle->tex_height;
    if (x0 < 0) { x0 = 0; }
    if (y0 < 0) { y0 = 0; }
    if (x1 > max_w) { x1 = max_w; }
    if (y1 > max_h) { y1 = max_h; }
    if (x1 <= x0 || y1 <= y0) { return; }
    MTLScissorRect rect = {
        (NSUInteger)x0, (NSUInteger)y0,
        (NSUInteger)(x1 - x0), (NSUInteger)(y1 - y0)
    };
    ((void (*)(id, SEL, MTLScissorRect))objc_msgSend)(
        handle->encoder, zc_sel("setScissorRect:"), rect);
}

void zc_metal_frame_bind_pipeline(void *frame, void *pipeline) {
    ZcMetalFrameHandle *handle = (ZcMetalFrameHandle *)frame;
    id state = (id)pipeline;
    if (!handle || !handle->encoder || !state) { return; }
    zc_void1id(handle->encoder, "setRenderPipelineState:", state);
}

void zc_metal_frame_bind_atlas(void *frame, void *texture) {
    ZcMetalFrameHandle *handle = (ZcMetalFrameHandle *)frame;
    id tex = (id)texture;
    if (!handle || !handle->encoder || !tex) { return; }
    ((void (*)(id, SEL, id, NSUInteger))objc_msgSend)(
        handle->encoder, zc_sel("setFragmentTexture:atIndex:"), tex, 0UL);
}

void zc_metal_frame_draw(void *frame, void *buffer, int64_t offset, int32_t instances) {
    ZcMetalFrameHandle *handle = (ZcMetalFrameHandle *)frame;
    id buf = (id)buffer;
    if (!handle || !handle->encoder || !buf || instances <= 0 || offset < 0) { return; }
    NSUInteger length = zc_uint0(buf, "length");
    if ((NSUInteger)offset > length) { return; }
    ((void (*)(id, SEL, id, NSUInteger, NSUInteger))objc_msgSend)(
        handle->encoder, zc_sel("setVertexBuffer:offset:atIndex:"),
        buf, (NSUInteger)offset, 0UL);
    ((void (*)(id, SEL, NSUInteger, NSUInteger, NSUInteger, NSUInteger))objc_msgSend)(
        handle->encoder, zc_sel("drawPrimitives:vertexStart:vertexCount:instanceCount:"),
        ZC_PRIM_TRIANGLE, 0UL, 6UL, (NSUInteger)instances);
}

int32_t zc_metal_frame_present(void *frame) {
    ZcMetalFrameHandle *handle = (ZcMetalFrameHandle *)frame;
    if (!handle || handle->presented) {
        zc_set_status(-1, "frame_present: invalid or already presented frame");
        return -1;
    }
    void *pool = objc_autoreleasePoolPush();
    handle->presented = ZC_YES;
    if (handle->encoder) {
        zc_void0(handle->encoder, "endEncoding");
    }
    if (!handle->command_buffer) {
        zc_set_status(-1, "frame_present: no command buffer");
        objc_autoreleasePoolPop(pool);
        return -1;
    }
    if (handle->drawable) {
        zc_void1id(handle->command_buffer, "presentDrawable:", handle->drawable);
    }
    zc_void0(handle->command_buffer, "commit");
    zc_void0(handle->command_buffer, "waitUntilCompleted");
    if (zc_uint0(handle->command_buffer, "status") == ZC_CMD_STATUS_ERROR) {
        id error = zc_msg0(handle->command_buffer, "error");
        id message = error ? zc_msg0(error, "localizedDescription") : NULL;
        const char *utf8 = message ? (const char *)zc_ptr0(message, "UTF8String") : "unknown";
        snprintf(zc_metal_error, sizeof(zc_metal_error),
                 "frame_present: command buffer error: %s", utf8 ? utf8 : "unknown");
        zc_metal_status = -1;
        objc_autoreleasePoolPop(pool);
        return -2;
    }
    objc_autoreleasePoolPop(pool);
    return 0;
}

uint32_t zc_metal_target_read_pixel(void *target, int32_t x, int32_t y) {
    id texture = (id)target;
    if (!texture) { return 0; }
    NSUInteger width = zc_uint0(texture, "width");
    NSUInteger height = zc_uint0(texture, "height");
    if (x < 0 || y < 0 || (NSUInteger)x >= width || (NSUInteger)y >= height) {
        return 0;
    }
    uint8_t pixel[4] = { 0, 0, 0, 0 };
    MTLRegion region = { { (NSUInteger)x, (NSUInteger)y, 0 }, { 1, 1, 1 } };
    ((void (*)(id, SEL, void *, NSUInteger, MTLRegion, NSUInteger))objc_msgSend)(
        texture, zc_sel("getBytes:bytesPerRow:fromRegion:mipmapLevel:"),
        pixel, 4UL, region, 0UL);
    return ((uint32_t)pixel[2] << 24) | ((uint32_t)pixel[1] << 16) |
           ((uint32_t)pixel[0] << 8) | (uint32_t)pixel[3];
}

void zc_metal_frame_destroy(void *frame) {
    if (!frame) { return; }
    ZcMetalFrameHandle *handle = (ZcMetalFrameHandle *)frame;
    if (handle->encoder) { objc_release(handle->encoder); }
    if (handle->command_buffer) { objc_release(handle->command_buffer); }
    if (handle->drawable) { objc_release(handle->drawable); }
    if (handle->target_texture) { objc_release(handle->target_texture); }
    free(handle);
}

// ---------------------------------------------------------------------------
// Host measurements, cursor, clipboard and test hooks.

int64_t zc_metal_phys_footprint(void) {
    task_vm_info_data_t info;
    mach_msg_type_number_t count = TASK_VM_INFO_COUNT;
    kern_return_t kr = task_info(mach_task_self(), TASK_VM_INFO,
                                 (task_info_t)&info, &count);
    if (kr != KERN_SUCCESS) { return -1; }
    return (int64_t)info.phys_footprint;
}

static int32_t zc_cursor_kind;

void zc_metal_set_cursor(int32_t kind) {
    if (kind < 0 || kind > 2) { kind = 0; }
    if (kind == zc_cursor_kind) { return; }
    zc_cursor_kind = kind;
    void *pool = objc_autoreleasePoolPush();
    const char *selector = "arrowCursor";
    if (kind == 1) { selector = "IBeamCursor"; }
    else if (kind == 2) { selector = "pointingHandCursor"; }
    id cursor = zc_msg0(zc_cls("NSCursor"), selector);
    if (cursor) { zc_void0(cursor, "set"); }
    objc_autoreleasePoolPop(pool);
}

int32_t zc_metal_cursor_kind(void) { return zc_cursor_kind; }

void zc_metal_pasteboard_set(const uint8_t *data, int64_t length) {
    void *pool = objc_autoreleasePoolPush();
    id pasteboard = zc_msg0(zc_cls("NSPasteboard"), "generalPasteboard");
    zc_void0(pasteboard, "clearContents");
    if (data && length > 0) {
        id text = zc_nsstring_bytes(data, length);
        if (text) {
            id type = zc_nsstring_utf8("public.utf8-plain-text");
            ((BOOL (*)(id, SEL, id, id))objc_msgSend)(
                pasteboard, zc_sel("setString:forType:"), text, type);
            objc_release(text);
        }
    }
    objc_autoreleasePoolPop(pool);
}

int64_t zc_metal_pasteboard_copy(uint8_t *data, int64_t capacity) {
    if (capacity < 0) { return -1; }
    void *pool = objc_autoreleasePoolPush();
    id pasteboard = zc_msg0(zc_cls("NSPasteboard"), "generalPasteboard");
    id type = zc_nsstring_utf8("public.utf8-plain-text");
    id text = zc_msg1(pasteboard, "stringForType:", type);
    id utf8 = text ? ((id (*)(id, SEL, NSUInteger))objc_msgSend)(
        text, zc_sel("dataUsingEncoding:"), ZC_UTF8_ENCODING) : NULL;
    int64_t length = utf8 ? (int64_t)zc_uint0(utf8, "length") : 0;
    if (data && capacity > 0 && length > 0 && utf8) {
        size_t copy_len = (size_t)length;
        if (copy_len > (size_t)capacity) { copy_len = (size_t)capacity; }
        memcpy(data, zc_ptr0(utf8, "bytes"), copy_len);
    }
    objc_autoreleasePoolPop(pool);
    return length;
}

void zc_metal_set_input_state(void *window, int32_t focused, int32_t caret,
                              int32_t x, int32_t y, int32_t width, int32_t height,
                              const uint8_t *text, int64_t length) {
    (void)window;
    if (length < 0 || length > ZC_METAL_TEXT_CAP || (length > 0 && !text)) {
        focused = 0;
    }
    if (!focused) {
        zc_input_focused = ZC_NO;
        zc_replace_string(&zc_input_text, zc_nsstring_utf8(""));
        zc_replace_string(&zc_marked_text, NULL);
        zc_marked_selection = ZC_NSRANGE(0, 0);
        zc_document_caret_utf16 = 0;
        zc_input_caret_rect = ZC_NSRECT(0, 0, 0, 0);
        return;
    }
    id text_string = zc_nsstring_bytes(text, length);
    if (!text_string) { text_string = zc_nsstring_utf8(""); }
    zc_input_focused = ZC_YES;
    zc_replace_string(&zc_input_text, text_string);
    objc_release(text_string);
    zc_document_caret_utf16 = caret < 0 ? 0 : (NSUInteger)caret;
    zc_input_caret_rect = ZC_NSRECT(x, y, width > 0 ? width : 1, height > 0 ? height : 1);
    ZcMetalWindowHandle *handle = (ZcMetalWindowHandle *)window;
    if (handle && handle->view) {
        id context = zc_msg0(handle->view, "inputContext");
        if (context) { zc_void0(context, "invalidateCharacterCoordinates"); }
    }
}

void zc_metal_test_ime(void *window, int32_t kind, const uint8_t *text,
                       int64_t length, int32_t caret) {
    ZcMetalWindowHandle *handle = (ZcMetalWindowHandle *)window;
    if (!handle || !handle->view || length < 0 || length > ZC_METAL_TEXT_CAP ||
        (length > 0 && !text)) { return; }
    void *pool = objc_autoreleasePoolPush();
    id string = zc_nsstring_bytes(text, length);
    if (string) {
        if (kind == 0) {
            ((void (*)(id, SEL, id, NSRange, NSRange))objc_msgSend)(
                handle->view, zc_sel("setMarkedText:selectedRange:replacementRange:"),
                string, ZC_NSRANGE(caret < 0 ? 0 : caret, 0),
                ZC_NSRANGE(ZC_NSNOTFOUND, 0));
        } else if (kind == 1) {
            ((void (*)(id, SEL, id, NSRange))objc_msgSend)(
                handle->view, zc_sel("insertText:replacementRange:"),
                string, ZC_NSRANGE(ZC_NSNOTFOUND, 0));
        } else if (kind == 2) {
            zc_view_do_command(handle->view, zc_sel("doCommandBySelector:"),
                               zc_sel("cancelOperation:"));
        }
        objc_release(string);
    }
    objc_autoreleasePoolPop(pool);
}

static void zc_send_to_view(ZcMetalWindowHandle *handle, const char *selector, id event) {
    if (!handle || !handle->view || !event) { return; }
    zc_void1id(handle->view, selector, event);
}

void zc_metal_test_mouse(void *window, int32_t kind, int32_t x, int32_t y) {
    ZcMetalWindowHandle *handle = (ZcMetalWindowHandle *)window;
    if (!handle || !handle->window || !handle->view) { return; }
    void *pool = objc_autoreleasePoolPush();
    NSPoint view_point = ZC_NSPOINT(x, y);
    NSPoint win_point = ((NSPoint (*)(id, SEL, NSPoint, id))objc_msgSend)(
        handle->view, zc_sel("convertPoint:toView:"), view_point, NULL);
    id process_info = zc_msg0(zc_cls("NSProcessInfo"), "processInfo");
    double timestamp = zc_double0(process_info, "systemUptime");
    NSInteger window_number = zc_int0(handle->window, "windowNumber");
    id move = ((id (*)(id, SEL, NSUInteger, NSPoint, NSUInteger, double,
                       NSInteger, id, NSInteger, NSInteger, float))objc_msgSend)(
        zc_cls("NSEvent"), zc_sel("mouseEventWithType:location:modifierFlags:"
                                  "timestamp:windowNumber:context:eventNumber:"
                                  "clickCount:pressure:"),
        5UL, win_point, 0UL, timestamp, window_number, NULL, 0, 0, 0.0);
    zc_send_to_view(handle, "mouseMoved:", move);
    if (kind == 2 || kind == 3) {
        NSUInteger down_type = (kind == 2) ? 1UL : 3UL;
        NSUInteger up_type = (kind == 2) ? 2UL : 4UL;
        id down = ((id (*)(id, SEL, NSUInteger, NSPoint, NSUInteger, double,
                           NSInteger, id, NSInteger, NSInteger, float))objc_msgSend)(
            zc_cls("NSEvent"), zc_sel("mouseEventWithType:location:modifierFlags:"
                                      "timestamp:windowNumber:context:eventNumber:"
                                      "clickCount:pressure:"),
            down_type, win_point, 0UL, timestamp, window_number, NULL, 0, 1, 1.0);
        id up = ((id (*)(id, SEL, NSUInteger, NSPoint, NSUInteger, double,
                         NSInteger, id, NSInteger, NSInteger, float))objc_msgSend)(
            zc_cls("NSEvent"), zc_sel("mouseEventWithType:location:modifierFlags:"
                                      "timestamp:windowNumber:context:eventNumber:"
                                      "clickCount:pressure:"),
            up_type, win_point, 0UL, timestamp, window_number, NULL, 0, 1, 0.0);
        zc_send_to_view(handle, (kind == 2) ? "mouseDown:" : "rightMouseDown:", down);
        zc_send_to_view(handle, (kind == 2) ? "mouseUp:" : "rightMouseUp:", up);
    }
    objc_autoreleasePoolPop(pool);
}

void zc_metal_test_key(void *window, int32_t keycode, int32_t codepoint, int32_t mods) {
    ZcMetalWindowHandle *handle = (ZcMetalWindowHandle *)window;
    if (!handle || !handle->window || !handle->view) { return; }
    void *pool = objc_autoreleasePoolPush();
    id chars = zc_nsstring_utf8("");
    BOOL owns_chars = ZC_NO;
    if (codepoint >= 32 && codepoint < 0x10000) {
        uint16_t units[1] = { (uint16_t)codepoint };
        id alloc = zc_msg0(zc_cls("NSString"), "alloc");
        chars = ((id (*)(id, SEL, const uint16_t *, NSUInteger))objc_msgSend)(
            alloc, zc_sel("initWithCharacters:length:"), units, 1UL);
        owns_chars = ZC_YES;
    }
    id process_info = zc_msg0(zc_cls("NSProcessInfo"), "processInfo");
    double now = zc_double0(process_info, "systemUptime");
    NSUInteger flags = 0;
    if ((mods & 1) != 0) { flags |= ZC_MOD_SHIFT; }
    if ((mods & 2) != 0) { flags |= ZC_MOD_CONTROL; }
    if ((mods & 4) != 0) { flags |= ZC_MOD_OPTION; }
    if ((mods & 8) != 0) { flags |= ZC_MOD_COMMAND; }
    NSInteger window_number = zc_int0(handle->window, "windowNumber");
    NSPoint win_point = ((NSPoint (*)(id, SEL, NSPoint, id))objc_msgSend)(
        handle->view, zc_sel("convertPoint:toView:"), ZC_NSPOINT(0, 0), NULL);
    id down = ((id (*)(id, SEL, NSUInteger, NSPoint, NSUInteger, double, NSInteger,
                         id, id, id, BOOL, unsigned short))objc_msgSend)(
        zc_cls("NSEvent"), zc_sel("keyEventWithType:location:modifierFlags:"
                                  "timestamp:windowNumber:context:characters:"
                                  "charactersIgnoringModifiers:isARepeat:keyCode:"),
        10UL, win_point, flags, now, window_number, NULL, chars, chars, ZC_NO,
        (unsigned short)keycode);
    id up = ((id (*)(id, SEL, NSUInteger, NSPoint, NSUInteger, double, NSInteger,
                       id, id, id, BOOL, unsigned short))objc_msgSend)(
        zc_cls("NSEvent"), zc_sel("keyEventWithType:location:modifierFlags:"
                                  "timestamp:windowNumber:context:characters:"
                                  "charactersIgnoringModifiers:isARepeat:keyCode:"),
        11UL, win_point, flags, now, window_number, NULL, chars, chars, ZC_NO,
        (unsigned short)keycode);
    zc_send_to_view(handle, "keyDown:", down);
    zc_send_to_view(handle, "keyUp:", up);
    if (owns_chars && chars) { objc_release(chars); }
    objc_autoreleasePoolPop(pool);
}

void zc_metal_test_resize(void *window, int32_t width, int32_t height) {
    ZcMetalWindowHandle *handle = (ZcMetalWindowHandle *)window;
    if (!handle || !handle->window) { return; }
    void *pool = objc_autoreleasePoolPush();
    NSSize size = { (CGFloat)width, (CGFloat)height };
    ((void (*)(id, SEL, NSSize))objc_msgSend)(
        handle->window, zc_sel("setContentSize:"), size);
    zc_void0(handle->window, "displayIfNeeded");
    objc_autoreleasePoolPop(pool);
}

void zc_metal_test_close(void *window) {
    ZcMetalWindowHandle *handle = (ZcMetalWindowHandle *)window;
    if (!handle || !handle->window) { return; }
    zc_void0(handle->window, "close");
}

void zc_metal_test_inject(int32_t kind, int32_t a, int32_t b, int32_t c, int32_t d) {
    zc_push_event(kind, a, b, c, d);
}

void zc_metal_test_miniaturize(void *window, int32_t flag) {
    ZcMetalWindowHandle *handle = (ZcMetalWindowHandle *)window;
    if (!handle || !handle->window) { return; }
    void *pool = objc_autoreleasePoolPush();
    if (flag != 0) {
        zc_void1id(handle->window, "miniaturize:", NULL);
    } else {
        zc_void1id(handle->window, "deminiaturize:", NULL);
    }
    zc_void0(handle->window, "displayIfNeeded");
    objc_autoreleasePoolPop(pool);
}
