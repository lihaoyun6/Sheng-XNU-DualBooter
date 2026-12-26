#!/usr/bin/env python3
"""Apply the camera color and brightness patches for sheng.

The patches span two repositories:
  * UniXNU-sheng device package: declare the UVC VS_COLORFORMAT matrix as
    BT.709 (matching what macOS actually reports and what the ISP emits).
  * UniXNU-sheng/drivers/QcomCamera: improve the shared RAW10->YUY2 ISP with
    10-bit precision, center-weighted metering, a moderate auto-exposure target
    and gain cap, full gray-world white balance, BT.709 limited-range
    conversion, 1.125x contrast, a 1.5x chroma saturation boost, and
    gain-adaptive luma/chroma denoising.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
PATCH_DIR = ROOT / "patches/fix-camera-color"
DEVICE_PATCH = PATCH_DIR / "unixnu-sheng-uvc-bt709.patch"
DRIVER_PATCH = PATCH_DIR / "qcomcamera-color-enhancement.patch"

DEVICE_FILES = (
    Path("package/ShengUvcProto.h"),
    Path("package/tests/sheng_uvc_host.cpp"),
)
DRIVER_FILES = (
    Path("include/QcomCamIsp.h"),
    Path("src/QcomCamIsp.c"),
    Path("tests/cam_isp_host.c"),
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


def apply_patch(
    repo: Path,
    patch: Path,
    expected_files: tuple[Path, ...],
) -> str:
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
    driver = device / "drivers/QcomCamera"
    return [
        ("unixnu-sheng", apply_patch(device, DEVICE_PATCH, DEVICE_FILES)),
        ("qcomcamera", apply_patch(driver, DRIVER_PATCH, DRIVER_FILES)),
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("sheng", type=Path, help="UniXNU-sheng checkout")
    args = parser.parse_args(argv)
    try:
        results = apply_all(args.sheng)
    except (PatchError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    for name, status in results:
        print(f"camera-color {name}: {status}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
