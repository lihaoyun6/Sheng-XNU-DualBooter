# 自动识别方向旋转（Auto-Rotation）调研与实现规划

- 日期：2026-12-25
- 设备：Xiaomi Pad 6S Pro（`sheng` / SM8550），macOS 27.3（26C5035r）
- 状态：**仅分析与规划，尚未实现，也未修改任何源码/设备配置**
- 参考项目：[GuangYiDing/OPPO-Pad-Mini-macOS-Release](https://github.com/GuangYiDing/OPPO-Pad-Mini-macOS-Release)

## 1. 结论

当前系统不能自动识别屏幕方向：

- 平板本体的 IMU（ICM4x6xx）尚未被 macOS 内核通过 ADSP SNS 订阅，因此 `IORegistry` / IOHID / CoreMotion 里没有加速度计、陀螺仪或方向设备。
- 键盘保护盖 WN8030 带三轴加速度计，`KeyboardProbe.cpp` 已能解析并记录最近采样，但尚未用于方向判断，也没有发布给 macOS。
- 显示侧需要用户态调用 SkyLight 私有 API `SLSSetDisplayRotation` 旋转内屏；还需要同步处理触控坐标、缩放、外接屏保护等。

可以实现，推荐参考 OPPO 项目做成：

```text
ADSP SSC (SNS_CLIENT_SVC) -> 内核订阅 accel/device_orient
  -> 内核方向状态机（去抖/回差/放平保持/晃动拒绝）
  -> IORegistry 发布 ShengOrient / ShengOrientSeq + 属性变更通知
  -> 用户态守护进程调用 SLSSetDisplayRotation 旋转内屏
  -> 触控 HID 层按旋转角度变换坐标
```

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
