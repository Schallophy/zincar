// zinui_metal_host.m — minimal Objective-C/AppKit/CAMetalLayer/Metal host boundary
// for experiments/zinui/zinui_metal_app.zcr (the native macOS backend of the
// pure-Zincar Zinui core).
//
// Everything that needs Objective-C dispatch, AppKit window/event objects or
// Metal value structs lives here; nothing else does. UI state, layout,
// draw-list translation, GPU instance/batch encoding, clip/opacity/damage
// decisions, shader sources, pipeline selection and the frame loop all stay
// in Zincar (zinui_metal_app.zcr and the zinui_* modules).
//
// Why these entry points exist (FFI gaps listed in experiments/zinui/README.md):
//   * objc_msgSend / classes / selectors / NSError ** (library compile)
//   * by-value structs: NSRect/NSPoint, MTLClearColor, MTLViewport,
//     MTLScissorRect, MTLRegion
//   * a mutable pixel pointer for readback (getBytes into a local, returned as u32)
//   * a shared callback destination: AppKit event callbacks become a fixed
//     integer event ring (the same shape as the Linux GLFW shim)
//   * a hosted-float-free clear color (packed RGBA8 becomes MTLClearColor)
//
// Handles are retained Objective-C objects bridged to void *; every handle is
// created and owned by this file. Buffers/strings passed in are copied before
// return and never retained. All functions are synchronous.
//
// Build: clang -fobjc-arc -O2 -c experiments/zinui/zinui_metal_host.m -o host.o
// Link:  -framework Foundation -framework Cocoa -framework QuartzCore -framework Metal

#import <Foundation/Foundation.h>
#import <Cocoa/Cocoa.h>
#import <QuartzCore/CAMetalLayer.h>
#import <Metal/Metal.h>
#include <mach/mach.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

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

int64_t zc_metal_last_status(void) {
    return zc_metal_status;
}

const char *zc_metal_last_error(void) {
    return zc_metal_error;
}

// ---------------------------------------------------------------------------
// Host event ring shared with zinui_metal_app.zcr. Kinds match the constants in
// zinui_metal_plan.zcr (they are part of the host/Zincar boundary contract).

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

#define ZC_METAL_EVENT_TEXT_MAX 64
typedef struct {
    int32_t kind;
    int32_t a;
    int32_t b;
    int32_t c;
    int32_t d;
    int32_t len;
    uint8_t text[ZC_METAL_EVENT_TEXT_MAX];
} ZcMetalEvent;

#define ZC_METAL_EVENT_CAP 256
static ZcMetalEvent zc_events[ZC_METAL_EVENT_CAP];
static int32_t zc_ev_head;
static int32_t zc_ev_tail;
static int32_t zc_ev_count;
static int32_t zc_cursor_x;
static int32_t zc_cursor_y;
static uint8_t zc_event_text[ZC_METAL_EVENT_TEXT_MAX];
static int32_t zc_event_text_len;

static void zc_push_event(int32_t kind, int32_t a, int32_t b, int32_t c, int32_t d) {
    if (zc_ev_count >= ZC_METAL_EVENT_CAP) { return; }
    zc_events[zc_ev_tail].kind = kind;
    zc_events[zc_ev_tail].a = a;
    zc_events[zc_ev_tail].b = b;
    zc_events[zc_ev_tail].c = c;
    zc_events[zc_ev_tail].d = d;
    zc_events[zc_ev_tail].len = 0;
    zc_ev_tail = (zc_ev_tail + 1) % ZC_METAL_EVENT_CAP;
    zc_ev_count++;
}

static void zc_push_text_event(int32_t kind, int32_t a, const uint8_t *text, int32_t len) {
    if (zc_ev_count >= ZC_METAL_EVENT_CAP) { return; }
    if (!text || len < 0) { len = 0; }
    if (len > ZC_METAL_EVENT_TEXT_MAX) { len = ZC_METAL_EVENT_TEXT_MAX; }
    zc_events[zc_ev_tail].kind = kind;
    zc_events[zc_ev_tail].a = a;
    zc_events[zc_ev_tail].b = 0;
    zc_events[zc_ev_tail].c = 0;
    zc_events[zc_ev_tail].d = 0;
    zc_events[zc_ev_tail].len = len;
    if (len > 0) { memcpy(zc_events[zc_ev_tail].text, text, (size_t)len); }
    zc_ev_tail = (zc_ev_tail + 1) % ZC_METAL_EVENT_CAP;
    zc_ev_count++;
}

static int32_t zc_round_i32(double v) {
    return (int32_t)llround(v);
}

// ---------------------------------------------------------------------------
// View, window, application objects.

@class ZcMetalView;

@interface ZcMetalWindowHandle : NSObject <NSWindowDelegate>
@property (nonatomic, strong) NSWindow *window;
@property (nonatomic, strong) ZcMetalView *view;
@property (nonatomic, assign) BOOL closed;
@end

@interface ZcMetalView : NSView <NSTextInputClient>
@property (nonatomic, strong) NSTrackingArea *trackingArea;
@property (nonatomic, assign) BOOL hasReportedSize;
@property (nonatomic, assign) int32_t lastWidth;
@property (nonatomic, assign) int32_t lastHeight;
@property (nonatomic, assign) int32_t inputFocused;
@property (nonatomic, assign) NSInteger inputSelLoc;
@property (nonatomic, assign) NSInteger inputSelLen;
@property (nonatomic, assign) NSInteger inputCaret;
@property (nonatomic, assign) int32_t inputX;
@property (nonatomic, assign) int32_t inputY;
@property (nonatomic, assign) int32_t inputW;
@property (nonatomic, assign) int32_t inputH;
@property (nonatomic, assign) int32_t markedLen;
@property (nonatomic, assign) int32_t markedCaret;
@property (nonatomic, assign) NSInteger markedUnitsLen;
@property (nonatomic, assign) NSInteger markedSelLoc;
@property (nonatomic, assign) NSInteger markedSelLen;
@property (nonatomic, assign) NSInteger markedStart;
@property (nonatomic, copy) NSData *markedData;
- (void)updateDrawableSize;
- (void)setInputStateFocused:(int32_t)focused
                   selection:(NSInteger)selLoc
                      length:(NSInteger)selLen
                       caret:(NSInteger)caret
                           x:(int32_t)x
                           y:(int32_t)y
                       width:(int32_t)width
                      height:(int32_t)height;
- (void)clearMarked;
- (void)commitMarked;
@end

@implementation ZcMetalView

- (CALayer *)makeBackingLayer {
    return [CAMetalLayer layer];
}

- (BOOL)isFlipped {
    return YES;
}

- (BOOL)acceptsFirstResponder {
    return YES;
}

- (instancetype)initWithFrame:(NSRect)frame {
    self = [super initWithFrame:frame];
    if (self) {
        _lastWidth = (int32_t)llround(frame.size.width);
        _lastHeight = (int32_t)llround(frame.size.height);
        _hasReportedSize = NO;
        _inputFocused = 0;
        _markedLen = 0;
        _markedData = nil;
    }
    return self;
}

- (void)clearMarked {
    self.markedLen = 0;
    self.markedCaret = 0;
    self.markedStart = 0;
    self.markedUnitsLen = 0;
    self.markedSelLoc = 0;
    self.markedSelLen = 0;
    self.markedData = nil;
}

- (void)commitMarked {
    if (self.markedLen <= 0 || !self.markedData) {
        zc_push_event(ZC_MEV_IME_CANCEL, 0, 0, 0, 0);
        [self clearMarked];
        return;
    }
    const uint8_t *bytes = (const uint8_t *)self.markedData.bytes;
    zc_push_text_event(ZC_MEV_IME_COMMIT, 0, bytes, self.markedLen);
    [self clearMarked];
}

