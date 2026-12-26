#!/usr/bin/env python3
"""Apply the GopFramebuffer macOS runtime-rotation capability patch.

The sheng NativeLegacyDisplay scans out a fixed native 3048x2032 full-frame
surface and has no hardware rotation/flip engine. Advertising that truthfully
(IOMFBSupportsRotation=false, SupportsRotation=false, IOMFBDisableFlip=true)
lets WindowServer rotate the compositor output in software after
SLSSetDisplayRotation, instead of switching to an unsupported rotated mode that
swap validation rejects and that leaves the boot framebuffer on screen.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
PATCH_DIR = ROOT / "patches/fix-display-rotation"
DRIVER_PATCH = PATCH_DIR / "gopframebuffer-macos-rotation.patch"
DRIVER_FILES = (Path("NativeLegacyDisplay.cpp"),)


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


def apply_all(unixnu: Path) -> list[tuple[str, str]]:
    unixnu = unixnu.resolve()
    driver = unixnu / "drivers/GopFramebuffer"
    return [("gopframebuffer", apply_patch(driver, DRIVER_PATCH, DRIVER_FILES))]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("unixnu", type=Path, help="UniXNU core checkout")
    args = parser.parse_args(argv)
    try:
        results = apply_all(args.unixnu)
    except (PatchError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    for name, status in results:
        print(f"display-rotation {name}: {status}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
