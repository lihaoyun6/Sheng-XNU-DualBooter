# 磁吸键盘唤醒与 F12 锁屏键分析记录

- 日期：2026-12-26
- 设备：Xiaomi Pad 6S Pro（`sheng` / SM8550），macOS 27.3（26C5035r）
- 状态：**仅分析记录，暂不实现**
  - 磁吸键盘唤醒：会涉及深度睡眠唤醒源，按要求搁置，不做。
  - F12 锁屏键：可仅在 boot addon 输入层修，不涉及睡眠/电源；目前先记录，暂不落地。

## 1. 磁吸键盘不能唤醒 macOS 系统睡眠

### 现象

- Android 在息屏休眠状态下可以按磁吸键盘唤醒。
- macOS 在系统睡眠后按键盘没有反应，只能通过开合保护盖（lid）或平板电源键唤醒。

### 当前实现

- macOS 构建的 `package/BootWatchdogPolicy.c` 内置了 `platform-sleep=1`，系统睡眠走平台睡眠（PSCI 深度等待）。
- `package/ShengSleep.cpp` 只注册两个唤醒源：
  - lid：TLMM GPIO 171，经 TLMM summary 中断 SPI 208（INTID 240）。
  - 电源键：PMK8550 PON，经 SPMI/PDC 中断 SPI 481（INTID 513）。
- 睡眠前 `prepare()` 调用 `ShengSleep.h` 的 `sheng_sleep_tlmm_keep()`，关闭所有路由到 AP 的 GPIO 中断使能，只保留 lid 相关配置。键盘控制器中断 GPIO 62 因此在睡眠期间被关闭。
- 睡眠时其他 CPU 核心通过 PSCI CPU_OFF 关闭，`KeyboardProbe.cpp` 的键盘工作线程停止，每 12 秒向控制器发送的 keepalive（`WN8030_CMD_KEYBOARD_POWER`）也停止；boot core 在中断屏蔽下等待唤醒。
- 默认深度等待参数为 `platform-sleep-psci=0x40000004`；任何唤醒源都会退出这次深度等待。

### 为什么不做键盘唤醒

若让键盘 GPIO 62 作为平台睡眠唤醒源，需要至少：

1. 在 `sheng_sleep_tlmm_keep()` / `prepare()` 中保留 GPIO 62 中断，而不是和其余 AP GPIO 一起关闭；
2. 由于 GPIO 62 与 lid 共用 TLMM summary 中断 SPI 208，在 `shouldWake()` 中增加键盘状态的判断与清除；
3. 在 `sleepWake()` 中为键盘唤醒增加 `claimSystemWakeEvent` / `requestUserActive` 路径。

这会直接影响深度睡眠：

- GPIO 62 是控制器“有帧”中断，并非只表示按键。触摸板、attach、认证请求、加速度计等帧都会拉低该中断，容易误唤醒或形成唤醒风暴。
- `drivers/ArmCpu` 的睡眠风暴处理可能把共享的 TLMM 中断线 mask 掉，连带影响 lid 唤醒。
- 睡眠期间键盘线程和 keepalive 已停止，控制器是否持续扫描、按键时是否稳定拉高 GPIO 62 不能保证；若要保证，需要额外维持 I2C/控制器供电或通信，进一步增加深睡功耗。
- 任何误唤醒都会退出深度等待，影响深睡驻留与耗电。

结论：按“影响深度睡眠就不做”的要求，**不实现键盘唤醒，搁置**。

> 注：如果只是“显示器熄灭但系统未进入 platform sleep”，属于显示熄灭/输入门控路径，和深度睡眠唤醒源不是同一条路径；本次并未验证该场景。

## 2. F12 锁屏键在 macOS 下无反应

### 当前实现

- 键盘保护盖由 WN8030 控制器通过 I2C9 上报，由 `package/KeyboardProbe.cpp` 解析、`package/KeyboardCover.cpp` 创建 HID 设备。
- 控制器可上报：
  - 键盘报告：report ID `0x05`（8 字节 modifier/reserved + 6 字节按键）。
  - Consumer 报告：report ID `0x06`（16 位 little-endian usage）。
  - 触控板报告：report ID `0x19`。
- `KeyboardCover.cpp` 中 Consumer 描述符范围是 `0x0000..0x02FF`。
- `KeyboardProbe.cpp` 将键盘/Consumer/触控板报告原样转发给 HID 设备，没有对 Consumer usage 做任何重映射；`KeyboardCover.cpp` 只处理键盘 LED 输出与报告序列化。

### 原因

- 单独按键盘上的锁屏键（标称 F12 位置）时，控制器发送的是 Consumer 页的一个锁定/睡眠类 usage；macOS 对普通第三方键盘的这类 usage 没有“锁定屏幕”系统动作映射，因此表现为无反应。
- 按 `Fn+F12` 时控制器发送的是标准 Keyboard 页 F12（usage `0x45`），所以 macOS 能正常收到 F12。
- 待确认的原始 usage 候选（都在当前 Consumer 描述符范围内）：
  - `0x0030` Consumer Power
  - `0x0032` Consumer Sleep
  - `0x0033` SleepAfter
  - `0x0034` SleepMode
  - `0x019E` AL Terminal Lock/Screensaver
  - `0x026B` AC Lock
  - 也可能是其他 Consumer usage；需要在按键时打印 report `0x06` 的 16 位原始 usage 确认。

### 可用的 boot-only 修复方案（暂未实现）

只改 boot addon 输入层，不涉及 GPIO/I2C 供电、PSCI 睡眠或唤醒源：

1. 在 `Wn8030.h` 增加纯函数判断锁定/睡眠类 Consumer usage（或先在 `KeyboardProbe.cpp` 做临时原始 usage 日志确认）。
2. 在 `KeyboardProbe.cpp` 的 macOS-only 分支（`#if defined(XNU_TARGET_OS_OSX) && XNU_TARGET_OS_OSX`）处理 `Wn8030Consumer` 帧：
   - 读取 `usage = report[1] | report[2] << 8`；
   - 命中锁屏 usage 时吞掉原报告（避免触发未知/睡眠行为）；
   - 合成标准键盘报告触发 macOS 锁屏快捷键 **Control+Command+Q**：
     - 按下：report `0x05`，modifier `0x09`（LeftControl | LeftGUI），按键 Q usage `0x14`；
     - 约 60–80 ms 后通过键盘线程 `serve()` 的定时循环补发释放报告（modifier/按键全 0），并加入循环 deadline。
   - 用状态位防止按住时重复触发，并在释放报告、`releaseInputs()` / detach 时清理状态。
3. 通过 `KeyboardCover.cpp` 现有 HID 输入通道发送合成报告，不需要新设备或用户态助手。

该方案对深度睡眠没有影响，可作为独立的小修复后续再做；实施前应先确认原始 Consumer usage，并补对应的宿主测试。