- (void)setInputStateFocused:(int32_t)focused
                   selection:(NSInteger)selLoc
                      length:(NSInteger)selLen
                       caret:(NSInteger)caret
                           x:(int32_t)x
                           y:(int32_t)y
                       width:(int32_t)width
                      height:(int32_t)height {
    self.inputFocused = focused;
    if (focused == 0) { return; }
    self.inputSelLoc = selLoc;
    self.inputSelLen = selLen;
    self.inputCaret = caret;
    self.inputX = x;
    self.inputY = y;
    self.inputW = width;
    self.inputH = height;
}

- (NSString *)plainString:(id)value {
    if (!value) { return @""; }
    if ([value isKindOfClass:[NSAttributedString class]]) {
        return [(NSAttributedString *)value string];
    }
    if ([value isKindOfClass:[NSString class]]) { return (NSString *)value; }
    return @"";
}

- (int32_t)utf8Bytes:(NSString *)string out:(uint8_t *)out capacity:(int32_t)capacity {
    NSData *data = [string dataUsingEncoding:NSUTF8StringEncoding];
    if (!data) { return 0; }
    if (data.length > (NSUInteger)capacity) { return -1; }
    if (data.length > 0) { memcpy(out, data.bytes, data.length); }
    return (int32_t)data.length;
}

- (int32_t)byteOffsetForUTF16:(NSInteger)units inBytes:(const uint8_t *)bytes length:(int32_t)n {
    int32_t pos = 0;
    NSInteger seen = 0;
    while (pos < n && seen < units) {
        uint8_t b = bytes[pos];
        int32_t adv = 1;
        int32_t u = 1;
        if ((b & 0xE0) == 0xC0) { adv = 2; }
        else if ((b & 0xF0) == 0xE0) { adv = 3; }
        else if ((b & 0xF8) == 0xF0) { adv = 4; u = 2; }
        if (pos + adv > n) { break; }
        pos += adv;
        seen += u;
    }
    return pos;
}

- (NSInteger)utf16Length:(const uint8_t *)bytes length:(int32_t)n {
    int32_t pos = 0;
    NSInteger units = 0;
    while (pos < n) {
        uint8_t b = bytes[pos];
        int32_t adv = 1;
        NSInteger u = 1;
        if ((b & 0xE0) == 0xC0) { adv = 2; }
        else if ((b & 0xF0) == 0xE0) { adv = 3; }
        else if ((b & 0xF8) == 0xF0) { adv = 4; u = 2; }
        if (pos + adv > n) { break; }
        pos += adv;
        units += u;
    }
    return units;
}

- (BOOL)hasMarkedText { return self.markedLen > 0; }

- (NSRange)markedRange {
    if (self.markedLen > 0) {
        return NSMakeRange((NSUInteger)self.markedStart, (NSUInteger)self.markedUnitsLen);
    }
    return NSMakeRange(NSNotFound, 0);
}

- (NSRange)selectedRange {
    if (self.markedLen > 0) {
        return NSMakeRange((NSUInteger)(self.markedStart + self.markedSelLoc),
                           (NSUInteger)self.markedSelLen);
    }
    if (self.inputFocused != 0) {
        return NSMakeRange((NSUInteger)self.inputSelLoc, (NSUInteger)self.inputSelLen);
    }
    return NSMakeRange(0, 0);
}

- (NSArray<NSString *> *)validAttributesForMarkedText { return @[]; }

- (NSAttributedString *)attributedSubstringForProposedRange:(NSRange)range
                                                actualRange:(NSRangePointer)actualRange {
    if (actualRange) { *actualRange = range; }
    return [[NSAttributedString alloc] initWithString:@""];
}

- (NSUInteger)characterIndexForPoint:(NSPoint)point {
    (void)point;
    if (self.inputFocused == 0) { return 0; }
    return (NSUInteger)self.inputCaret;
}

- (NSRect)firstRectForCharacterRange:(NSRange)range actualRange:(NSRangePointer)actualRange {
    if (actualRange) { *actualRange = range; }
    if (self.inputFocused == 0 || !self.window) { return NSZeroRect; }
    CGFloat w = self.inputW > 0 ? (CGFloat)self.inputW : 1.0;
    CGFloat h = self.inputH > 0 ? (CGFloat)self.inputH : 9.0;
    NSRect viewRect = NSMakeRect((CGFloat)self.inputX, (CGFloat)self.inputY, w, h);
    NSRect winRect = [self convertRect:viewRect toView:nil];
    return [self.window convertRectToScreen:winRect];
}

- (void)insertText:(id)string replacementRange:(NSRange)replacementRange {
    (void)replacementRange;
    uint8_t bytes[ZC_METAL_EVENT_TEXT_MAX];
    int32_t n = [self utf8Bytes:[self plainString:string] out:bytes capacity:ZC_METAL_EVENT_TEXT_MAX];
    if (n > 0 && n <= ZC_METAL_EVENT_TEXT_MAX) {
        zc_push_text_event(ZC_MEV_IME_COMMIT, 0, bytes, n);
    } else {
        zc_push_event(ZC_MEV_IME_CANCEL, 0, 0, 0, 0);
    }
    [self clearMarked];
}

- (void)setMarkedText:(id)string selectedRange:(NSRange)selectedRange
     replacementRange:(NSRange)replacementRange {
    (void)replacementRange;
    uint8_t bytes[ZC_METAL_EVENT_TEXT_MAX];
    int32_t n = [self utf8Bytes:[self plainString:string] out:bytes capacity:ZC_METAL_EVENT_TEXT_MAX];
    if (n <= 0) {
        [self clearMarked];
        zc_push_event(ZC_MEV_IME_CANCEL, 0, 0, 0, 0);
        return;
    }
    if (self.markedLen == 0) { self.markedStart = self.inputCaret; }
    NSInteger selLoc = (selectedRange.location == NSNotFound) ? 0 : (NSInteger)selectedRange.location;
    if (selLoc < 0) { selLoc = 0; }
    NSInteger selLen = (NSInteger)selectedRange.length;
    if (selLen < 0) { selLen = 0; }
    int32_t caret = [self byteOffsetForUTF16:selLoc inBytes:bytes length:n];
    self.markedLen = n;
    self.markedCaret = caret;
    self.markedData = [NSData dataWithBytes:bytes length:(NSUInteger)n];
    self.markedUnitsLen = [self utf16Length:bytes length:n];
    self.markedSelLoc = selLoc;
    self.markedSelLen = selLen;
    zc_push_text_event(ZC_MEV_IME_PREEDIT, caret, bytes, n);
}

- (void)unmarkText {
    if (self.markedLen > 0) {
        [self commitMarked];
    } else {
        zc_push_event(ZC_MEV_IME_CANCEL, 0, 0, 0, 0);
    }
}

- (void)updateDrawableSize {
    NSWindow *win = self.window;
    if (!win) { return; }
    CAMetalLayer *layer = (CAMetalLayer *)self.layer;
    if (!layer || ![layer isKindOfClass:[CAMetalLayer class]]) { return; }
    CGFloat scale = win.backingScaleFactor;
    if (scale <= 0.0) { scale = 1.0; }
    layer.contentsScale = scale;
    CGSize size = self.bounds.size;
    CGSize drawable = CGSizeMake(round(size.width * scale), round(size.height * scale));
    if (drawable.width < 1.0) { drawable.width = 1.0; }
    if (drawable.height < 1.0) { drawable.height = 1.0; }
    layer.drawableSize = drawable;
}

