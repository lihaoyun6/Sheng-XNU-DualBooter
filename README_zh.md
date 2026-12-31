# Sheng-XNU-DualBooter
[English](README.md)

Xiaomi Pad 6S Pro（`sheng`，SM8550）澎湃OS + UniXNU 双启动引导器。

![Sheng-XNU-DualBooter 启动菜单预览（选中 HyperOS）](preview.jpg)

## 1. 设备分区

分区会修改 `userdata` 和 GPT，请先备份重要数据。需要支持 root ADB、可解密并挂载 `/data` 的 TWRP，以及主机上的 Python 3.10+ 和 `adb`。以下命令均在 `Sheng-XNU-DualBooter` 目录下执行。

1. **Fork 本项目** 到你的 GitHub 账号。

2. 打开仓库的 **Actions → build-f2fs-shrink → Run workflow**，下载 `f2fs-shrink` 产物，解压得到 `f2fs-shrink` 文件并放到 `Sheng-XNU-DualBooter` 目录中。

3. 如果还没有 `UniXNU` 仓库，在 `Sheng-XNU-DualBooter` 目录下克隆：

	```sh
	git clone --depth 1 https://github.com/UniXNU/UniXNU.git
	```

4. 设备重启进入 TWRP，解密并挂载 `/data`，关闭 MTP，确认 ADB 能识别设备：

	```sh
	adb devices
	adb shell 'umount /sdcard 2>/dev/null || true'
	adb shell 'grep -E " /(data|sdcard) " /proc/mounts'
	python3 UniXNU/scripts/dual_sys/partition.py inspect
	```

	确认挂载输出中只有 `/data`、没有 `/sdcard`。

5. 预览分区方案（`--size-gib` 必须与构建 boot 镜像时填写的 `macos_partition_gib` 一致；最小 `64`）：

	```sh
	python3 UniXNU/scripts/dual_sys/partition.py plan \
	  --size-gib 128 \
	  --helper ./f2fs-shrink \
	  --output out/dual_sys/preview
	```

6. 执行分区并按屏幕提示输入确认文本，期间保持供电：

	```sh
	python3 UniXNU/scripts/dual_sys/partition.py apply \
	  --size-gib 128 \
	  --helper ./f2fs-shrink \
	  --output out/dual_sys/applied
	```

7. 重启进入 TWRP，解密并挂载 `/data` 后验证新分区布局：

	```sh
	adb reboot recovery
	# 在 TWRP 中解密并挂载 /data 后执行
	python3 UniXNU/scripts/dual_sys/partition.py verify \
	  --plan out/dual_sys/applied/plan.json
	```

验证通过后，重启进入 HyperOS 确认能正常启动，再继续刷入 `unixnu` 根镜像和双系统 boot 镜像。

## 2. 构建 boot 镜像

1. 打开仓库的 **Actions → package-dualboot → Run workflow**。
2. 填写参数后点击 **Run workflow**：
   - `macos_partition_gib`：留给 macOS 的 `unixnu` 分区大小，单位为 GiB，最小 `64`，默认 `128`。
   - `ram`：选择要构建的内存版本 `all`（8gb / 12gb / 16gb）或单个版本。
   - 其余选项保持默认即可。
3. 等待工作流构建完成，在本次运行的 **Artifacts** 中下载：
   - `dualboot-images-...`：双系统引导镜像，包含对应的 `boot-dualboot-<ram>gb.img`。
4. 设备进入 Fastboot 模式后测试并写入（按设备内存选择对应版本，以 12gb 为例；8gb / 16gb 请换成对应文件）：

	```sh
    #先临时启动测试，不写入任何分区：
    fastboot boot boot-dualboot-12gb.img
    
    # 确认启动正常后可选永久写入 boot 分区，先查看当前槽位：
    fastboot getvar current-slot

    # 如果返回 `current-slot: a`，执行：
    fastboot flash boot_a boot-dualboot-12gb.img

    # 如果返回 `current-slot: b`，执行：
    fastboot flash boot_b boot-dualboot-12gb.img

    # 重启设备
    fastboot reboot
    ```

### HyperOS 更新与当前槽位

双启动菜单在 boot 镜像里，只会在当前活动槽生效。HyperOS 的 A/B 更新（例如升级到 `OS4.0.4.0.XNXCNXM`）可能把新系统写入另一个槽，并在下次开机时切换活动槽。此时平板会直接进入 HyperOS、不显示菜单，即使旧的槽里仍然刷着双启动镜像。

