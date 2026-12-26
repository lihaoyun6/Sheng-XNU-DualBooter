#!/usr/bin/env python3
"""Apply the QcomCamera ISP color and brightness enhancement patch.

The sheng front/rear cameras share a freestanding RAW10->YUY2 ISP in the
QcomCamera submodule.  The original simple pipeline (uniform auto-exposure,
full gray-world AWB, plain sRGB gamma and no chroma boost) produced a dim and
washed-out image compared with the stock Android camera.  The patch adds
center-weighted metering, a slightly brighter auto-exposure target and higher
digital-gain ceiling, softened white balance, mild contrast, and a 1.25x
limited-range chroma boost.  The UVC format and sensor register tables are
unchanged.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
PATCH = ROOT / "patches/fix-camera-color/qcomcamera-color-enhancement.patch"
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
    patch: Path = PATCH,
    expected_files: tuple[Path, ...] = DRIVER_FILES,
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("sheng", type=Path, help="UniXNU-sheng checkout")
    args = parser.parse_args(argv)

    driver = args.sheng.resolve() / "drivers/QcomCamera"
    try:
        status = apply_patch(driver, PATCH)
        print(f"{PATCH.name}: {status} ({driver})")
        return 0
    except (PatchError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