- (void)updateTrackingAreas {
    [super updateTrackingAreas];
    if (self.trackingArea) {
        [self removeTrackingArea:self.trackingArea];
    }
    NSTrackingAreaOptions options = NSTrackingMouseMoved | NSTrackingMouseEnteredAndExited |
        NSTrackingActiveInKeyWindow | NSTrackingInVisibleRect;
    self.trackingArea = [[NSTrackingArea alloc] initWithRect:NSZeroRect
                                                     options:options
                                                       owner:self
                                                    userInfo:nil];
    [self addTrackingArea:self.trackingArea];
}

- (void)viewDidMoveToWindow {
    [super viewDidMoveToWindow];
    [self updateDrawableSize];
}

- (void)viewDidChangeBackingProperties {
    [super viewDidChangeBackingProperties];
    [self updateDrawableSize];
}

- (void)setFrameSize:(NSSize)newSize {
    [super setFrameSize:newSize];
    [self updateDrawableSize];
    int32_t w = (int32_t)llround(newSize.width);
    int32_t h = (int32_t)llround(newSize.height);
    if (!self.hasReportedSize) {
        self.hasReportedSize = YES;
        self.lastWidth = w;
        self.lastHeight = h;
        return;
    }
    if (w != self.lastWidth || h != self.lastHeight) {
        self.lastWidth = w;
        self.lastHeight = h;
        if (w > 0 && h > 0) {
            zc_push_event(ZC_MEV_RESIZE, w, h, 0, 0);
        }
    }
}

- (NSPoint)viewPointForEvent:(NSEvent *)event {
    return [self convertPoint:event.locationInWindow fromView:nil];
}

- (void)pushMove:(NSEvent *)event {
    NSPoint p = [self viewPointForEvent:event];
    zc_cursor_x = zc_round_i32(p.x);
    zc_cursor_y = zc_round_i32(p.y);
    zc_push_event(ZC_MEV_MOVE, zc_cursor_x, zc_cursor_y, 0, 0);
}

- (void)pushButton:(NSEvent *)event button:(int32_t)button down:(int32_t)down {
    NSPoint p = [self viewPointForEvent:event];
    zc_cursor_x = zc_round_i32(p.x);
    zc_cursor_y = zc_round_i32(p.y);
    zc_push_event(ZC_MEV_BUTTON, button, down, zc_cursor_x, zc_cursor_y);
}

- (int32_t)modsForEvent:(NSEvent *)event {
    NSEventModifierFlags flags = event.modifierFlags;
    int32_t mods = 0;
    if ((flags & NSEventModifierFlagShift) != 0) { mods |= 1; }
    if ((flags & NSEventModifierFlagControl) != 0) { mods |= 2; }
    if ((flags & NSEventModifierFlagOption) != 0) { mods |= 4; }
    if ((flags & NSEventModifierFlagCommand) != 0) { mods |= 8; }
    return mods;
}

- (void)mouseMoved:(NSEvent *)event {
    [self pushMove:event];
}

- (void)mouseDragged:(NSEvent *)event {
    [self pushMove:event];
}

- (void)mouseEntered:(NSEvent *)event {
    [self pushMove:event];
}

- (void)mouseDown:(NSEvent *)event {
    [self pushButton:event button:0 down:1];
}

- (void)mouseUp:(NSEvent *)event {
    [self pushButton:event button:0 down:0];
}

- (void)rightMouseDown:(NSEvent *)event {
    [self pushButton:event button:1 down:1];
}

- (void)rightMouseUp:(NSEvent *)event {
    [self pushButton:event button:1 down:0];
}

- (void)scrollWheel:(NSEvent *)event {
    double dx = 0.0;
    double dy = 0.0;
    if (event.hasPreciseScrollingDeltas) {
        dx = event.scrollingDeltaX;
        dy = event.scrollingDeltaY;
    } else {
        dx = event.deltaX;
        dy = event.deltaY;
    }
    int32_t ix = zc_round_i32(dx);
    int32_t iy = zc_round_i32(dy);
    if (ix != 0 || iy != 0) {
        zc_push_event(ZC_MEV_SCROLL, ix, iy, 0, 0);
    }
}

- (void)keyDown:(NSEvent *)event {
    NSEventModifierFlags flags = event.modifierFlags;
    int32_t mods = [self modsForEvent:event];
    zc_push_event(ZC_MEV_KEY, (int32_t)event.keyCode, 1, mods, 0);
    // Command/Control shortcuts are not text input; AppKit still puts the
    // base character into event.characters for them.
    if ((flags & (NSEventModifierFlagCommand | NSEventModifierFlagControl)) != 0) { return; }
    NSTextInputContext *context = [self inputContext];
    if (context) { [context handleEvent:event]; }
}

- (void)doCommandBySelector:(SEL)selector {
    if (selector == @selector(cancelOperation:)) {
        zc_push_event(ZC_MEV_IME_CANCEL, 0, 0, 0, 0);
        [self clearMarked];
    }
}

- (void)keyUp:(NSEvent *)event {
    int32_t mods = [self modsForEvent:event];
    zc_push_event(ZC_MEV_KEY, (int32_t)event.keyCode, 0, mods, 0);
}

@end

@implementation ZcMetalWindowHandle
- (void)windowWillClose:(NSNotification *)notification {
    (void)notification;
    if (!self.closed) {
        self.closed = YES;
        zc_push_event(ZC_MEV_CLOSE, 0, 0, 0, 0);
    }
}
@end

@interface ZcMetalAppHandle : NSObject
@end
@implementation ZcMetalAppHandle
@end

// ---------------------------------------------------------------------------
// Application and window lifecycle.

void *zc_metal_app_create(void) {
    @autoreleasepool {
        zc_clear_error();
        NSApplication *app = [NSApplication sharedApplication];
        [app setActivationPolicy:NSApplicationActivationPolicyRegular];
        // Minimal application menu so Cmd+Q and the menu bar behave normally.
        NSMenu *bar = [[NSMenu alloc] init];
        NSMenuItem *appItem = [[NSMenuItem alloc] init];
        [bar addItem:appItem];
        NSMenu *appMenu = [[NSMenu alloc] init];
        [appMenu addItemWithTitle:@"Quit" action:@selector(terminate:) keyEquivalent:@"q"];
        [appItem setSubmenu:appMenu];
        [app setMainMenu:bar];
        [app finishLaunching];
        ZcMetalAppHandle *handle = [[ZcMetalAppHandle alloc] init];
        return (void *)CFBridgingRetain(handle);
    }
}

void zc_metal_app_destroy(void *app) {
    if (!app) { return; }
    @autoreleasepool {
        CFRelease(app);
    }
}

