# sheng 闪光灯 / 手电筒（Torch）调查记录

- 日期：2026-12-27
- 设备：Xiaomi Pad 6S Pro（`sheng` / SM8550），macOS 27.3（26C5035r）
- 状态：**已完成调查；尚未实现驱动或用户态开关，尚未真机验证**

## 结论

1. **当前为 macOS 实现的设备树里没有闪光灯/Torch 节点。**
2. **原厂 Android 固件的 DTBO 中确实有 PM8550 闪光灯硬件节点。**
3. **可以在 macOS 中把后置闪光灯作为手电筒开关，但需要新增内核驱动 + 用户态接口/app**，不能仅靠现有设备树或 macOS 原生接口完成。

## 1. 当前 macOS 设备树现状

- macOS 侧构建的设备树源为 `out/local-work/UniXNU-sheng/dts/sheng.dts`（仅 56 行，引用 `sm8550.dtsi`），其中没有 `pm8550`、`flash_led@ee00`、`torch` 或任何 LED/PMIC 节点。
- 真机运行时 `ioreg -p IODeviceTree` 只暴露最小节点树：`device-tree`、`chosen`、`cpus`、`psci`、`arm-io` 等，没有 `pm8550`、`flash`、`torch`、`spmi` 子节点。
- 内核中目前没有任何 torch/flash 驱动或用户态接口。
- 现有 `ShengLed` 只控制前摄隐私绿灯：PM8550 SPMI SID 1 的 LPG channel 2（`0xe900`）+ TRILED sink（`0xef00` bit 6），与后置闪光灯控制器 `0xee00` 不同。

## 2. 原厂 DTBO 中的闪光灯硬件

原始固件 `out/local-work/UniXNU-sheng/.cache/firmware/sheng/porting-inputs/dtbo.img` 的第 47 条 overlay（`model = "Qualcomm Technologies, Inc. 8550 sheng"`，`qcom,board-id = <0x10008 0x00>`，`xiaomi,miboard-id = <0x08 0x00>`）包含：

```dts
pm8550_flash: qcom,flash_led@ee00 {
    compatible = "qcom,pm8350c-flash-led";
    reg = <0xee00>;
    status = "ok";
    /* 4 路 flash_0..3 / torch_0..3，以及 switch_0..2 */
};
```

后置广角摄像头绑定：

```dts
led_flash_rear_wide: qcom,camera-flash0 {
    switch-source = <&pm8550_switch0>;   /* led-mask = 0x01 */
    torch-source  = <&pm8550_torch0>;    /* max-current-ma = 0x190 = 400mA */
    flash-source  = <&pm8550_flash0>;    /* max-current-ma = 0x190 = 400mA, 300ms */
};
```

- 闪光灯控制器位于 PM8550（SPMI SID 1），SPMI 外设 PPID 为 `0x1ee`（`0xee00`）。
- 当前后置摄像头实际使用通道 0（`torch0` / `flash0`）。

## 3. 在 macOS 中实现的可行方案

参考上游 `drivers/leds/flash/leds-qcom-flash.c`（4 通道 `FLASH_SUBTYPE_4CH_VAL = 0x07` 布局），可新增内核 driver（如 `ShengTorch`），沿用 `ShengLed` 的 SPMI arbiter 流程：

1. 映射 SPMI arbiter core/cnfg/obs/chn 窗口。
2. 只读校验：
   - 查找 PPID `0x1ee` 对应 APID，确认 owner 为当前 EE（否则 fail-closed 拒绝写）。
   - 读 `PERPH_TYPE(0x04)` 应为 `0x18`，`PERPH_SUBTYPE(0x05)` 应为 `0x07`。
3. 通过 SPMI 写 PM8550 flash 控制器 `0xee00`：

| 功能 | 偏移 | 说明 |
| --- | --- | --- |
| `ITARGET` | `0x42 + chan` | 各通道电流目标，torch 5mA 步进 |
| `MODULE_EN` | `0x46` bit 7 | 模块总开关 |
| `IRESOLUTION` | `0x49` bit `chan` | torch 模式置 1（5mA 分辨率） |
| `CHAN_STROBE` | `0x4a + chan` | 软件 strobe 配置，active high |
| `CHAN_EN` | `0x4e` bit `chan` | 通道使能 |
| `TORCH_CLAMP` | `0xed` | torch 电流上限钳位 |

4. 用户态接口建议：
   - 内核 sysctl（如 `kern.unixnu_torch`）或 IOKit user client 控制开关与亮度。
   - 桌面小 app 提供开关按钮，可集成到现有 `Sheng Orientation` 或单独 `Sheng Torch.app`。
   - 建议带安全自动关闭超时（例如 60 秒）与故障状态读取。

## 4. 尚未验证的风险

- **AP EE 是否拥有 flash APID**：`ShengLed` 已验证 LPG/TRILED 属于 AP，但 flash 外设 APID 的 owner 仍需真机只读确认；若 owner 不是 AP，驱动应拒绝写入。
- **通道与寄存器布局**：按主线 `leds-qcom-flash.c` 4 通道推断，尚未在 sheng 真机读取 `PERPH_TYPE/SUBTYPE` 与寄存器回读验证。
- **电流/发热安全**：初始测试建议低电流（50–100mA）并带自动关闭，确认点亮与通道正确后再提高亮度；需关注过流/过热/压降故障寄存器。
- **生效条件**：驱动需要重新编译内核并刷入新 boot，重启后才能验证。

## 5. 下一步（若实施）

1. 新增 `ShengTorchCore.h` / `ShengTorch.cpp`，实现只读探测、fail-closed 校验、通道 0 torch 开关与亮度控制。
2. 暴露 `kern.unixnu_torch` sysctl（或 IOKit user client）。
3. 构建宿主测试验证寄存器序列与拒绝路径。
4. 编译桌面开关 app，刷入新 boot 后真机测试低亮度点亮/关闭，再校准亮度与超时。
