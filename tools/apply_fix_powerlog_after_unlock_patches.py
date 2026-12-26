#!/usr/bin/env python3
"""Apply the macOS boot job that restarts PerfPowerServices after keybag unlock.

PerfPowerServices checks the device keybag once at launch.  With automatic
login it starts before loginwindow unlocks the keybag, sees KEYBAG: Locked and
stays in lite mode without opening the PowerLog database, so battery level and
screen-on history stop being recorded.  The patch adds an
org.unixnu.powerlog-after-unlock LaunchDaemon to the macOS runtime desktop
jobs.  It waits for the console login, then restarts PerfPowerServices once if
it does not hold the PowerLog database open.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
PATCH_DIR = ROOT / "patches/fix-powerlog-after-unlock"
PATCH = PATCH_DIR / "unixnu-desktop-powerlog-job.patch"
EXPECTED_FILES = (
    Path("scripts/build-boot-runtime.py"),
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


def apply_patch(repo: Path, patch: Path = PATCH,
                expected_files: tuple[Path, ...] = EXPECTED_FILES) -> str:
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
    return [("unixnu", apply_patch(unixnu, PATCH, EXPECTED_FILES))]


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
        print(f"powerlog-after-unlock {name}: {status}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