void *zc_metal_window_create(void *app, void *device, int32_t width, int32_t height,
                             const char *title) {
    @autoreleasepool {
        zc_clear_error();
        if (width < 1 || height < 1 || width > 16384 || height > 16384) {
            zc_set_status(-1, "window_create: invalid size");
            return NULL;
        }
        id<MTLDevice> dev = (__bridge id<MTLDevice>)device;
        if (!dev) {
            zc_set_status(-1, "window_create: null device");
            return NULL;
        }
        NSWindowStyleMask style = NSWindowStyleMaskTitled | NSWindowStyleMaskClosable |
            NSWindowStyleMaskMiniaturizable | NSWindowStyleMaskResizable;
        NSRect rect = NSMakeRect(0, 0, width, height);
        NSWindow *window = [[NSWindow alloc] initWithContentRect:rect
                                                       styleMask:style
                                                         backing:NSBackingStoreBuffered
                                                           defer:NO];
        if (!window) {
            zc_set_status(-1, "window_create: NSWindow failed");
            return NULL;
        }
        [window setReleasedWhenClosed:NO];
        const char *titleText = title ? title : "Zinui";
        [window setTitle:[NSString stringWithUTF8String:titleText]];
        ZcMetalView *view = [[ZcMetalView alloc] initWithFrame:NSMakeRect(0, 0, width, height)];
        view.wantsLayer = YES;
        [window setContentView:view];
        CAMetalLayer *layer = (CAMetalLayer *)view.layer;
        if (!layer || ![layer isKindOfClass:[CAMetalLayer class]]) {
            zc_set_status(-1, "window_create: content layer is not CAMetalLayer");
            return NULL;
        }
        layer.device = dev;
        layer.pixelFormat = MTLPixelFormatBGRA8Unorm;
        layer.framebufferOnly = YES;
        layer.maximumDrawableCount = 2;
        [window setAcceptsMouseMovedEvents:YES];
        [window makeFirstResponder:view];
        [window setDelegate:nil];
        ZcMetalWindowHandle *handle = [[ZcMetalWindowHandle alloc] init];
        handle.window = window;
        handle.view = view;
        handle.closed = NO;
        window.delegate = handle;
        [window center];
        [window makeKeyAndOrderFront:nil];
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wdeprecated-declarations"
        // Passing YES is still the only way an unbundled command-line app
        // becomes key for keyboard and mouse dispatch on current macOS.
        [NSApp activateIgnoringOtherApps:YES];
#pragma clang diagnostic pop
        [window displayIfNeeded];
        [view updateTrackingAreas];
        [view updateDrawableSize];
        if (app) { (void)(__bridge ZcMetalAppHandle *)app; }
        return (void *)CFBridgingRetain(handle);
    }
}

void zc_metal_window_destroy(void *window) {
    if (!window) { return; }
    @autoreleasepool {
        ZcMetalWindowHandle *handle = (__bridge ZcMetalWindowHandle *)window;
        if (handle.window) {
            handle.window.delegate = nil;
            [handle.window close];
            handle.window = nil;
            handle.view = nil;
        }
        CFRelease(window);
    }
}

int32_t zc_metal_window_width(void *window) {
    ZcMetalWindowHandle *handle = (__bridge ZcMetalWindowHandle *)window;
    if (!handle || !handle.view) { return 0; }
    return (int32_t)llround(handle.view.bounds.size.width);
}

int32_t zc_metal_window_height(void *window) {
    ZcMetalWindowHandle *handle = (__bridge ZcMetalWindowHandle *)window;
    if (!handle || !handle.view) { return 0; }
    return (int32_t)llround(handle.view.bounds.size.height);
}

int32_t zc_metal_window_drawable_width(void *window) {
    ZcMetalWindowHandle *handle = (__bridge ZcMetalWindowHandle *)window;
    if (!handle || !handle.view) { return 0; }
    CAMetalLayer *layer = (CAMetalLayer *)handle.view.layer;
    return (int32_t)llround(layer.drawableSize.width);
}

int32_t zc_metal_window_drawable_height(void *window) {
    ZcMetalWindowHandle *handle = (__bridge ZcMetalWindowHandle *)window;
    if (!handle || !handle.view) { return 0; }
    CAMetalLayer *layer = (CAMetalLayer *)handle.view.layer;
    return (int32_t)llround(layer.drawableSize.height);
}

int32_t zc_metal_window_visible(void *window) {
    ZcMetalWindowHandle *handle = (__bridge ZcMetalWindowHandle *)window;
    if (!handle || !handle.window) { return 0; }
    NSWindow *win = handle.window;
    if (!win.visible || win.miniaturized) { return 0; }
    if ((win.occlusionState & NSWindowOcclusionStateVisible) == 0) { return 0; }
    return 1;
}

int32_t zc_metal_window_should_close(void *window) {
    ZcMetalWindowHandle *handle = (__bridge ZcMetalWindowHandle *)window;
    if (!handle) { return 1; }
    return handle.closed ? 1 : 0;
}

// ---------------------------------------------------------------------------
// Event pump.

void zc_metal_pump_events(void *app) {
    (void)app;
    @autoreleasepool {
        for (;;) {
            NSEvent *event = [NSApp nextEventMatchingMask:NSEventMaskAny
                                                 untilDate:[NSDate distantPast]
                                                    inMode:NSDefaultRunLoopMode
                                                   dequeue:YES];
            if (!event) { break; }
            [NSApp sendEvent:event];
        }
    }
}

void zc_metal_wait_events(void *app) {
    (void)app;
    @autoreleasepool {
        NSEvent *event = [NSApp nextEventMatchingMask:NSEventMaskAny
                                             untilDate:[NSDate distantFuture]
                                                inMode:NSDefaultRunLoopMode
                                               dequeue:YES];
        if (event) { [NSApp sendEvent:event]; }
    }
    zc_metal_pump_events(app);
}

void zc_metal_wait_events_for(void *app, int32_t milliseconds) {
    (void)app;
    if (milliseconds < 0) { milliseconds = 0; }
    @autoreleasepool {
        NSDate *until = [NSDate dateWithTimeIntervalSinceNow:(double)milliseconds / 1000.0];
        NSEvent *event = [NSApp nextEventMatchingMask:NSEventMaskAny
                                             untilDate:until
                                                inMode:NSDefaultRunLoopMode
                                               dequeue:YES];
        if (event) { [NSApp sendEvent:event]; }
    }
    zc_metal_pump_events(app);
}

int32_t zc_metal_next_event(int32_t *kind, int32_t *a, int32_t *b,
                            int32_t *c, int32_t *d) {
    if (zc_ev_count == 0) { return 0; }
    if (kind) { *kind = zc_events[zc_ev_head].kind; }
    if (a) { *a = zc_events[zc_ev_head].a; }
    if (b) { *b = zc_events[zc_ev_head].b; }
    if (c) { *c = zc_events[zc_ev_head].c; }
    if (d) { *d = zc_events[zc_ev_head].d; }
    zc_event_text_len = zc_events[zc_ev_head].len;
    if (zc_event_text_len < 0) { zc_event_text_len = 0; }
    if (zc_event_text_len > ZC_METAL_EVENT_TEXT_MAX) {
        zc_event_text_len = ZC_METAL_EVENT_TEXT_MAX;
    }
    if (zc_event_text_len > 0) {
        memcpy(zc_event_text, zc_events[zc_ev_head].text, (size_t)zc_event_text_len);
    }
    zc_ev_head = (zc_ev_head + 1) % ZC_METAL_EVENT_CAP;
    zc_ev_count--;
    return 1;
}

int32_t zc_metal_event_text_length(void) {
    return zc_event_text_len;
}

int32_t zc_metal_event_text_byte(int32_t index) {
    if (index < 0 || index >= zc_event_text_len) { return -1; }
    return (int32_t)zc_event_text[index];
}

void zc_metal_set_input_state(void *window, int32_t focused, int32_t sel_loc,
                              int32_t sel_len, int32_t caret, int32_t x,
                              int32_t y, int32_t width, int32_t height) {
    @autoreleasepool {
        ZcMetalWindowHandle *handle = (__bridge ZcMetalWindowHandle *)window;
        if (!handle || !handle.view) { return; }
        [handle.view setInputStateFocused:focused
                                selection:(NSInteger)sel_loc
                                   length:(NSInteger)sel_len
                                    caret:(NSInteger)caret
                                        x:x
                                        y:y
                                    width:width
                                   height:height];
    }
}

// ---------------------------------------------------------------------------
// Metal device and objects.

void *zc_metal_device_create(void) {
    @autoreleasepool {
        zc_clear_error();
        id<MTLDevice> device = MTLCreateSystemDefaultDevice();
        if (!device) {
            zc_set_status(-1, "MTLCreateSystemDefaultDevice returned nil");
            return NULL;
        }
        return (void *)CFBridgingRetain(device);
    }
}

void zc_metal_device_destroy(void *device) {
    if (!device) { return; }
    @autoreleasepool {
        CFRelease(device);
    }
}

