#!/usr/bin/env python3
"""Patch a fresh UniXNU-sheng checkout for a macOS storage on a GPT 'unixnu' partition.

Minimal changes:
  * drivers/ShengUfs/RootLayout.h: GPT partition name "userdata" -> "unixnu".
  * board.toml: [userdata] first_lba/last_lba -> the new unixnu partition geometry
    (same arithmetic as UniXNU/scripts/dual_sys/gpt.py split), and data_gib ->
    the selected Data seed size.

The [userdata] section name is intentionally kept so the current UniXNU build
scripts work unchanged; only the partition name used by the XNU driver and the
LBA/capacity values are changed.  Run on a fresh checkout; the script refuses
to guess if the expected upstream layout is missing.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys
import tomllib

import apply_fix_lock_state_patches as lock_patches
import apply_fix_battery_stats_patches as battery_patches
import apply_fix_watchdog_policy_patches as watchdog_patches
import apply_fix_storage_group_patches as storage_patches
import apply_fix_next_boot_patches as next_boot_patches
import apply_fix_location_patches as location_patches
import apply_fix_powerlog_after_unlock_patches as powerlog_patches
import apply_fix_camera_privacy_led_patches as camera_led_patches
import apply_fix_camera_color_patches as camera_color_patches
import apply_fix_audio_hal_split_patches as audio_hal_patches
import apply_fix_orientation_sns_patches as orientation_sns_patches
import apply_fix_display_rotation_patches as display_rotation_patches
import apply_fix_touchid_patches as touchid_patches

MIB = 1 << 20
GIB = 1 << 30
ROOT_RESERVE_GIB = 20
MIN_PARTITION_GIB = 64
MIN_DATA_GIB = 8


class PatchError(RuntimeError):
    pass


def compute_geometry(userdata: dict, partition_gib: int) -> dict:
    if partition_gib < MIN_PARTITION_GIB:
        raise PatchError(
            f"partition size {partition_gib} GiB is too small; need at least "
            f"{MIN_PARTITION_GIB} GiB (16.4 GiB root images + logs/headroom)"
        )
    try:
        first = int(userdata["first_lba"])
        last = int(userdata["last_lba"])
        sector = int(userdata.get("lba_bytes", 4096))
    except (KeyError, TypeError, ValueError) as exc:
        raise PatchError("board.toml [userdata] needs integer first_lba/last_lba/lba_bytes") from exc
    if sector <= 0 or MIB % sector:
        raise PatchError(f"unsupported lba_bytes {sector} for 1 MiB alignment")
    align = MIB // sector
    if align <= 0:
        raise PatchError(f"lba_bytes {sector} is too large")
    end = ((last + 1) // align) * align - 1
    size_bytes = partition_gib * GIB
    if size_bytes % sector:
        raise PatchError("partition size is not aligned to lba_bytes")
    start = end + 1 - size_bytes // sector
    if start <= first or (start - first) * sector < MIB:
        raise PatchError(
            f"{partition_gib} GiB unixnu partition leaves no usable userdata "
            f"(original userdata {first}..{last})"
        )
    return {
        "old_userdata_first_lba": first,
        "old_userdata_last_lba": last,
        "lba_bytes": sector,
        "unixnu_first_lba": start,
        "unixnu_last_lba": end,
        "unixnu_bytes": size_bytes,
        "new_userdata_end_lba": start - 1,
        "new_userdata_bytes": (start - first) * sector,
    }


def patch_board_text(text: str, first_lba: int, last_lba: int, data_gib: int) -> str:
    lines = text.splitlines(keepends=True)
    section = None
    seen_first = seen_last = seen_data = 0
    out: list[str] = []

    for raw in lines:
        newline = "\n" if raw.endswith("\n") else ""
        body = raw[:-1] if raw.endswith("\n") else raw
        stripped = body.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            header = stripped[1:-1].strip()
            if len(header) >= 2 and header[0] == '"' and header[-1] == '"' and header.count('"') == 2:
                header = header[1:-1]
            section = header
        if section == "userdata":
            match = re.match(r'^(\s*)"?first_lba"?\s*=\s*\d+(.*)$', body)
            if match:
                body = f'{match.group(1)}"first_lba" = {first_lba}{match.group(2)}'
                seen_first += 1
            else:
                match = re.match(r'^(\s*)"?last_lba"?\s*=\s*\d+(.*)$', body)
                if match:
                    body = f'{match.group(1)}"last_lba" = {last_lba}{match.group(2)}'
                    seen_last += 1
        match = re.match(r'^(\s*)"?data_gib"?\s*=\s*\d+(.*)$', body)
        if match:
            body = f'{match.group(1)}"data_gib" = {data_gib}{match.group(2)}'
            seen_data += 1
        out.append(body + newline)

    if seen_first != 1 or seen_last != 1:
        raise PatchError(
            f"board.toml: expected one first_lba and last_lba in [userdata], "
            f"found first={seen_first} last={seen_last}"
        )
    if seen_data < 1:
        raise PatchError("board.toml: no data_gib entries found to update")
    return "".join(out)


def patch_root_layout_text(text: str) -> str:
    old = 'static const char wanted[] = "userdata";'
    new = 'static const char wanted[] = "unixnu";'
    if text.count(old) == 1:
        return text.replace(old, new, 1)
    if text.count(new) == 1 and old not in text:
        return text  # idempotent rerun on an already patched tree
    raise PatchError(
        'RootLayout.h: expected exactly one `static const char wanted[] = "userdata";` line'
    )


def apply_patch(device_dir: Path, partition_gib: int, data_gib: int | None = None,
                *, output: dict | None = None, unixnu_dir: Path | None = None) -> dict:
    device_dir = device_dir.resolve()
    if unixnu_dir is None:
        unixnu_dir = device_dir.parent / "UniXNU"
    unixnu_dir = unixnu_dir.resolve()
    board_path = device_dir / "board.toml"
    root_layout_path = device_dir / "drivers/ShengUfs/RootLayout.h"
    if not board_path.is_file():
        raise PatchError(f"board.toml not found under {device_dir}")
    if not root_layout_path.is_file():
        raise PatchError(f"ShengUfs RootLayout.h not found at {root_layout_path}")

    try:
        board = tomllib.loads(board_path.read_text())
    except tomllib.TOMLDecodeError as exc:
        raise PatchError(f"cannot parse {board_path}: {exc}") from exc
    userdata = board.get("userdata")
    if not isinstance(userdata, dict):
        raise PatchError("board.toml has no [userdata] section")

    geometry = compute_geometry(userdata, partition_gib)
    if data_gib is None:
        data_gib = partition_gib - ROOT_RESERVE_GIB
    if not isinstance(data_gib, int) or isinstance(data_gib, bool):
        raise PatchError("data_gib must be an integer")
    if data_gib < MIN_DATA_GIB:
        raise PatchError(f"data_gib {data_gib} GiB is too small; need at least {MIN_DATA_GIB} GiB")
    if data_gib > 1024:
        raise PatchError("data_gib exceeds the supported maximum of 1024 GiB")
    if partition_gib - data_gib < ROOT_RESERVE_GIB:
        raise PatchError(
            f"partition {partition_gib} GiB with data_gib {data_gib} GiB leaves "
            f"{partition_gib - data_gib} GiB, less than the {ROOT_RESERVE_GIB} GiB reserve "
            "for root images, logs and headroom"
        )

    board_text = patch_board_text(
        board_path.read_text(),
        geometry["unixnu_first_lba"],
        geometry["unixnu_last_lba"],
        data_gib,
    )
    board_text = storage_patches.patch_board_text(board_text)
    board_text = orientation_sns_patches.patch_board_text(board_text)
    board_text = display_rotation_patches.patch_board_text(board_text)
    root_text = patch_root_layout_text(root_layout_path.read_text())

    # Validate the patched TOML before writing either file.
    try:
        patched = tomllib.loads(board_text)
    except tomllib.TOMLDecodeError as exc:
        raise PatchError(f"patched board.toml is invalid: {exc}") from exc
    if int(patched["userdata"]["first_lba"]) != geometry["unixnu_first_lba"]:
        raise PatchError("patched board.toml first_lba validation failed")
    if int(patched["userdata"]["last_lba"]) != geometry["unixnu_last_lba"]:
        raise PatchError("patched board.toml last_lba validation failed")
    value = patched.get("payload", {}).get("runtime", {}).get("data_gib")
    if value is not None and value != data_gib:
        raise PatchError("patched board.toml data_gib validation failed")
    macos = patched.get("os_overrides", {}).get("macos-27.3-26C5035r", {})
    value = macos.get("payload", {}).get("runtime", {}).get("data_gib")
    if value is not None and value != data_gib:
        raise PatchError("patched macOS data_gib validation failed")

    # Workflows check out UniXNU next to the UniXNU-sheng device checkout; apply
    # the AppleKeyStoreState patch there before writing the partition changes.
    if (unixnu_dir / "drivers/AppleKeyStoreState/NativeKeyStoreEvents.cpp").is_file():
        if lock_patches.main([str(unixnu_dir)]) != 0:
            raise PatchError("failed to apply fix-lock-state patches")
    try:
        lock_patches.apply_device_patch(device_dir)
    except (lock_patches.PatchError, OSError) as exc:
        raise PatchError(f"failed to apply fix-lock-state device callback patch: {exc}") from exc

    # Apply the battery-fix patch to the UniXNU-sheng package before any writes.
    if battery_patches.main([str(device_dir)]) != 0:
        raise PatchError("failed to apply fix-battery-stats patches")

    # Apply the front camera privacy LED patch to the UniXNU-sheng package.
    if camera_led_patches.main([str(device_dir)]) != 0:
        raise PatchError("failed to apply fix-camera-led patches")

    # Apply the camera ISP color/brightness enhancement patch to QcomCamera.
    if camera_color_patches.main([str(device_dir)]) != 0:
        raise PatchError("failed to apply fix-camera-color patches")

    # Apply the kernel ADSP SNS orientation infrastructure patch.
    if orientation_sns_patches.main([str(device_dir)]) != 0:
        raise PatchError("failed to apply fix-orientation-sns patches")

    # Apply the GopFramebuffer runtime rotation capability patch to UniXNU.
    if display_rotation_patches.main([str(unixnu_dir)]) != 0:
        raise PatchError("failed to apply fix-display-rotation patches")

    # Apply the split Speaker/Microphone audio HAL patch to the device package.
    if audio_hal_patches.main([str(device_dir)]) != 0:
        raise PatchError("failed to apply fix-audio-hal-split patches")

    # Merge the boot launch policy into disabled.plist instead of overwriting it.
    if watchdog_patches.main([str(device_dir)]) != 0:
        raise PatchError("failed to apply fix-watchdog-policy patches")

    # Apply the sheng Touch ID daemon, launchd-cache redirect and /arm-io/mesa node patches.
    if touchid_patches.main([str(device_dir), "--unixnu", str(unixnu_dir)]) != 0:
        raise PatchError("failed to apply fix-touchid patches")

    # Apply the v1 cross-container APFS volume-group XNU patch to UniXNU.
    if storage_patches.main([str(device_dir), "--unixnu", str(unixnu_dir)]) != 0:
        raise PatchError("failed to apply fix-storage-volume-group patches")

    # Apply the boot job that restarts PerfPowerServices after keybag unlock.
    if powerlog_patches.main([str(unixnu_dir)]) != 0:
        raise PatchError("failed to apply fix-powerlog-after-unlock patches")

    # Apply the next-boot selector sysctl/bootflag patch to the device package.
    if next_boot_patches.main([str(device_dir)]) != 0:
        raise PatchError("failed to apply fix-next-boot patches")

    # Apply the Wi-Fi scan cache notification patches to the device package
    # and its Ath12kWifi driver submodule.
    if location_patches.main([str(device_dir)]) != 0:
        raise PatchError("failed to apply fix-location patches")

    # Check GitHub output format early too.
    report = {
        "device_dir": str(device_dir),
        "partition_gib": partition_gib,
        "data_gib": data_gib,
        **geometry,
    }

    root_layout_path.write_text(root_text)
    board_path.write_text(board_text)

    if output is not None:
        output.append(report)
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("device", type=Path, help="fresh UniXNU-sheng checkout")
    ap.add_argument("--partition-gib", type=int, required=True, help="new unixnu GPT partition size in GiB")
    ap.add_argument("--data-gib", type=int, default=None,
                    help=f"Data seed size in GiB (default: partition - {ROOT_RESERVE_GIB})")
    ap.add_argument("--report", type=Path, help="write patch report JSON here")
    ap.add_argument("--github-output", type=Path, help="append key=value workflow outputs to this file")
    ap.add_argument("--unixnu", type=Path, help="UniXNU core checkout (default: sibling UniXNU directory)")
    args = ap.parse_args(argv)

    try:
        report = apply_patch(args.device, args.partition_gib, args.data_gib,
                             unixnu_dir=args.unixnu)
    except (PatchError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=2) + "\n")
    if args.github_output:
        args.github_output.parent.mkdir(parents=True, exist_ok=True)
        with args.github_output.open("a") as out:
            for key in (
                "partition_gib", "data_gib", "unixnu_first_lba", "unixnu_last_lba",
                "unixnu_bytes", "new_userdata_end_lba", "new_userdata_bytes",
            ):
                out.write(f"{key}={report[key]}\n")
    print(
        f"patched {report['device_dir']}: unixnu LBA "
        f"{report['unixnu_first_lba']}..{report['unixnu_last_lba']} "
        f"({report['partition_gib']} GiB), data_gib={report['data_gib']}, "
        f"remaining userdata {report['new_userdata_bytes'] / GIB:.3f} GiB"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
