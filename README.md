# Sheng-XNU-DualBooter
[中文](README_zh.md)

HyperOS + UniXNU dual-boot boot selector for Xiaomi Pad 6S Pro (`sheng`, SM8550).

![Sheng-XNU-DualBooter boot menu preview (HyperOS selected)](preview.jpg)

## 1. Partition the device

Partitioning modifies `userdata` and the GPT; back up important data first.  
You need a compatible TWRP (root ADB, able to decrypt and mount `/data`), Python 3.10+, and `adb`.  
Run all commands below from the `Sheng-XNU-DualBooter` directory.

1. **Fork this project** to your GitHub account.

2. Open **Actions → build-f2fs-shrink → Run workflow** in your repository, download the `f2fs-shrink` artifact, and place the extracted `f2fs-shrink` file in the `Sheng-XNU-DualBooter` directory.

3. If `UniXNU` is not cloned yet, clone it in the `Sheng-XNU-DualBooter` directory:

	```sh
	git clone --depth 1 https://github.com/UniXNU/UniXNU.git
	```

4. Boot into TWRP, decrypt and mount `/data`, keep MTP off, and confirm the device is visible to ADB:

	```sh
	adb devices
	adb shell 'umount /sdcard 2>/dev/null || true'
	adb shell 'grep -E " /(data|sdcard) " /proc/mounts'
	python3 UniXNU/scripts/dual_sys/partition.py inspect
	```

	Make sure the mount output contains `/data` but not `/sdcard`.

5. Preview the partition layout (`--size-gib` must match the `macos_partition_gib` used for the boot image; `>=64`):

	```sh
	python3 UniXNU/scripts/dual_sys/partition.py plan \
	  --size-gib 128 \
	  --helper ./f2fs-shrink \
	  --output out/dual_sys/preview
	```

6. Apply the partition layout and enter the confirmation text shown on screen. Keep the device powered during the operation:

	```sh
	python3 UniXNU/scripts/dual_sys/partition.py apply \
	  --size-gib 128 \
	  --helper ./f2fs-shrink \
	  --output out/dual_sys/applied
	```

7. Reboot into TWRP, decrypt and mount `/data`, then verify the new layout:

	```sh
	adb reboot recovery
	# After TWRP is ready, decrypt and mount /data
	python3 UniXNU/scripts/dual_sys/partition.py verify \
	  --plan out/dual_sys/applied/plan.json
	```

After verification, reboot into HyperOS and confirm it starts normally before flashing the `unixnu` root image and dual-boot boot image.

## 2. Build the boot image

1. Open **Actions → package-dualboot → Run workflow** in your repository.
2. Fill in the parameters and click **Run workflow**:
   - `macos_partition_gib`: size of the `unixnu` partition reserved for macOS, in GiB; minimum `64`, default `128`.
   - `ram`: choose the memory variant, `all` (8gb / 12gb / 16gb) or a single variant.
   - Leave the other options at their defaults.
3. Wait for the workflow to finish, then download the artifact from this run's **Artifacts**:
   - `dualboot-images-...`: dual-boot boot images, containing the corresponding `boot-dualboot-<ram>gb.img`.
4. Put the device into Fastboot mode, then test and flash (choose the variant matching the device RAM; the examples use 12gb, replace the file for 8gb / 16gb):

	```sh
	# First test boot temporarily without writing any partition:
	fastboot boot boot-dualboot-12gb.img

	# After confirming it boots normally, you can flash it; first check the current slot:
	fastboot getvar current-slot

	# If it returns `current-slot: a`, run:
	fastboot flash boot_a boot-dualboot-12gb.img

	# If it returns `current-slot: b`, run:
	fastboot flash boot_b boot-dualboot-12gb.img

	# Reboot the device
	fastboot reboot
	```

### HyperOS updates and the active slot

The boot selector lives inside the boot image, so it only runs from the active
slot. A HyperOS A/B update (for example an OTA to `OS4.0.4.0.XNXCNXM`) may write
the new system to the other slot and make that slot active on the next boot.
When that happens the tablet boots straight into HyperOS and no menu appears,
even though the dual-boot image is still present in the old slot.