const char *zc_metal_device_name(void *device) {
    static char name_buffer[256];
    id<MTLDevice> dev = (__bridge id<MTLDevice>)device;
    if (!dev) {
        name_buffer[0] = '\0';
        return name_buffer;
    }
    @autoreleasepool {
        NSString *name = [dev name];
        const char *utf8 = name ? [name UTF8String] : "";
        if (!utf8) { utf8 = ""; }
        snprintf(name_buffer, sizeof(name_buffer), "%s", utf8);
    }
    return name_buffer;
}

void *zc_metal_queue_create(void *device) {
    @autoreleasepool {
        id<MTLDevice> dev = (__bridge id<MTLDevice>)device;
        if (!dev) {
            zc_set_status(-1, "queue_create: null device");
            return NULL;
        }
        id<MTLCommandQueue> queue = [dev newCommandQueue];
        if (!queue) {
            zc_set_status(-1, "newCommandQueue failed");
            return NULL;
        }
        return (void *)CFBridgingRetain(queue);
    }
}

void zc_metal_queue_destroy(void *queue) {
    if (!queue) { return; }
    @autoreleasepool {
        CFRelease(queue);
    }
}

void *zc_metal_library_create(void *device, const char *msl) {
    @autoreleasepool {
        zc_clear_error();
        id<MTLDevice> dev = (__bridge id<MTLDevice>)device;
        if (!dev || !msl) {
            zc_set_status(-1, "library_create: null device or source");
            return NULL;
        }
        NSString *source = [NSString stringWithUTF8String:msl];
        if (!source) {
            zc_set_status(-1, "library_create: source is not UTF-8");
            return NULL;
        }
        NSError *error = nil;
        id<MTLLibrary> library = [dev newLibraryWithSource:source options:nil error:&error];
        if (!library) {
            NSString *message = error ? [error localizedDescription] : @"unknown error";
            char buffer[512];
            snprintf(buffer, sizeof(buffer), "Metal library: %s", [message UTF8String]);
            zc_set_status(-1, buffer);
            return NULL;
        }
        return (void *)CFBridgingRetain(library);
    }
}

void zc_metal_library_destroy(void *library) {
    if (!library) { return; }
    @autoreleasepool {
        CFRelease(library);
    }
}

void *zc_metal_pipeline_create(void *device, void *library, const char *vertex_name,
                               const char *fragment_name, int32_t blend) {
    @autoreleasepool {
        zc_clear_error();
        id<MTLDevice> dev = (__bridge id<MTLDevice>)device;
        id<MTLLibrary> lib = (__bridge id<MTLLibrary>)library;
        if (!dev || !lib || !vertex_name || !fragment_name) {
            zc_set_status(-1, "pipeline_create: null argument");
            return NULL;
        }
        id<MTLFunction> vertex = [lib newFunctionWithName:[NSString stringWithUTF8String:vertex_name]];
        id<MTLFunction> fragment = [lib newFunctionWithName:[NSString stringWithUTF8String:fragment_name]];
        if (!vertex || !fragment) {
            char buffer[256];
            snprintf(buffer, sizeof(buffer), "pipeline_create: missing function %s/%s",
                     vertex_name, fragment_name);
            zc_set_status(-1, buffer);
            return NULL;
        }
        MTLRenderPipelineDescriptor *descriptor = [[MTLRenderPipelineDescriptor alloc] init];
        descriptor.vertexFunction = vertex;
        descriptor.fragmentFunction = fragment;
        descriptor.colorAttachments[0].pixelFormat = MTLPixelFormatBGRA8Unorm;
        if (blend != 0) {
            MTLRenderPipelineColorAttachmentDescriptor *attachment = descriptor.colorAttachments[0];
            attachment.blendingEnabled = YES;
            attachment.rgbBlendOperation = MTLBlendOperationAdd;
            attachment.alphaBlendOperation = MTLBlendOperationAdd;
            attachment.sourceRGBBlendFactor = MTLBlendFactorSourceAlpha;
            attachment.destinationRGBBlendFactor = MTLBlendFactorOneMinusSourceAlpha;
            attachment.sourceAlphaBlendFactor = MTLBlendFactorOne;
            attachment.destinationAlphaBlendFactor = MTLBlendFactorOneMinusSourceAlpha;
        }
        NSError *error = nil;
        id<MTLRenderPipelineState> pipeline =
            [dev newRenderPipelineStateWithDescriptor:descriptor error:&error];
        if (!pipeline) {
            NSString *message = error ? [error localizedDescription] : @"unknown error";
            char buffer[512];
            snprintf(buffer, sizeof(buffer), "Metal pipeline: %s", [message UTF8String]);
            zc_set_status(-1, buffer);
            return NULL;
        }
        return (void *)CFBridgingRetain(pipeline);
    }
}

void zc_metal_pipeline_destroy(void *pipeline) {
    if (!pipeline) { return; }
    @autoreleasepool {
        CFRelease(pipeline);
    }
}

void *zc_metal_texture_create_r8(void *device, int32_t width, int32_t height,
                                 const uint8_t *pixels) {
    @autoreleasepool {
        zc_clear_error();
        id<MTLDevice> dev = (__bridge id<MTLDevice>)device;
        if (!dev || width < 1 || height < 1 || width > 16384 || height > 16384) {
            zc_set_status(-1, "texture_create_r8: invalid argument");
            return NULL;
        }
        MTLTextureDescriptor *descriptor =
            [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatR8Unorm
                                                               width:(NSUInteger)width
                                                              height:(NSUInteger)height
                                                           mipmapped:NO];
        descriptor.usage = MTLTextureUsageShaderRead;
        descriptor.storageMode = MTLStorageModeShared;
        id<MTLTexture> texture = [dev newTextureWithDescriptor:descriptor];
        if (!texture) {
            zc_set_status(-1, "newTextureWithDescriptor failed");
            return NULL;
        }
        if (pixels) {
            [texture replaceRegion:MTLRegionMake2D(0, 0, (NSUInteger)width, (NSUInteger)height)
                       mipmapLevel:0
                         withBytes:pixels
                       bytesPerRow:(NSUInteger)width];
        }
        return (void *)CFBridgingRetain(texture);
    }
}

void zc_metal_texture_destroy(void *texture) {
    if (!texture) { return; }
    @autoreleasepool {
        CFRelease(texture);
    }
}

void *zc_metal_buffer_create(void *device, int64_t capacity) {
    @autoreleasepool {
        zc_clear_error();
        id<MTLDevice> dev = (__bridge id<MTLDevice>)device;
        if (!dev || capacity < 1 || capacity > (int64_t)(1 << 30)) {
            zc_set_status(-1, "buffer_create: invalid capacity");
            return NULL;
        }
        id<MTLBuffer> buffer =
            [dev newBufferWithLength:(NSUInteger)capacity
                             options:MTLResourceStorageModeShared];
        if (!buffer) {
            zc_set_status(-1, "newBufferWithLength failed");
            return NULL;
        }
        return (void *)CFBridgingRetain(buffer);
    }
}

void zc_metal_buffer_destroy(void *buffer) {
    if (!buffer) { return; }
    @autoreleasepool {
        CFRelease(buffer);
    }
}

int32_t zc_metal_buffer_write(void *buffer, int64_t offset, const uint8_t *data,
                              int64_t length) {
    id<MTLBuffer> buf = (__bridge id<MTLBuffer>)buffer;
    if (!buf || offset < 0 || length < 0 || offset > (int64_t)buf.length ||
        length > (int64_t)buf.length - offset) {
        zc_set_status(-1, "buffer_write: out of range");
        return -1;
    }
    if (length > 0) {
        if (!data) {
            zc_set_status(-1, "buffer_write: null data");
            return -1;
        }
        memcpy((uint8_t *)buf.contents + (size_t)offset, data, (size_t)length);
    }
    return 0;
}

