/* SPDX-License-Identifier: BSD-2-Clause-Patent */
/* Sheng Orientation: read IODeviceTree:/chosen ShengOrient/ShengOrientSeq, show the tablet posture,
 * and rotate the built-in display as a temporary auto-rotation agent via SkyLight SLSSetDisplayRotation. */
#import <Cocoa/Cocoa.h>
#import <CoreGraphics/CoreGraphics.h>
#import <IOKit/IOKitLib.h>
#include <dlfcn.h>
#include <math.h>

typedef CGError (*SLSSetDisplayRotationFn)(CGDirectDisplayID display, uint32_t rotation);

static BOOL ReadChosenInt(CFStringRef key, int *outValue)
{
    io_registry_entry_t chosen = IORegistryEntryFromPath(kIOMainPortDefault, "IODeviceTree:/chosen");
    if (!chosen) return NO;
    CFTypeRef value = IORegistryEntryCreateCFProperty(chosen, key, kCFAllocatorDefault, 0);
    IOObjectRelease(chosen);
    if (!value) return NO;
    BOOL ok = NO;
    if (CFGetTypeID(value) == CFNumberGetTypeID()) {
        int number = 0;
        ok = CFNumberGetValue((CFNumberRef)value, kCFNumberIntType, &number) ? YES : NO;
        if (ok && outValue) *outValue = number;
    }
    CFRelease(value);
    return ok;
}

static CGDirectDisplayID BuiltinDisplayID(void)
{
    CGDirectDisplayID ids[16] = {0};
    uint32_t count = 0;
    if (CGGetOnlineDisplayList(16, ids, &count) == kCGErrorSuccess) {
        for (uint32_t i = 0; i < count; ++i) {
            if (CGDisplayIsBuiltin(ids[i])) return ids[i];
        }
    }
    return CGMainDisplayID();
}

static int NormalizeRotationDeg(double angle)
{
    int deg = (int)llround(angle);
    deg = ((deg % 360) + 360) % 360;
    return ((deg + 45) / 90 % 4) * 90;
}

static int CurrentDisplayRotationDeg(void)
{
    return NormalizeRotationDeg(CGDisplayRotation(BuiltinDisplayID()));
}

static int SetBuiltinDisplayRotationDeg(int targetDeg)
{
    static SLSSetDisplayRotationFn fn;
    static BOOL loaded;
    if (!loaded) {
        loaded = YES;
        void *handle = dlopen("/System/Library/PrivateFrameworks/SkyLight.framework/SkyLight", RTLD_NOW);
        if (handle) fn = (SLSSetDisplayRotationFn)dlsym(handle, "SLSSetDisplayRotation");
    }
    if (!fn) return -1;
    CGError err = fn(BuiltinDisplayID(), (uint32_t)targetDeg);
    return err == kCGErrorSuccess ? 0 : (int)err;
}

@interface AppDelegate : NSObject <NSApplicationDelegate>
@property(nonatomic, strong) NSWindow *window;
@property(nonatomic, strong) NSTextField *orientationLabel;
@property(nonatomic, strong) NSTextField *detailLabel;
@property(nonatomic, strong) NSTextField *rawLabel;
@property(nonatomic, strong) NSTextField *displayLabel;
@property(nonatomic, strong) NSTextField *hintLabel;
@property(nonatomic, strong) NSButton *autoRotateCheckbox;
@property(nonatomic, strong) NSPopUpButton *offsetPopup;
@property(nonatomic, strong) NSTimer *timer;
@property(nonatomic) BOOL hasData;
@property(nonatomic) BOOL autoRotate;
@property(nonatomic) int lastOrient;
@property(nonatomic) int lastSeq;
@property(nonatomic) int lastRequestedDeg;
@property(nonatomic) NSTimeInterval lastRotateRequest;
@property(nonatomic) int rotationOffsetDeg;
@end

@implementation AppDelegate

- (NSTextField *)labelWithFrame:(NSRect)frame font:(NSFont *)font color:(NSColor *)color
{
    NSTextField *label = [[NSTextField alloc] initWithFrame:frame];
    label.editable = NO;
    label.selectable = YES;
    label.bordered = NO;
    label.drawsBackground = NO;
    label.alignment = NSTextAlignmentCenter;
    label.font = font;
    label.textColor = color;
    label.stringValue = @"";
    return label;
}