- 刷写前始终先确认活动槽：`fastboot getvar current-slot`，然后刷对应的 `boot_a` 或 `boot_b`。
- `boot-dualboot-<ram>gb.img` 里的 HyperOS 内核来自打包时提供的 `boot.img`，必须与设备上安装的 HyperOS 版本匹配。大版本更新（如 HyperOS 4.0.4.0）后，请用新版本的原厂 `boot.img` 重新构建/重打包（可从对应的 fastboot 线刷包提取，或用 TWRP 从设备当前槽导出）。基于 OS3.0.306 原厂 boot 的镜像不是 HyperOS 4 的内核，不能可靠启动 OS4。
- 如果工作流使用的还是旧版原厂 boot，可以下载 `images-macos-...` 产物，在本地用 `tools/pack_dual_boot.py` 重打包（`selector.bin` 可用 `make selector` 生成）：

```sh
python3 tools/pack_dual_boot.py pack \
  --stock-boot /path/to/OS4.0.4.0/boot.img \
  --official-boot /path/to/images-macos-16k-12gb/boot/boot-12gb.img \
  --selector firmware/selector/build/selector.bin \
  -o boot-dualboot-12gb-os4.img
```

- 刷写前备份原厂 boot 分区，并且只写当前活动槽的 boot 分区。
- 实机验证：小米平板 6S Pro 12.4（`sheng`，12GB）升级到 `OS4.0.4.0.XNXCNXM` 后，用 OS4 原厂 `boot_b` + 官方 macOS `boot-12gb.img` + selector 重新打包的镜像，能从 b 槽启动 HyperOS 4 并显示双启动菜单；刷写 `boot_b` 不会改动 `unixnu` 分区和 macOS 数据。

## 3. 创建 userdata 镜像

需要 Python 3.11+ 及 `ipsw` 工具（使用 `brew install blacktop/tap/ipsw` 命令进行安装）  

1. 准备对应版本的 IPSW（例如 `UniversalMac_27.3_26C5035r_Restore.ipsw`）  

2. 在 `Sheng-XNU-DualBooter` 目录下准备官方仓库：

	```sh
	git clone --depth 1 https://github.com/UniXNU/UniXNU-sheng.git
	```

3. 生成根镜像（默认 `128 GiB`）：

	```sh
	python3 tools/make_unixnu_root.py \
	  --ipsw /path/to/UniversalMac_27.3_26C5035r_Restore.ipsw
	```

	或使用 `--partition-gib` 参数指定生成大小（需与生成 boot 镜像时填写的 `macos_partition_gib` 一致）：
	
	```sh
	python3 tools/make_unixnu_root.py \
	  --ipsw /path/to/UniversalMac_27.3_26C5035r_Restore.ipsw \
	  --partition-gib 192
	```

4. 生成的 `unixnu-root.img` 在 `Sheng-XNU-DualBooter` 目录中，刷入设备的 `unixnu` 分区：

	```sh
	fastboot flash unixnu unixnu-root.img
	```

## 4. 提取指纹固件 (可选)

如果想在 macOS 中使用指纹传感器，则必须取得 `keymint.mbn` 与 `fpcsheng.mbn` 两个安全固件文件，方法如下：

1. 下载 Xiaomi Pad 6S Pro 原厂线刷包并将其解压，版本不限。  

    > 例如 `sheng_images_OS3.0.306.0.WNXCNXM_16.0`

2. 在解压好的固件文件夹中的 `images` 目录中可以直接找到 `keymint.mbn`。
3. 使用工具脚本提取 `fpcsheng.mbn`：

    ```sh
    python3 tools/extract_fpcsheng.py /path/to/images/NON-HLOS.bin
    ```
    执行成功后 `fpcsheng.mbn` 会被提取到当前目录下。

4. 将两个文件全部复制到平板端 macOS 上的 `/private/var/ngpu/firmware/qcom/sm8550/sheng/`  目录中并重启平板。
5. 重启完成后进入系统即可使用系统中附带的 `Xiaomi Fingerprint` App来录入并管理指纹了。

---

- **本仓库与 Xiaomi 和 Apple 没有任何关系, 亦不包含任何来自 Xiaomi 和 Apple 的二进制文件.**