void *zc_metal_target_create(void *device, int32_t width, int32_t height) {
    @autoreleasepool {
        zc_clear_error();
        id<MTLDevice> dev = (__bridge id<MTLDevice>)device;
        if (!dev || width < 1 || height < 1 || width > 8192 || height > 8192) {
            zc_set_status(-1, "target_create: invalid argument");
            return NULL;
        }
        MTLTextureDescriptor *descriptor =
            [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatBGRA8Unorm
                                                               width:(NSUInteger)width
                                                              height:(NSUInteger)height
                                                           mipmapped:NO];
        descriptor.usage = MTLTextureUsageRenderTarget | MTLTextureUsageShaderRead;
        descriptor.storageMode = MTLStorageModeShared;
        id<MTLTexture> texture = [dev newTextureWithDescriptor:descriptor];
        if (!texture) {
            zc_set_status(-1, "target texture failed");
            return NULL;
        }
        return (void *)CFBridgingRetain(texture);
    }
}

void zc_metal_target_destroy(void *target) {
    if (!target) { return; }
    @autoreleasepool {
        CFRelease(target);
    }
}

// ---------------------------------------------------------------------------
// Frame object: one command buffer + one render encoder.

@interface ZcMetalFrameHandle : NSObject
@property (nonatomic, strong) id<MTLDevice> device;
@property (nonatomic, strong) id<MTLCommandBuffer> commandBuffer;
@property (nonatomic, strong) id<MTLRenderCommandEncoder> encoder;
@property (nonatomic, strong) id<CAMetalDrawable> drawable;
@property (nonatomic, strong) id<MTLTexture> targetTexture;
@property (nonatomic, strong) NSMutableArray *uploadedTextures;
@property (nonatomic, assign) double scaleX;
@property (nonatomic, assign) double scaleY;
@property (nonatomic, assign) BOOL presented;
@property (nonatomic, assign) BOOL offscreen;
@property (nonatomic, assign) NSUInteger texWidth;
@property (nonatomic, assign) NSUInteger texHeight;
@end

@implementation ZcMetalFrameHandle
@end

void *zc_metal_frame_begin(void *device, void *queue, void *window, void *target,
                           int32_t clear_mode, uint32_t clear_rgba,
                           int32_t logical_w, int32_t logical_h) {
    @autoreleasepool {
        zc_clear_error();
        id<MTLDevice> dev = (__bridge id<MTLDevice>)device;
        id<MTLCommandQueue> cmd_queue = (__bridge id<MTLCommandQueue>)queue;
        if (!dev || !cmd_queue) {
            zc_set_status(-1, "frame_begin: null device or queue");
            return NULL;
        }
        if (logical_w < 1 || logical_h < 1) {
            zc_set_status(-1, "frame_begin: non-positive logical viewport");
            return NULL;
        }
        ZcMetalFrameHandle *frame = [[ZcMetalFrameHandle alloc] init];
        frame.device = dev;
        frame.uploadedTextures = [NSMutableArray array];
        id<MTLTexture> texture = nil;
        if (target) {
            id<MTLTexture> tex = (__bridge id<MTLTexture>)target;
            if (!tex) {
                zc_set_status(-1, "frame_begin: null target");
                return NULL;
            }
            frame.targetTexture = tex;
            frame.offscreen = YES;
            frame.scaleX = (double)tex.width / (double)logical_w;
            frame.scaleY = (double)tex.height / (double)logical_h;
            texture = tex;
        } else {
            ZcMetalWindowHandle *handle = (__bridge ZcMetalWindowHandle *)window;
            if (!handle || !handle.window || !handle.view) {
                zc_set_status(-1, "frame_begin: null window");
                return NULL;
            }
            [handle.view updateDrawableSize];
            CAMetalLayer *layer = (CAMetalLayer *)handle.view.layer;
            id<CAMetalDrawable> drawable = [layer nextDrawable];
            if (!drawable) {
                // No drawable right now (occluded, zero-size, resize in
                // flight): not an error; the caller skips this frame.
                zc_clear_error();
                return NULL;
            }
            frame.drawable = drawable;
            texture = drawable.texture;
            frame.scaleX = (double)texture.width / (double)logical_w;
            frame.scaleY = (double)texture.height / (double)logical_h;
        }
        frame.texWidth = texture.width;
        frame.texHeight = texture.height;
        id<MTLCommandBuffer> command_buffer = [cmd_queue commandBuffer];
        if (!command_buffer) {
            zc_set_status(-1, "frame_begin: commandBuffer nil");
            return NULL;
        }
        frame.commandBuffer = command_buffer;
        MTLRenderPassDescriptor *pass = [MTLRenderPassDescriptor renderPassDescriptor];
        pass.colorAttachments[0].texture = texture;
        pass.colorAttachments[0].loadAction = (clear_mode != 0) ? MTLLoadActionClear : MTLLoadActionLoad;
        pass.colorAttachments[0].storeAction = MTLStoreActionStore;
        pass.colorAttachments[0].clearColor = MTLClearColorMake(
            (double)((clear_rgba >> 24) & 255u) / 255.0,
            (double)((clear_rgba >> 16) & 255u) / 255.0,
            (double)((clear_rgba >> 8) & 255u) / 255.0,
            (double)(clear_rgba & 255u) / 255.0);
        id<MTLRenderCommandEncoder> encoder = [command_buffer renderCommandEncoderWithDescriptor:pass];
        if (!encoder) {
            zc_set_status(-1, "frame_begin: renderCommandEncoder nil");
            return NULL;
        }
        frame.encoder = encoder;
        MTLViewport viewport;
        viewport.originX = 0.0;
        viewport.originY = 0.0;
        viewport.width = (double)frame.texWidth;
        viewport.height = (double)frame.texHeight;
        viewport.znear = 0.0;
        viewport.zfar = 1.0;
        [encoder setViewport:viewport];
        MTLScissorRect full;
        full.x = 0;
        full.y = 0;
        full.width = frame.texWidth;
        full.height = frame.texHeight;
        [encoder setScissorRect:full];
        int32_t viewport_size[2] = {logical_w, logical_h};
        [encoder setVertexBytes:viewport_size length:sizeof(viewport_size) atIndex:1];
        return (void *)CFBridgingRetain(frame);
    }
}

void zc_metal_frame_set_scissor(void *frame, int32_t x, int32_t y, int32_t w, int32_t h) {
    @autoreleasepool {
        ZcMetalFrameHandle *handle = (__bridge ZcMetalFrameHandle *)frame;
        if (!handle || !handle.encoder) { return; }
        int64_t x0 = llround((double)x * handle.scaleX);
        int64_t y0 = llround((double)y * handle.scaleY);
        int64_t x1 = llround((double)(x + w) * handle.scaleX);
        int64_t y1 = llround((double)(y + h) * handle.scaleY);
        int64_t max_w = (int64_t)handle.texWidth;
        int64_t max_h = (int64_t)handle.texHeight;
        if (x0 < 0) { x0 = 0; }
        if (y0 < 0) { y0 = 0; }
        if (x1 > max_w) { x1 = max_w; }
        if (y1 > max_h) { y1 = max_h; }
        if (x1 <= x0 || y1 <= y0) { return; }
        MTLScissorRect rect;
        rect.x = (NSUInteger)x0;
        rect.y = (NSUInteger)y0;
        rect.width = (NSUInteger)(x1 - x0);
        rect.height = (NSUInteger)(y1 - y0);
        [handle.encoder setScissorRect:rect];
    }
}

