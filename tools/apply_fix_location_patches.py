#!/usr/bin/env python3
"""Apply the Wi-Fi scan cache notification patches for CoreLocation.

The fixes span two repositories:
  * UniXNU-sheng device package (WifiNet.cpp + its association host-test stub)
  * UniXNU-sheng/drivers/Ath12kWifi (scan success/cache-update callback and BSS refresh detection)

A successful wildcard scan marks its channels only after completion, and a
successful scan that added or refreshed BSS entries posts Apple80211 event 15
(SCAN_CACHE_UPDATED) after event 10, with no auto-join payload.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
PATCH_DIR = ROOT / "patches/fix-location"
DEVICE_PATCH = PATCH_DIR / "unixnu-sheng-wifi-location.patch"
DRIVER_PATCH = PATCH_DIR / "ath12kwifi-scan-cache.patch"

DEVICE_FILES = (
    Path("package/WifiNet.cpp"),
    Path("scripts/check-wifi-association.py"),
)
DRIVER_FILES = (
    Path("include/nw_abi.h"),
    Path("src/nw_cfg80211_control.c"),
    Path("src/nw_cfg80211_control.h"),
    Path("src/nw_mainline.c"),
    Path("src/nw_sta.c"),
    Path("tests/mainline_runtime_test.c"),
)


class PatchError(RuntimeError):
    pass


def git_apply(repo: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo), "apply", *args],
        text=True,
        capture_output=True,
        check=False,
    )


def apply_patch(repo: Path, patch: Path, expected_files: tuple[Path, ...]) -> str:
    if not repo.is_dir():
        raise PatchError(f"patch target directory not found: {repo}")
    for expected in expected_files:
        if not (repo / expected).is_file():
            raise PatchError(f"patch target file not found: {repo / expected}")
    if not patch.is_file():
        raise PatchError(f"patch file not found: {patch}")

    check = git_apply(repo, ["--check", str(patch)])
    if check.returncode == 0:
        applied = git_apply(repo, [str(patch)])
        if applied.returncode != 0:
            raise PatchError(f"git apply failed for {patch}: {applied.stderr.strip()}")
        return "applied"

    reverse = git_apply(repo, ["--reverse", "--check", str(patch)])
    if reverse.returncode == 0:
        return "already applied"

    raise PatchError(
        f"patch does not apply cleanly to {repo}: {patch}\n{check.stderr.strip()}"
    )


def apply_all(device: Path) -> list[tuple[str, str]]:
    device = device.resolve()
    driver = device / "drivers/Ath12kWifi"
    return [
        ("unixnu-sheng", apply_patch(device, DEVICE_PATCH, DEVICE_FILES)),
        ("ath12kwifi", apply_patch(driver, DRIVER_PATCH, DRIVER_FILES)),
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("device", type=Path, help="UniXNU-sheng checkout")
    args = parser.parse_args(argv)
    try:
        results = apply_all(args.device)
    except (PatchError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    for name, status in results:
        print(f"wifi-location {name}: {status}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