- Always check the active slot before flashing with `fastboot getvar current-slot`,
  then flash the matching `boot_a` or `boot_b`.
- The HyperOS kernel in `boot-dualboot-<ram>gb.img` comes from the `boot.img`
  supplied to the packer. It must match the installed HyperOS build. After a
  major update such as HyperOS 4.0.4.0, rebuild or repack the image with the
  stock boot image of the new build (from the matching fastboot ROM, or dumped
  from the active slot with TWRP). The OS3.0.306 stock kernel is not a HyperOS 4
  kernel and will not reliably boot OS4.
- If the workflow still uses an older stock boot, download the
  `images-macos-...` artifact and repack it locally with `tools/pack_dual_boot.py`
  (`selector.bin` can be built with `make selector`):

```sh
python3 tools/pack_dual_boot.py pack \
  --stock-boot /path/to/OS4.0.4.0/boot.img \
  --official-boot /path/to/images-macos-16k-12gb/boot/boot-12gb.img \
  --selector firmware/selector/build/selector.bin \
  -o boot-dualboot-12gb-os4.img
```

- Keep a backup of the original boot partition before flashing and flash only
  the active slot's boot partition.
- Hardware check: on Xiaomi Pad 6S Pro 12.4 (`sheng`, 12 GB) running
  `OS4.0.4.0.XNXCNXM`, an image packed from the OS4 stock `boot_b`, the official
  macOS `boot-12gb.img` and the selector booted HyperOS 4 from slot `b` and
  showed the selector menu. Flashing `boot_b` left the `unixnu` partition and
  the macOS data untouched.

## 3. Create the userdata image

Requires Python 3.11+ and the `ipsw` tool (install it with `brew install blacktop/tap/ipsw`).

1. Prepare the matching IPSW (for example `UniversalMac_27.3_26C5035r_Restore.ipsw`).

2. In the `Sheng-XNU-DualBooter` directory, prepare the official repositories:

	```sh
	git clone --depth 1 https://github.com/UniXNU/UniXNU-sheng.git
	```

3. Generate the root image (default `128 GiB`):

	```sh
	python3 tools/make_unixnu_root.py \
	  --ipsw /path/to/UniversalMac_27.3_26C5035r_Restore.ipsw
	```

	Or use the `--partition-gib` option to specify the size (must match the `macos_partition_gib` used when building the boot image):

	```sh
	python3 tools/make_unixnu_root.py \
	  --ipsw /path/to/UniversalMac_27.3_26C5035r_Restore.ipsw \
	  --partition-gib 192
	```

4. The generated `unixnu-root.img` is in the `Sheng-XNU-DualBooter` directory. Flash it to the device's `unixnu` partition:

	```sh
	fastboot flash unixnu unixnu-root.img
	```

## 4. Extract fingerprint firmware (Optional)

To use the fingerprint sensor in macOS, you need the two security firmware files `keymint.mbn` and `fpcsheng.mbn`:

1. Download and extract the official Xiaomi Pad 6S Pro fastboot ROM.  

    > Any version, for example `sheng_images_OS3.0.306.0.WNXCNXM_16.0`

2. `keymint.mbn` can be found directly in the `images` directory of the extracted firmware folder.
3. Extract `fpcsheng.mbn` with the helper script:

	```sh
	python3 tools/extract_fpcsheng.py /path/to/images/NON-HLOS.bin
	```

	On success, `fpcsheng.mbn` will be extracted to the current directory.
4. Copy both files to `/private/var/ngpu/firmware/qcom/sm8550/sheng/` on the macOS, then reboot the tablet.
5. After rebooting, open the built-in `Xiaomi Fingerprint` app to enroll and manage fingerprints.

---

- **This repository has no affiliation with Xiaomi or Apple, and it does not contain any binary files from Xiaomi or Apple.**