void zc_metal_frame_bind_pipeline(void *frame, void *pipeline) {
    @autoreleasepool {
        ZcMetalFrameHandle *handle = (__bridge ZcMetalFrameHandle *)frame;
        id<MTLRenderPipelineState> state = (__bridge id<MTLRenderPipelineState>)pipeline;
        if (!handle || !handle.encoder || !state) { return; }
        [handle.encoder setRenderPipelineState:state];
    }
}

void zc_metal_frame_bind_atlas(void *frame, void *texture) {
    @autoreleasepool {
        ZcMetalFrameHandle *handle = (__bridge ZcMetalFrameHandle *)frame;
        id<MTLTexture> tex = (__bridge id<MTLTexture>)texture;
        if (!handle || !handle.encoder || !tex) { return; }
        [handle.encoder setFragmentTexture:tex atIndex:0];
    }
}

int32_t zc_metal_frame_bind_image_rgba8(void *frame, int32_t width, int32_t height,
                                        const uint8_t *pixels) {
    @autoreleasepool {
        ZcMetalFrameHandle *handle = (__bridge ZcMetalFrameHandle *)frame;
        if (!handle || !handle.encoder || !handle.device ||
            width < 1 || height < 1 || width > 16384 || height > 16384 || !pixels) {
            zc_set_status(-1, "frame_bind_image: invalid argument");
            return -1;
        }
        MTLTextureDescriptor *descriptor =
            [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatRGBA8Unorm
                                                               width:(NSUInteger)width
                                                              height:(NSUInteger)height
                                                           mipmapped:NO];
        descriptor.usage = MTLTextureUsageShaderRead;
        descriptor.storageMode = MTLStorageModeShared;
        id<MTLTexture> texture = [handle.device newTextureWithDescriptor:descriptor];
        if (!texture) {
            zc_set_status(-1, "frame_bind_image: newTextureWithDescriptor failed");
            return -1;
        }
        [texture replaceRegion:MTLRegionMake2D(0, 0, (NSUInteger)width, (NSUInteger)height)
                   mipmapLevel:0
                     withBytes:pixels
                   bytesPerRow:(NSUInteger)width * 4];
        if (!handle.uploadedTextures) {
            handle.uploadedTextures = [NSMutableArray array];
        }
        [handle.uploadedTextures addObject:texture];
        [handle.encoder setFragmentTexture:texture atIndex:0];
        return 0;
    }
}

void zc_metal_frame_draw(void *frame, void *buffer, int64_t offset, int32_t instances) {
    @autoreleasepool {
        ZcMetalFrameHandle *handle = (__bridge ZcMetalFrameHandle *)frame;
        id<MTLBuffer> buf = (__bridge id<MTLBuffer>)buffer;
        if (!handle || !handle.encoder || !buf || instances <= 0 || offset < 0) { return; }
        if ((int64_t)buf.length < offset) { return; }
        [handle.encoder setVertexBuffer:buf offset:(NSUInteger)offset atIndex:0];
        [handle.encoder drawPrimitives:MTLPrimitiveTypeTriangle
                           vertexStart:0
                           vertexCount:6
                         instanceCount:(NSUInteger)instances];
    }
}

int32_t zc_metal_frame_present(void *frame) {
    @autoreleasepool {
        ZcMetalFrameHandle *handle = (__bridge ZcMetalFrameHandle *)frame;
        if (!handle || handle.presented) {
            zc_set_status(-1, "frame_present: invalid or already presented frame");
            return -1;
        }
        handle.presented = YES;
        id<MTLRenderCommandEncoder> encoder = handle.encoder;
        handle.encoder = nil;
        if (encoder) {
            [encoder endEncoding];
        }
        id<MTLCommandBuffer> command_buffer = handle.commandBuffer;
        if (!command_buffer) {
            zc_set_status(-1, "frame_present: no command buffer");
            return -1;
        }
        if (handle.drawable) {
            [command_buffer presentDrawable:handle.drawable];
        }
        [command_buffer commit];
        [command_buffer waitUntilCompleted];
        if (command_buffer.status == MTLCommandBufferStatusError) {
            NSError *error = command_buffer.error;
            char buffer[512];
            snprintf(buffer, sizeof(buffer), "frame_present: command buffer error: %s",
                     error ? [[error localizedDescription] UTF8String] : "unknown");
            zc_set_status(-1, buffer);
            return -2;
        }
        return 0;
    }
}

// Read one pixel from an offscreen target after its frame has been presented
// (waitUntilCompleted already ran, and the target uses shared storage).
// Returns packed 0xRRGGBBAA to match zinui_draw; out-of-range reads return 0.
uint32_t zc_metal_target_read_pixel(void *target, int32_t x, int32_t y) {
    @autoreleasepool {
        id<MTLTexture> texture = (__bridge id<MTLTexture>)target;
        if (!texture) { return 0; }
        if (x < 0 || y < 0 || (NSUInteger)x >= texture.width || (NSUInteger)y >= texture.height) {
            return 0;
        }
        uint8_t pixel[4] = {0, 0, 0, 0};
        [texture getBytes:pixel
              bytesPerRow:4
               fromRegion:MTLRegionMake2D((NSUInteger)x, (NSUInteger)y, 1, 1)
              mipmapLevel:0];
        // Target texture is BGRA8Unorm; return packed 0xRRGGBBAA to match zinui_draw.
        return ((uint32_t)pixel[2] << 24) | ((uint32_t)pixel[1] << 16) |
               ((uint32_t)pixel[0] << 8) | (uint32_t)pixel[3];
    }
}

void zc_metal_frame_destroy(void *frame) {
    if (!frame) { return; }
    @autoreleasepool {
        CFRelease(frame);
    }
}

// ---------------------------------------------------------------------------
// Host measurements and test hooks.

int64_t zc_metal_phys_footprint(void) {
    task_vm_info_data_t info;
    mach_msg_type_number_t count = TASK_VM_INFO_COUNT;
    kern_return_t kr = task_info(mach_task_self(), TASK_VM_INFO, (task_info_t)&info, &count);
    if (kr != KERN_SUCCESS) { return -1; }
    return (int64_t)info.phys_footprint;
}

// Cursor shapes (0 arrow, 1 I-beam, 2 pointing hand). The UI policy lives in
// Zincar; this only applies the requested system cursor.
static int32_t zc_cursor_kind;

void zc_metal_set_cursor(int32_t kind) {
    if (kind < 0 || kind > 2) { kind = 0; }
    if (kind == zc_cursor_kind) { return; }
    zc_cursor_kind = kind;
    @autoreleasepool {
        NSCursor *cursor = [NSCursor arrowCursor];
        if (kind == 1) { cursor = [NSCursor IBeamCursor]; }
        else if (kind == 2) { cursor = [NSCursor pointingHandCursor]; }
        [cursor set];
    }
}

int32_t zc_metal_cursor_kind(void) {
    return zc_cursor_kind;
}

// General pasteboard text. The setter takes explicit bytes because the ABI has
// no way to pass a Zincar byte slice as a NUL-terminated string; the getter
// returns a shim-owned UTF-8 buffer valid until the next call.
static char *zc_clipboard_buffer;
static size_t zc_clipboard_capacity;

void zc_metal_pasteboard_set(const uint8_t *data, int64_t length) {
    @autoreleasepool {
        NSPasteboard *pasteboard = [NSPasteboard generalPasteboard];
        [pasteboard clearContents];
        if (!data || length <= 0) { return; }
        NSString *text = [[NSString alloc] initWithBytes:data
                                                  length:(NSUInteger)length
                                                encoding:NSUTF8StringEncoding];
        if (text) {
            [pasteboard setString:text forType:NSPasteboardTypeString];
        }
    }
}