- (void)applicationDidFinishLaunching:(NSNotification *)notification
{
    (void)notification;
    self.autoRotate = YES;
    self.lastRequestedDeg = -1;
    NSUserDefaults *defaults = [NSUserDefaults standardUserDefaults];
    NSInteger savedOffset = [defaults objectForKey:@"ShengOrientOffsetDeg"]
        ? [defaults integerForKey:@"ShengOrientOffsetDeg"] : 90;
    if (savedOffset < 0 || savedOffset >= 360 || (savedOffset % 90) != 0) savedOffset = 90;
    self.rotationOffsetDeg = (int)savedOffset;
    self.window = [[NSWindow alloc] initWithContentRect:NSMakeRect(0, 0, 500, 460)
                                              styleMask:(NSWindowStyleMaskTitled | NSWindowStyleMaskClosable |
                                                         NSWindowStyleMaskMiniaturizable)
                                                backing:NSBackingStoreBuffered
                                                  defer:NO];
    self.window.title = @"Sheng Orientation";
    [self.window center];
    NSView *content = self.window.contentView;

    NSTextField *title = [self labelWithFrame:NSMakeRect(20, 408, 460, 34)
                                         font:[NSFont systemFontOfSize:22 weight:NSFontWeightSemibold]
                                        color:NSColor.labelColor];
    title.stringValue = @"平板当前方向";
    [content addSubview:title];

    self.orientationLabel = [self labelWithFrame:NSMakeRect(20, 312, 460, 80)
                                            font:[NSFont monospacedDigitSystemFontOfSize:50 weight:NSFontWeightBold]
                                           color:NSColor.controlAccentColor];
    [content addSubview:self.orientationLabel];

    self.detailLabel = [self labelWithFrame:NSMakeRect(20, 272, 460, 34)
                                       font:[NSFont systemFontOfSize:22 weight:NSFontWeightMedium]
                                      color:NSColor.labelColor];
    [content addSubview:self.detailLabel];

    self.rawLabel = [self labelWithFrame:NSMakeRect(20, 238, 460, 28)
                                    font:[NSFont monospacedSystemFontOfSize:13 weight:NSFontWeightRegular]
                                   color:NSColor.secondaryLabelColor];
    [content addSubview:self.rawLabel];

    self.autoRotateCheckbox = [NSButton checkboxWithTitle:@"自动旋屏（由内核方向驱动内屏）"
                                                   target:self
                                                   action:@selector(autoRotateChanged:)];
    self.autoRotateCheckbox.frame = NSMakeRect(100, 198, 300, 28);
    self.autoRotateCheckbox.state = NSControlStateValueOn;
    [content addSubview:self.autoRotateCheckbox];

    self.displayLabel = [self labelWithFrame:NSMakeRect(20, 162, 460, 28)
                                        font:[NSFont systemFontOfSize:13 weight:NSFontWeightMedium]
                                       color:NSColor.secondaryLabelColor];
    [content addSubview:self.displayLabel];

    NSTextField *offsetLabel = [self labelWithFrame:NSMakeRect(130, 126, 150, 24)
                                              font:[NSFont systemFontOfSize:12]
                                             color:NSColor.secondaryLabelColor];
    offsetLabel.alignment = NSTextAlignmentRight;
    offsetLabel.stringValue = @"方向校正偏移";
    [content addSubview:offsetLabel];

    self.offsetPopup = [[NSPopUpButton alloc] initWithFrame:NSMakeRect(292, 122, 90, 28) pullsDown:NO];
    [self.offsetPopup addItemsWithTitles:@[@"0°", @"90°", @"180°", @"270°"]];
    [self.offsetPopup selectItemAtIndex:self.rotationOffsetDeg / 90];
    self.offsetPopup.target = self;
    self.offsetPopup.action = @selector(offsetChanged:);
    [content addSubview:self.offsetPopup];

    self.hintLabel = [self labelWithFrame:NSMakeRect(20, 24, 460, 90)
                                     font:[NSFont systemFontOfSize:12]
                                    color:NSColor.secondaryLabelColor];
    self.hintLabel.maximumNumberOfLines = 5;
    self.hintLabel.lineBreakMode = NSLineBreakByWordWrapping;
    self.hintLabel.stringValue = @"等待 IODeviceTree:/chosen 的 ShengOrient 属性。\n平放时内核会保持上一方向，拿起或倾斜后才会出现方向数据。\nsheng 横屏原生面板默认已加 90° 偏移，可在此继续校正。";
    [content addSubview:self.hintLabel];

    self.timer = [NSTimer scheduledTimerWithTimeInterval:0.2
                                                  target:self
                                                selector:@selector(update)
                                                userInfo:nil
                                                 repeats:YES];
    [NSApp setActivationPolicy:NSApplicationActivationPolicyRegular];
    [NSApp activateIgnoringOtherApps:YES];
    [self.window makeKeyAndOrderFront:nil];
    [self update];
}

- (void)autoRotateChanged:(NSButton *)sender
{
    self.autoRotate = sender.state == NSControlStateValueOn;
    self.lastRequestedDeg = -1;
    [self update];
}

- (void)offsetChanged:(NSPopUpButton *)sender
{
    self.rotationOffsetDeg = (int)sender.indexOfSelectedItem * 90;
    [[NSUserDefaults standardUserDefaults] setInteger:self.rotationOffsetDeg forKey:@"ShengOrientOffsetDeg"];
    self.lastRequestedDeg = -1;
    [self update];
}

