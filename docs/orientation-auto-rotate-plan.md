# 自动识别方向旋转（Auto-Rotation）调研与实现规划

- 日期：2026-12-25（2026-12-27 更新实现进展）
- 设备：Xiaomi Pad 6S Pro（`sheng` / SM8550），macOS 27.3（26C5035r）
- 状态：**内核方向基础设施、方向读取/旋屏代理 app、GopFramebuffer 软件旋转能力声明已实现；等待用户重编刷入新 boot 后复测显示/触控；锁屏/外接屏/常驻 daemon 等尚未实现**
- 参考项目：[GuangYiDing/OPPO-Pad-Mini-macOS-Release](https://github.com/GuangYiDing/OPPO-Pad-Mini-macOS-Release)

## 1. 结论

当前已具备自动识别屏幕方向的完整链路，测试阶段由桌面 `Sheng Orientation.app` 临时充当方向代理：

- 平板本体 IMU 已通过 ADSP SNS 订阅并发布 `ShengOrient` / `ShengOrientSeq` 到 `IODeviceTree:/chosen`。
- 测试 app 轮询该属性并调用 SkyLight `SLSSetDisplayRotation` 旋转内置屏，已验证 `NativeLegacyDisplay` 正常响应四向旋转并保持 HiDPI 模式。
- 触控 digitizer 已发布正确的 `displayUUID` 且与内屏 `IOMFBUUID` 一致，按 OPPO 同版本实现经验由 WindowServer 原生随屏旋转；需实触确认。
- 尚未完成：常驻 LaunchAgent/daemon、锁屏/登录界面处理、外接屏保护、旋转锁定 UI、音量键方向适配等。

可以实现，推荐参考 OPPO 项目做成：

```text
ADSP SSC (SNS_CLIENT_SVC) -> 内核订阅 accel/device_orient
  -> 内核方向状态机（去抖/回差/放平保持/晃动拒绝）
  -> IORegistry 发布 ShengOrient / ShengOrientSeq + 属性变更通知
  -> 用户态守护进程调用 SLSSetDisplayRotation 旋转内屏
  -> 触控 HID 层按旋转角度变换坐标
```

## 1.1 2026-12-27 实现进展（内核方向基础设施）

已通过主仓库补丁 `patches/fix-orientation-sns/unixnu-sheng-orientation-sns.patch` 和应用工具 `tools/apply_fix_orientation_sns_patches.py` 落地：

- `ShengOrientCore.h` / `ShengOrient.c`：复用 QRTR QMI `SNS_CLIENT_SVC`，查询并订阅 `device_orient`（on-change）与 `accel`（10 Hz）；实现整数版 IEEE-754 转换、`device_orient` 到 macOS 方向码映射、四向去抖/回差/放平保持/晃动拒绝状态机。
- `ShengQrtr.c`：service hook 改为多路分发（ALS 与方向模块共用），在 `als=2` 或 `orient=1` 时启动 TFTP/FastRPC 依赖。
- `ShengOrientRegistry.cpp`：通过 `IODeviceTree:/chosen` 发布 `ShengOrient`（0..3 对应 0/90/180/270°）与 `ShengOrientSeq`。
- `board.toml` 的 macOS payload kernel_args 由补丁工具注入 `orient=1`。
- 宿主测试：`python3 scripts/check-orient-host.py` 通过（265 checks），覆盖状态机、编解码、SUID 查询、订阅与发布序列。
- 方向读取 app：源码在 `tools/orientation-app/ShengOrientation.m`，构建脚本 `tools/build_orientation_app.py`，已编译并部署到平板 `/Users/unixnu/Desktop/Sheng Orientation.app`，读取 `/chosen` 属性显示当前角度、姿态和序号。

启动参数：`orient=0|1|2`（0 关闭，1 自动，2 仅 accel）；`orient-source=0..2`；`orient-swap-lr=0|1`；`orient-invert-ud=0|1`；`orient-dwell-ms=N`。

尚未完成：触控实触验收、锁屏/登录方向对齐、外接屏保护、常驻 LaunchAgent/daemon、旋转锁定 UI、音量键方向适配，以及真机 IMU 轴向校准。

## 1.2 2026-12-27 旋屏代理 app 进展

- `tools/orientation-app/ShengOrientation.m` 已从“只读显示”扩展为临时旋屏代理：
  - 轮询 `IODeviceTree:/chosen` 的 `ShengOrient` / `ShengOrientSeq`；
  - 通过 `dlopen("/System/Library/PrivateFrameworks/SkyLight.framework/SkyLight")` 获取并调用 `SLSSetDisplayRotation(builtinDisplayID, orient * 90)`；
  - 只操作内置屏，外接屏不跟随；
  - 自动旋屏开关默认开启，可关闭后仅显示姿态。
- 真机验证：
  - `SLSSetDisplayRotation` 在 macOS 27.3 / `NativeLegacyDisplay` 上四向调用均返回 `kCGErrorSuccess`；
  - 旋转后逻辑分辨率自动在 `1524x1016` 与 `1016x1524` 间切换，像素模式保持 `3048x2032 @ 120Hz`、2x backing，无需手动恢复 HiDPI；
  - app 启动后按 `ShengOrient=3` 自动旋到 270°，手动改回 0° 后 2 秒内自动重新同步。
- 触控配对检查：`NativeHidInput` 的 `displayUUID`、`kUSBContainerID` 与内屏 `IOMFBUUID` 一致（`0EE807E9-2A7F-5F83-83ED-041BA0984A6F`）；当前未在 kernel 内做额外坐标变换，按 WindowServer 原生旋转方式工作，待实触确认。
- 构建：`python3 tools/build_orientation_app.py`，产物已部署到平板 `/Users/unixnu/Desktop/Sheng Orientation.app`；测试后已退出 app 并将显示恢复 0°。

## 1.3 2026-12-27 真机旋屏问题与修复（待重编内核验证）

首次上机测试发现：`SLSSetDisplayRotation` 虽返回成功，但非 0° 旋转后显示变成开机 logo/进度条并闪烁。原因与修复：

- 当前 `NativeLegacyDisplay` 没有硬件旋转/翻转引擎，但此前未向 WindowServer 声明这一点，也未保留 `IOMFBDisableFlip=true`。
- WindowServer 因此尝试硬件旋转路径，旋转后提交的尺寸/变换请求被 `NativeLegacyDisplay` 的 swap 校验拒绝，面板回退显示启动帧缓冲（boot logo + 进度条）。
- 修复：在主仓库新增 `patches/fix-display-rotation/gopframebuffer-macos-rotation.patch` 与 `tools/apply_fix_display_rotation_patches.py`，并在 `patch_unixnu_sheng.py` 中自动应用到 `UniXNU/drivers/GopFramebuffer/NativeLegacyDisplay.cpp`：
  - 发布 `IOMFBSupportsRotation = false`、`SupportsRotation = false`、`IOMFBDisableFlip = true`；
  - 不再在单层/回退路径移除 `IOMFBDisableFlip`；
  - 让 WindowServer 在合成器里软件旋转，保持原生 3048x2032 全帧扫描输出。
- 测试 app 新增“方向校正偏移 0/90/180/270°”下拉框（写入 `NSUserDefaults`），用于新内核生效后校准 sheng 横屏原生面板与姿态码的 90° 偏移；当前默认仍为 0°，待实机确认后固化。
- 仅加能力属性后真机仍失败：旋转后 direct scanout 停止，帧落到 copy/boot 路径，画面黑屏并闪启动 logo。进一步对照 OPPO 发现还缺：
  - `QuartzCore IOMFBDisplay::use_assembly_surface()` fixup：`dyld_shared_cache_arm64e.03,5de5d24,09030037,18000014`，强制旋转/缩放时由 GPU assembly 生成与物理输出 1:1 的整帧表面供 direct scanout；
  - `IOMFBNumLayers` 增加 `FullFrameRequired = 1`，要求全帧单层提交。
- 以上两项已加入 `tools/apply_fix_display_rotation_patches.py`：同时应用 GopFramebuffer 补丁并把 fixup 注入 macOS `board.toml` 的 `text_fixups`。
- 触控旋转仍计划依赖 WindowServer 依据配对 `displayUUID` 原生旋转；需新内核+app 复测四向触摸。
- 注意：现有已刷入的 boot 不包含最新 fixup（`5de5d24`）与 `FullFrameRequired`，需重新运行 `/Users/apple/Desktop/编译双启动镜像.command` 编译并刷入新 boot 后再测试旋屏。

## 1.4 2026-12-27 旋屏显示形状与竖屏性能修复（待重编验证）

真机旋屏可用后复测发现：

- **方向偏移**：sheng 为原生横屏面板（3048×2032），oppo/OPPO 姿态码相对竖屏面板；app 默认“方向校正偏移”改为 **90°**（可在下拉框继续校正）。
- **竖屏 C 形黑边 + 横屏灵动岛胶囊 + 竖屏卡顿**：设备 ADT 实际为 `artwork-device-subtype=1986`（Eraserhead_1986）、`partially-occluded-display=1`、`has-round-cornered-mac-display=1`。CoreUI 为该 subtype 生成包含 part=9（Dynamic Island）的显示形状，SLCADisplay 的 `safe_aperture_rect` 在竖屏产生 letterbox：
  - 画面上/下和靠近摄像头长边出现 C 形黑边；
  - 旋转后 swap 不再是 native full-frame，落到 copy 路径（`direct scanout flips` 不增长、`copy` 增长），导致竖屏拖窗口明显掉帧；
  - 横屏显示灵动岛胶囊、竖屏消失，菜单栏样式割裂。
- 修复：在 `tools/apply_fix_display_rotation_patches.py` 中新增：
  - CoreUI fixups：`dyld_shared_cache_arm64e.03,6fcd28c,3f270071,3f230071`、`dyld_shared_cache_arm64e.03,6fcd7b4,400900b4,4a000014`（抑制 part=9 Dynamic Island）；
  - `adt.product.u32`：`artwork-device-subtype=1986`、`partially-occluded-display=0`、`has-round-cornered-mac-display=1`；
  - 与 `5de5d24`、GopFramebuffer 能力属性一起在重编时生效。
- 预期：只保留 4 个连续圆角，无 safe aperture letterbox/灵动岛；旋转后恢复 full-frame direct scanout，竖屏不再走 CPU copy，黑边和掉帧一并消除。
- 注意：需再次运行 `/Users/apple/Desktop/编译双启动镜像.command` 编译并刷入新 boot 后验证。

## 2. OPPO 项目的实现方式（参考）

OPPO Pad Mini 使用 ADSP SSC 6 轴 IMU（`icm456xx`），整体分三层：

### 2.1 内核传感器层

- 通过 ADSP FastRPC / QRTR / QMI `SNS_CLIENT_SVC (400)` 订阅 `accel` 和 `device_orient`。
- 方向判断状态机在 `Opd2515OrientProto.h`：
  - 使用加速度模长判断是否接近 1g；
  - 平板放平/接近平放时保持上一次方向；
  - 稳定停留约 350ms 才提交新方向；
  - 45° 附近用回差避免来回翻转；
  - 拒绝剧烈晃动、失重；
  - `device_orient` 优先，无效时回退到 `accel`；
  - `swapLr` / `invertUd` 处理 Android CCW 与 macOS CW 的轴向映射。
- 相关文件：
  - `board/opd2515/package/Opd2515Sensors.cpp`
  - `board/opd2515/package/Opd2515OrientProto.h`
  - `tests/orient_host_test.cpp`

### 2.2 内核向用户态发布方向

- 在控制 HID 设备上发布 IORegistry 属性：
  - `Opd2515Orient`：0..3，对应 0°/90°/180°/270°
  - `Opd2515OrientSeq`：变化序号
- 每次变化调用 `messageClients(kIOMessageServicePropertyChange)`。
- 位置：`Opd2515TouchHid.cpp` 的 `publishOrientProps()`、`opd2515_sensors_set_orient_cb()`。

### 2.3 用户态旋转显示

- `OPDTouchControl` 监听 `Opd2515OrientSeq` 变化，调用：
  - `dlopen("/System/Library/PrivateFrameworks/SkyLight.framework/SkyLight", RTLD_NOW)`
  - `dlsym(..., "SLSSetDisplayRotation")`
  - `SLSSetDisplayRotation(displayID, deg)`
- 同时处理：
  - HiDPI 缩放保持；
  - 旋转锁定/自动旋转开关；
  - 锁屏/登录界面方向对齐（`OPDUnlock` / `opd-unlockd`）；
  - 外接显示器不跟随内屏旋转；
  - 触控坐标与手势方向随显示旋转；
  - 音量键方向随旋转切换。
- 相关文件：
  - `tools/tablet/OPDTouchControl/OPDHidBridge.mm`
  - `tools/tablet/OPDUnlock/Plugin/OPDUnlockMechanism.mm`
  - `tools/tablet/opd-display-rotate.m`

## 3. 当前 `sheng` 设备/代码现状

### 3.1 没有可用的陀螺仪/加速度计驱动

设备上只读检查结果：

- `hidutil list` 只有：
  - Apple Internal Keyboard / Trackpad
  - Xiaomi Keyboard（I2C）
  - `ShengAlsHidService`（环境光 ALS，Vendor Page）
  - 离线 HID 调试设备
- `IOHIDEventService` 中没有 Accelerometer / Gyroscope / IMU。
- 设备树没有传感器/IMU 节点；I2C 设备只有键盘盖、触控板和 ALS。
- 当前没有 `motiond` / CoreMotion 方向事件。
- `UniXNU-sheng` 源码注释也记录了：`The tablet accelerometer is not available`（当前 bring-up 未驱动）。

### 3.2 但 ADSP SNS 基础设施已经存在且 ALS 已验证可用

`UniXNU-sheng/package/` 已有：

- `QcomQrtr.c` / `ShengQrtr.c`
- `QcomFastrpcProto.h` / `ShengFastRpc.cpp`
- `QcomQshAls.h` / `QcomQshPb.h`
- `ShengAls.c`
- `ShengAlsHidService.cpp`
- `ShengSensorsVfs.h`
- `ShengSensorsRegistryData.h`

设备上 `sysctl kern.unixnu_als_diag` 显示 ALS SNS 客户端已工作（`m=2 st=6`），说明：

> 到 ADSP 的 QRTR/QMI `SNS_CLIENT_SVC` 通道已经打通，不需要从零实现 ADSP SNS 基础。

### 3.3 本机传感器注册表已包含 IMU / device_orient 配置

`ShengSensorsRegistryData.h` 由 Xiaomi Pad 6S Pro（`sheng`）Android 传感器配置生成，可检索到：

- `sm8550_icm4x6xx_0` / `icm4x6xx_0_platform`
- `qmc6308`（磁力计）
- `sns_device_orient` / `device_orient`
- `accel` / `gyro` 校准与窗口参数

也就是说平板本体的 IMU 硬件/配置在 Android 侧存在，当前 macOS 只是尚未通过 SNS 订阅。

### 3.4 WN8030 键盘盖加速度计现状

`KeyboardProbe.cpp` / `Wn8030.c`：

- 已解析 `Wn8030Accel` 帧；
- 保存最近采样到 `native_keyboard_accel[0..3]`：
  - x/y/z：1/256 g，平板坐标轴；
  - `[3]`：采样计数；
- `BootLog.c` 只是在日志里输出 `acc=%d,%d,%d/%d`；
- 没有发布给 HID / CoreMotion，也没有参与方向判断；
- 仅键盘盖连接时有数据，且只有加速度计、没有陀螺仪。

可作为原型/fallback，不适合作为最终主方案。

### 3.5 显示与触控现状

- 内屏原生：3048×2032，横屏，`NativeLegacyDisplay` / `IOMobileFramebufferLegacy`。
- OPPO 面板：1680×2520 竖屏；旋转映射、HiDPI 缩放常量不能直接照搬。
- `TouchProbe.cpp` 目前没有旋转处理；旋转显示后必须检查并很可能要按旋转角变换触控坐标/手势方向。
- 键盘盖触控板是相对坐标，通常不受屏幕旋转影响。
- 设备上有外接 DP 能力；自动旋转必须确保只旋转内屏，不能带动外接屏。
- SkyLight 的 `SLSSetDisplayRotation` 运行时可用性、以及自定义 `NativeLegacyDisplay` 是否接受旋转，需要在实现阶段验证。

### 3.6 用户态程序部署方式

仓库已有 Data addon / 用户态打包机制：

- 参考 `UniXNU-sheng/scripts/build-wifi-userspace.py`：
  - 二进制放 `/private/var/ngpu/bin/`；
  - LaunchDaemon plist 放 `Library/LaunchDaemons/`；
  - 由 `board.toml` 的 runtime/tools 机制打进 Data addon；
  - 需 ad-hoc codesign。
- 旋转守护进程可以走同一套方式；但需要注意：
  - 调用 `SLSSetDisplayRotation` 可能需要运行在有 WindowServer 的用户 GUI 会话；
  - 如果 root LaunchDaemon 不行，应改为用户 LaunchAgent，或由 root daemon 引导到用户域。

## 4. 推荐实现方案

### Phase 0：只读诊断

1. 复用现有 SNS_CLIENT_SVC 客户端：
   - 查询 `device_orient` SUID；
   - 查询 `accel` SUID；
   - 订阅并打印原始方向/加速度样本；
   - 在设备上倾斜四个方向，确认轴方向、符号、是否持续上报。
2. 在设备用户态临时测试：
   - 确认 `SLSSetDisplayRotation` 是否能成功旋转 `NativeLegacyDisplay`；
   - 观察旋转后触控是否自动对齐，还是需要在触控 HID 层补偿；
   - 观察 HiDPI 缩放是否保留。

### Phase 1：内核方向模块

- 建议新增/扩展内核模块（例如基于 `ShengAls.c` 抽出多传感器 SNS 客户端，或新增 `ShengOrient.c` 共用 QRTR 连接）。
- 注意：当前 `ShengAls.c` 的 `sheng_qrtr_set_service_hook()` 是单回调，不能简单再注册一个独立 hook；需要共用一个 SNS 客户端/多 slot 结构。
- 订阅 `device_orient`（优先）和 `accel`（回退）。
- 移植 OPPO 的方向滤波状态机（放平保持、350ms 停留、45° 回差、晃动/失重拒绝）。
- 增加 boot-arg 开关（例如 `orient=0|1|2`）方便关闭/调试。
- 发布 IORegistry 属性（例如 `ShengOrient` / `ShengOrientSeq`）并发送属性变更通知。

### Phase 2：用户态旋转守护进程

- 小型 daemon/agent：
  - 监听 `ShengOrientSeq`；
  - 调用 `SLSSetDisplayRotation`；
  - 保持 HiDPI 缩放；
  - 只操作内置显示，外接屏不动。
- 安装到 Data addon（参考 WiFi supplicant 的打包与 LaunchDaemon 方式）。
- 先实现“解锁后桌面自动旋转”，锁屏/登录窗口方向对齐可后置。

### Phase 3：触控与输入适配

- 在触控 HID 层根据当前旋转角变换 x/y 坐标以及必要的边缘手势方向。
- 验证四向（0/90/180/270）触摸位置正确。
- 可选：音量键方向随旋转交换（参考 OPPO `dynamicVolumeKeys`）。

#### 音量键随旋屏方向适配分析（仅分析，尚未实现）

目标行为：例如在标准横屏方向（摄像头在顶部）下，物理音量 `+` 执行音量 `-`，物理音量 `-` 执行音量 `+`；其他方向保持不变。

当前音量键链路：

- `package/ButtonProbe.cpp` 从 PMIC 读取电源键和音量键，输出 mask：
  - `kReportPower = 1 << 1`
  - `kReportVolumeUp = 1 << 2`
  - `kReportVolumeDown = 1 << 3`
- `buttonsThread()` 将 mask 交给 sink；`drivers/ShengHidInput/NativeHidInput.cpp` 的 `buttonsAction()` 写入 HID report 2。
- `IOHIDEventDriver` 将 report 2 的对应位解释为 Consumer Volume Increment / Volume Decrement，驱动系统音量。
- 平台睡眠唤醒检查（`ButtonProbe.cpp` 的 `sheng_buttons_sleep_check()`）只认电源键，音量键不参与唤醒；交换音量键不影响睡眠/唤醒。

可在 `ButtonProbe.cpp` 把 mask 交给 sink 之前交换 `kReportVolumeUp` / `kReportVolumeDown` 两个 bit；电源键 bit 和其他报告不变。交换与 HID 描述符、音频 HAL、用户态音量控制无关。

当前缺口：

- 本仓库还没有运行期屏幕方向状态；`docs/orientation-auto-rotate-plan.md` 中的自动旋转仍处于规划阶段。
- `LegacyDisplayProbe.cpp` 的 `/chosen/display-rotation` 只是启动时从 `PE_Video.v_rotate` 写入的静态值，而且当前路径要求 `!video.v_rotate`，基本恒为 0，不能随旋屏更新。
- `NativeLegacyDisplay.cpp` 也没有运行期旋转接口；需要先确认 `SLSSetDisplayRotation` 在自定义 framebuffer 上是否生效。

因此，现阶段单独改音量键只能做固定方向交换，不能自动随旋屏方向变化。可行方案：

- 方案 A（推荐，与自动旋屏共用状态）：方向模块维护共享方向值（0..3）或发布 `ShengOrient` 属性；`ButtonProbe.cpp` 在 `buttonsThread()` 写 sink 前调用纯映射函数，仅在“标准横屏（摄像头在顶部）”对应的方向值交换两个音量 bit，其余三个方向原样返回。方向变化不需要唤醒按键线程，下一次按键状态变化读取最新值即可。
- 方案 B（用户态旋转工具配合）：若旋转由用户态调用 `SLSSetDisplayRotation` 完成，可增加 root-only sysctl（如 `kern.unixnu_orient`，沿用 `BootDiagExport.c` 的 sysctl 方式），旋屏工具每次旋转后写入当前方向，`ButtonProbe.cpp` 读取该变量进行交换；不需要重启。
- 方案 C（临时固定交换）：若当前只需要“标准横屏（摄像头在顶部）”固定交换，可用 boot 参数/固定配置直接交换；无法随旋屏自动切换。

注意点：

- 只交换 `kReportVolumeUp` / `kReportVolumeDown`，不要动 `kReportPower`；按键释放时 mask 回 0，交换后仍为 0。
- 需校准“标准横屏（摄像头在顶部）”对应的方向编码（传感器轴向、显示旋转角、`device_orient` 编码不一定一致）。
- 若按住音量键期间方向变化，可考虑在按下时锁存映射；简单实现可按当前方向实时映射。
- 建议把方向与 mask 的映射做成纯函数/头文件并加宿主测试，覆盖四个方向、交换保持电源位不变。

### Phase 4：完整性与 Fallback

- 睡眠/唤醒后恢复传感器订阅和当前方向。
- 外接 DP 显示器保护。
- 若 ADSP `device_orient` 不可用：
  - 用 `accel` 做重力方向判断；
  - 最终 fallback 可用 WN8030 盖板加速度计，但仅限连接键盘盖时。

## 5. 主要风险与待验证项

1. `device_orient` / `accel` 在本机 ADSP 上是否能查到 SUID 并持续上报。
   - 现有 ALS 已证明 SNS 通道可用，但注册表中传感器是否被 `ShengSensorsVfs` 完整提供需实测。
2. `SLSSetDisplayRotation` 在 26C5035r 上运行期是否可调用。
   - OPPO 同系统版本使用该接口；但我们的自定义 `NativeLegacyDisplay` 是否响应需要实测。
   - 如不生效，可能需要扩展 `LegacyDisplayProbe.cpp` 的旋转支持，或采用其他 WindowServer 私有接口。
3. 触控坐标是否由 SkyLight 自动旋转。
   - 当前 `TouchProbe.cpp` 无旋转代码，不能假设自动变换；大概率需要在触控 HID 层实现。
4. IMU 轴向/标定与面板坐标系。
   - 需要确认 `icm4x6xx` 在平板上的安装方向，确定 `swapLr` / `invertUd` 和 0/90/180/270 对应关系。
5. 用户态 daemon 运行会话权限。
   - 能否从 LaunchDaemon 调用 SkyLight，还是必须放进 Aqua 用户会话 LaunchAgent。
6. 锁屏/登录窗口、外接屏、HiDPI 缩放。
   - 可以按简单版本先只处理登录后内屏，再逐步补全。

## 6. 关键参考文件

### 当前仓库 / UniXNU-sheng

- `/Users/apple/Developer/UniXNU-sheng/package/ShengAls.c`
- `/Users/apple/Developer/UniXNU-sheng/package/QcomQshAls.h`
- `/Users/apple/Developer/UniXNU-sheng/package/QcomQshPb.h`
- `/Users/apple/Developer/UniXNU-sheng/package/ShengQrtr.c`
- `/Users/apple/Developer/UniXNU-sheng/package/ShengSensorsRegistryData.h`
- `/Users/apple/Developer/UniXNU-sheng/package/KeyboardProbe.cpp`
- `/Users/apple/Developer/UniXNU-sheng/package/BootLog.c`
- `/Users/apple/Developer/UniXNU-sheng/package/TouchProbe.cpp`
- `/Users/apple/Developer/UniXNU-sheng/package/LegacyDisplayProbe.cpp`
- `/Users/apple/Developer/UniXNU-sheng/scripts/build-wifi-userspace.py`

### OPPO-Pad-Mini-macOS-Release

- `board/opd2515/package/Opd2515Sensors.cpp`
- `board/opd2515/package/Opd2515OrientProto.h`
- `board/opd2515/package/Opd2515TouchHid.cpp`
- `tools/tablet/OPDTouchControl/OPDHidBridge.mm`
- `tools/tablet/OPDUnlock/Plugin/OPDUnlockMechanism.mm`
- `tools/tablet/opd-display-rotate.m`
- `tests/orient_host_test.cpp`