const char *zc_metal_pasteboard_text(void) {
    @autoreleasepool {
        NSPasteboard *pasteboard = [NSPasteboard generalPasteboard];
        NSString *text = [pasteboard stringForType:NSPasteboardTypeString];
        const char *utf8 = text ? [text UTF8String] : "";
        if (!utf8) { utf8 = ""; }
        size_t length = strlen(utf8);
        if (length + 1 > zc_clipboard_capacity) {
            char *next = (char *)realloc(zc_clipboard_buffer, length + 1);
            if (!next) {
                if (zc_clipboard_buffer) { zc_clipboard_buffer[0] = '\0'; return zc_clipboard_buffer; }
                return "";
            }
            zc_clipboard_buffer = next;
            zc_clipboard_capacity = length + 1;
        }
        memcpy(zc_clipboard_buffer, utf8, length + 1);
        return zc_clipboard_buffer;
    }
}

// Test-only hooks. They exercise the real AppKit dispatch path (post event,
// then the Zincar loop pumps and translates) or push directly into the same
// event ring for event kinds that AppKit cannot easily synthesize.
void zc_metal_test_mouse(void *window, int32_t kind, int32_t x, int32_t y) {
    @autoreleasepool {
        ZcMetalWindowHandle *handle = (__bridge ZcMetalWindowHandle *)window;
        if (!handle || !handle.window || !handle.view) { return; }
        NSWindow *win = handle.window;
        NSPoint view_point = NSMakePoint((CGFloat)x, (CGFloat)y);
        NSPoint win_point = [handle.view convertPoint:view_point toView:nil];
        NSTimeInterval now = [[NSProcessInfo processInfo] systemUptime];
        NSEvent *move = [NSEvent mouseEventWithType:NSEventTypeMouseMoved
                                           location:win_point
                                      modifierFlags:0
                                          timestamp:now
                                       windowNumber:win.windowNumber
                                            context:nil
                                        eventNumber:0
                                         clickCount:0
                                           pressure:0.0];
        if (move) { [NSApp postEvent:move atStart:NO]; }
        if (kind == 2 || kind == 3) {
            NSEventType down_type = (kind == 2) ? NSEventTypeLeftMouseDown : NSEventTypeRightMouseDown;
            NSEventType up_type = (kind == 2) ? NSEventTypeLeftMouseUp : NSEventTypeRightMouseUp;
            NSEvent *down = [NSEvent mouseEventWithType:down_type
                                               location:win_point
                                          modifierFlags:0
                                              timestamp:now
                                           windowNumber:win.windowNumber
                                                context:nil
                                            eventNumber:0
                                             clickCount:1
                                               pressure:1.0];
            NSEvent *up = [NSEvent mouseEventWithType:up_type
                                             location:win_point
                                        modifierFlags:0
                                            timestamp:now
                                         windowNumber:win.windowNumber
                                              context:nil
                                          eventNumber:0
                                           clickCount:1
                                             pressure:0.0];
            if (down) { [NSApp postEvent:down atStart:NO]; }
            if (up) { [NSApp postEvent:up atStart:NO]; }
        }
    }
}

void zc_metal_test_key(void *window, int32_t keycode, int32_t codepoint, int32_t mods) {
    @autoreleasepool {
        ZcMetalWindowHandle *handle = (__bridge ZcMetalWindowHandle *)window;
        if (!handle || !handle.window || !handle.view) { return; }
        NSWindow *win = handle.window;
        NSString *chars = @"";
        if (codepoint >= 32 && codepoint < 0x10000) {
            UniChar u = (UniChar)codepoint;
            chars = [NSString stringWithCharacters:&u length:1];
        }
        NSPoint view_point = NSMakePoint(0.0, 0.0);
        NSPoint win_point = [handle.view convertPoint:view_point toView:nil];
        NSTimeInterval now = [[NSProcessInfo processInfo] systemUptime];
        NSEventModifierFlags flags = 0;
        if ((mods & 1) != 0) { flags |= NSEventModifierFlagShift; }
        if ((mods & 2) != 0) { flags |= NSEventModifierFlagControl; }
        if ((mods & 4) != 0) { flags |= NSEventModifierFlagOption; }
        if ((mods & 8) != 0) { flags |= NSEventModifierFlagCommand; }
        NSEvent *down = [NSEvent keyEventWithType:NSEventTypeKeyDown
                                         location:win_point
                                    modifierFlags:flags
                                        timestamp:now
                                     windowNumber:win.windowNumber
                                          context:nil
                                       characters:chars
                     charactersIgnoringModifiers:chars
                                         isARepeat:NO
                                           keyCode:(unsigned short)keycode];
        NSEvent *up = [NSEvent keyEventWithType:NSEventTypeKeyUp
                                       location:win_point
                                  modifierFlags:flags
                                      timestamp:now
                                   windowNumber:win.windowNumber
                                        context:nil
                                     characters:chars
                   charactersIgnoringModifiers:chars
                                       isARepeat:NO
                                         keyCode:(unsigned short)keycode];
        if (down) { [NSApp postEvent:down atStart:NO]; }
        if (up) { [NSApp postEvent:up atStart:NO]; }
    }
}

void zc_metal_test_ime(void *window, int32_t kind, const char *text,
                       int64_t length, int32_t caret) {
    @autoreleasepool {
        ZcMetalWindowHandle *handle = (__bridge ZcMetalWindowHandle *)window;
        if (!handle || !handle.view) { return; }
        id<NSTextInputClient> client = (id<NSTextInputClient>)handle.view;
        if (length < 0) { length = 0; }
        if (!text) { length = 0; }
        NSString *string = (length > 0)
            ? [[NSString alloc] initWithBytes:text length:(NSUInteger)length encoding:NSUTF8StringEncoding]
            : @"";
        if (!string) { string = @""; }
        if (kind == 0) {
            [client setMarkedText:string
                   selectedRange:NSMakeRange((NSUInteger)caret, 0)
                replacementRange:NSMakeRange(0, 0)];
        } else if (kind == 1) {
            [client insertText:string replacementRange:NSMakeRange(0, 0)];
        } else if (kind == 2) {
            [client doCommandBySelector:@selector(cancelOperation:)];
        }
    }
}

int32_t zc_metal_test_first_rect(void *window) {
    @autoreleasepool {
        ZcMetalWindowHandle *handle = (__bridge ZcMetalWindowHandle *)window;
        if (!handle || !handle.view) { return 0; }
        id<NSTextInputClient> client = (id<NSTextInputClient>)handle.view;
        NSRect rect = [client firstRectForCharacterRange:NSMakeRange(0, 0) actualRange:NULL];
        if (rect.size.width >= 1.0 && rect.size.height >= 1.0) { return 1; }
        return 0;
    }
}

void zc_metal_test_resize(void *window, int32_t width, int32_t height) {
    @autoreleasepool {
        ZcMetalWindowHandle *handle = (__bridge ZcMetalWindowHandle *)window;
        if (!handle || !handle.window) { return; }
        [handle.window setContentSize:NSMakeSize((CGFloat)width, (CGFloat)height)];
        [handle.window displayIfNeeded];
    }
}

void zc_metal_test_close(void *window) {
    @autoreleasepool {
        ZcMetalWindowHandle *handle = (__bridge ZcMetalWindowHandle *)window;
        if (!handle || !handle.window) { return; }
        [handle.window close];
    }
}

void zc_metal_test_miniaturize(void *window, int32_t flag) {
    @autoreleasepool {
        ZcMetalWindowHandle *handle = (__bridge ZcMetalWindowHandle *)window;
        if (!handle || !handle.window) { return; }
        if (flag != 0) {
            [handle.window miniaturize:nil];
        } else {
            [handle.window deminiaturize:nil];
        }
    }
}

void zc_metal_test_inject(int32_t kind, int32_t a, int32_t b, int32_t c, int32_t d) {
    zc_push_event(kind, a, b, c, d);
}
