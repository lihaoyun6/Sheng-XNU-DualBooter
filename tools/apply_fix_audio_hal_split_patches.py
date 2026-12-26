#!/usr/bin/env python3
"""Apply the split-device audio HAL patches to a UniXNU-sheng checkout.

The sheng HAL plug-in exposed one CoreAudio device named Speaker that carried
both the stereo output stream and the mono input stream, and reported the
Thunderbolt transport type.  The patch splits it into a Speaker output device
and a Microphone input device (analogous to a Mac's built-in speakers and
microphone), both reporting the Built-in transport type on macOS, with
independent IO start/stop and timestamps.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
PATCH = ROOT / "patches/fix-audio-hal-split/unixnu-sheng-audio-hal-split-devices.patch"
EXPECTED_FILES = (
    Path("hal/ShengAudioPlugIn.c"),
    Path("package/tests/audio_hal_host.c"),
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
    expected_files: tuple[Path, ...] = EXPECTED_FILES,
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

    repo = args.sheng.resolve()
    try:
        status = apply_patch(repo, PATCH)
        print(f"{PATCH.name}: {status} ({repo})")
        return 0
    except (PatchError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