- (void)syncAutoRotationTo:(int)targetDeg
{
    const int currentDeg = CurrentDisplayRotationDeg();
    if (currentDeg == targetDeg) {
        self.displayLabel.stringValue = [NSString stringWithFormat:@"内屏旋转：%d°（已同步）", currentDeg];
        return;
    }
    const NSTimeInterval now = [NSDate timeIntervalSinceReferenceDate];
    if (targetDeg == self.lastRequestedDeg && now - self.lastRotateRequest < 2.0) {
        self.displayLabel.stringValue = [NSString stringWithFormat:@"内屏旋转：%d°（正在切换，目标 %d°）",
                                                                   currentDeg, targetDeg];
        return;
    }
    self.lastRequestedDeg = targetDeg;
    self.lastRotateRequest = now;
    const int rc = SetBuiltinDisplayRotationDeg(targetDeg);
    if (rc == 0) {
        self.displayLabel.stringValue = [NSString stringWithFormat:@"内屏旋转：%d°（自动旋屏已同步）",
                                                                   CurrentDisplayRotationDeg()];
    } else if (rc < 0) {
        self.displayLabel.stringValue = @"内屏旋转失败：SLSSetDisplayRotation 不可用";
    } else {
        self.displayLabel.stringValue = [NSString stringWithFormat:@"内屏旋转失败（CGError %d）", rc];
    }
}

- (void)update
{
    int orient = -1;
    int seq = -1;
    const BOOL hasOrient = ReadChosenInt(CFSTR("ShengOrient"), &orient) && orient >= 0 && orient <= 3;
    const BOOL hasSeq = ReadChosenInt(CFSTR("ShengOrientSeq"), &seq);

    if (!hasOrient) {
        self.orientationLabel.stringValue = @"等待姿态";
        self.detailLabel.stringValue = @"没有读到内核方向状态";
        self.rawLabel.stringValue = hasSeq ? [NSString stringWithFormat:@"ShengOrientSeq = %d", seq]
                                           : @"IODeviceTree:/chosen: ShengOrient 缺失";
        self.displayLabel.stringValue = [NSString stringWithFormat:@"内屏旋转：%d°（%@）",
                                                                   CurrentDisplayRotationDeg(),
                                                                   self.autoRotate ? @"等待方向" : @"自动旋屏已关闭"];
        return;
    }

    static NSString *const posture[] = {
        @"竖屏（顶部朝上）",
        @"横屏（旋转 90°）",
        @"竖屏倒置（旋转 180°）",
        @"横屏（旋转 270°）"
    };
    self.orientationLabel.stringValue = [NSString stringWithFormat:@"%d°", orient * 90];
    self.detailLabel.stringValue = posture[orient];
    self.rawLabel.stringValue = [NSString stringWithFormat:@"ShengOrient = %d   ShengOrientSeq = %d",
                                                           orient, hasSeq ? seq : -1];
    if (self.autoRotate) {
        [self syncAutoRotationTo:(orient * 90 + self.rotationOffsetDeg) % 360];
    } else {
        self.displayLabel.stringValue = [NSString stringWithFormat:@"内屏旋转：%d°（自动旋屏已关闭）",
                                                                   CurrentDisplayRotationDeg()];
    }
    if (!self.hasData || orient != self.lastOrient || seq != self.lastSeq) {
        self.hasData = YES;
        self.lastOrient = orient;
        self.lastSeq = seq;
        self.hintLabel.stringValue = @"读取自 IODeviceTree:/chosen\n0=竖屏  1=横屏(90°)  2=倒置(180°)  3=横屏(270°)\n自动旋屏仅调整内屏，外接屏暂不跟随；姿态不对时可用上方偏移校正。";
    }
}

- (void)applicationWillTerminate:(NSNotification *)notification
{
    (void)notification;
    [self.timer invalidate];
}

- (BOOL)applicationShouldTerminateAfterLastWindowClosed:(NSApplication *)sender
{
    (void)sender;
    return YES;
}

@end

int main(int argc, const char *argv[])
{
    @autoreleasepool {
        (void)argc;
        (void)argv;
        NSApplication *app = [NSApplication sharedApplication];
        AppDelegate *delegate = [[AppDelegate alloc] init];
        app.delegate = delegate;
        NSMenu *menubar = [[NSMenu alloc] init];
        NSMenuItem *appItem = [[NSMenuItem alloc] init];
        [menubar addItem:appItem];
        NSMenu *appMenu = [[NSMenu alloc] init];
        [appMenu addItemWithTitle:@"退出 Sheng Orientation" action:@selector(terminate:) keyEquivalent:@"q"];
        appItem.submenu = appMenu;
        app.mainMenu = menubar;
        [app run];
        (void)delegate;
    }
    return 0;
}
