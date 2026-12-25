# Reboot to Android interface

UniXNU-sheng exposes the DualBooter selector's one-shot boot flag as a root-write sysctl:

```
kern.unixnu_next_boot
```

The flag is the byte at PMIC SPMI SDAM `PPID 0x071`, cell `0x49`, shared with
`firmware/selector/bootflag.h`. The selector consumes a one-shot bit on the next
boot before branching and clears it.

## Values

Writing an integer request (root only):

| Write | Effect |
| --- | --- |
| `1` | `ONCE_ANDROID`: next boot goes to stock Android/HyperOS |
| `2` | `ONCE_MACOS`: next boot goes to the UniXNU UEFI payload |
| `3` | clear the one-shot bits |
| `4` | persistent default Android |
| `5` | persistent default macOS (clear default Android) |
| `6` | reset the selector flag to the factory baseline `0x00` |

Reading returns the raw SDAM flag byte (`0x00` or `0xA0 | bits`, see
`firmware/selector/bootflag.h`). Foreign/unreadable values are left untouched.

The sysctl only updates the selector flag; it does not reboot or force PSCI
reset. Trigger a normal macOS reboot after writing it so filesystems flush and
shutdown follows the normal platform path.

## CLI usage

From the tablet's Terminal:

```sh
sudo sysctl -w kern.unixnu_next_boot=1
sudo reboot
```

Check or cancel:

```sh
sysctl -n kern.unixnu_next_boot
sudo sysctl -w kern.unixnu_next_boot=3
```

## Implementation

- `package/BootResetCore.h`: selector bootflag encoding/state machine and
  `BR_BOOTFLAG_CELL = 0x49`.
- `package/BootReset.c`: reads/writes cell `0x49` through the existing SPMI
  arbiter mapping and SDAM APID `0x071`.
- `package/BootDiagExport.c`: registers the root-only
  `kern.unixnu_next_boot` sysctl (this file already includes the BSD sysctl
  headers; `BootReset.c` is built with OSFMK headers and must not include
  them).
- `package/tests/boot_reset_host.c`: host model checks for the state machine
  and the SDAM `0x49` read/write.

A future one-click app should call the same interface through a privileged
helper (Authorization Services per click, or a narrowly scoped LaunchDaemon
socket that only sets `ONCE_ANDROID` and triggers a normal reboot).
