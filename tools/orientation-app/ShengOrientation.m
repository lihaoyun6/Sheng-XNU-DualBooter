/* SPDX-License-Identifier: BSD-2-Clause-Patent */
/* Sheng Orientation: read IODeviceTree:/chosen ShengOrient and ShengOrientSeq and show the current tablet orientation. */
#import <Cocoa/Cocoa.h>
#import <IOKit/IOKitLib.h>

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

@interface AppDelegate : NSObject <NSApplicationDelegate>
@property(nonatomic, strong) NSWindow *window;
@property(nonatomic, strong) NSTextField *orientationLabel;
@property(nonatomic, strong) NSTextField *detailLabel;
@property(nonatomic, strong) NSTextField *rawLabel;
@property(nonatomic, strong) NSTextField *hintLabel;
@property(nonatomic, strong) NSTimer *timer;
@property(nonatomic) BOOL hasData;
@property(nonatomic) int lastOrient;
@property(nonatomic) int lastSeq;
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
    self.window = [[NSWindow alloc] initWithContentRect:NSMakeRect(0, 0, 500, 380)
                                              styleMask:(NSWindowStyleMaskTitled | NSWindowStyleMaskClosable |
                                                         NSWindowStyleMaskMiniaturizable)
                                                backing:NSBackingStoreBuffered
                                                  defer:NO];
    self.window.title = @"Sheng Orientation";
    [self.window center];
    NSView *content = self.window.contentView;

    NSTextField *title = [self labelWithFrame:NSMakeRect(20, 310, 460, 34)
                                         font:[NSFont systemFontOfSize:22 weight:NSFontWeightSemibold]
                                        color:NSColor.labelColor];
    title.stringValue = @"平板当前方向";
    [content addSubview:title];

    self.orientationLabel = [self labelWithFrame:NSMakeRect(20, 210, 460, 80)
                                            font:[NSFont monospacedDigitSystemFontOfSize:50 weight:NSFontWeightBold]
                                           color:NSColor.controlAccentColor];
    [content addSubview:self.orientationLabel];

    self.detailLabel = [self labelWithFrame:NSMakeRect(20, 160, 460, 36)
                                       font:[NSFont systemFontOfSize:22 weight:NSFontWeightMedium]
                                      color:NSColor.labelColor];
    [content addSubview:self.detailLabel];

    self.rawLabel = [self labelWithFrame:NSMakeRect(20, 112, 460, 36)
                                    font:[NSFont monospacedSystemFontOfSize:13 weight:NSFontWeightRegular]
                                   color:NSColor.secondaryLabelColor];
    [content addSubview:self.rawLabel];

    self.hintLabel = [self labelWithFrame:NSMakeRect(20, 34, 460, 60)
                                     font:[NSFont systemFontOfSize:12]
                                    color:NSColor.secondaryLabelColor];
    self.hintLabel.maximumNumberOfLines = 3;
    self.hintLabel.lineBreakMode = NSLineBreakByWordWrapping;
    self.hintLabel.stringValue = @"等待 IODeviceTree:/chosen 的 ShengOrient 属性。\n如一直未就绪，请先编译并刷入包含 orient=1 的新 boot 镜像。";
    [content addSubview:self.hintLabel];

    [self update];
    self.timer = [NSTimer scheduledTimerWithTimeInterval:0.2
                                                  target:self
                                                selector:@selector(update)
                                                userInfo:nil
                                                 repeats:YES];
    [NSApp setActivationPolicy:NSApplicationActivationPolicyRegular];
    [NSApp activateIgnoringOtherApps:YES];
    [self.window makeKeyAndOrderFront:nil];
}

- (void)update
{
    int orient = -1;
    int seq = -1;
    const BOOL hasOrient = ReadChosenInt(CFSTR("ShengOrient"), &orient) && orient >= 0 && orient <= 3;
    const BOOL hasSeq = ReadChosenInt(CFSTR("ShengOrientSeq"), &seq);

    if (!hasOrient) {
        self.orientationLabel.stringValue = @"未就绪";
        self.detailLabel.stringValue = @"没有读到内核方向状态";
        self.rawLabel.stringValue = hasSeq ? [NSString stringWithFormat:@"ShengOrientSeq = %d", seq]
                                           : @"IODeviceTree:/chosen: ShengOrient 缺失";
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
    if (!self.hasData || orient != self.lastOrient || seq != self.lastSeq) {
        self.hasData = YES;
        self.lastOrient = orient;
        self.lastSeq = seq;
        self.hintLabel.stringValue = @"读取自 IODeviceTree:/chosen\n0=竖屏  1=横屏(90°)  2=倒置(180°)  3=横屏(270°)";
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
