#!/usr/bin/env python3
"""Apply the fix-lock-state patches to fresh UniXNU-sheng and UniXNU checkouts."""
from __future__ import annotations

import argparse
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
PATCH_DIR = ROOT / "patches/fix-lock-state"

TARGETS = (
    (
        "unixnu-sheng-keybag-calendar-time.patch",
        "device",
        Path("package/KeyStoreProbe.cpp"),
    ),
    (
        "applekeystorestate-verify-unlock.patch",
        "unixnu",
        Path("NativeKeyStoreEvents.cpp"),
    ),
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


def apply_patch(repo: Path, patch: Path, expected_file: Path) -> str:
    if not repo.is_dir():
        raise PatchError(f"patch target directory not found: {repo}")
    if not (repo / expected_file).is_file():
        raise PatchError(f"patch target file not found: {repo / expected_file}")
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
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("device", type=Path, help="UniXNU-sheng checkout")
    parser.add_argument("unixnu", type=Path, help="UniXNU core checkout")
    args = parser.parse_args(argv)

    repos = {
        "device": args.device.resolve(),
        "unixnu": (args.unixnu / "drivers/AppleKeyStoreState").resolve(),
    }
    try:
        for patch_name, repo_key, expected_file in TARGETS:
            repo = repos[repo_key]
            patch = PATCH_DIR / patch_name
            status = apply_patch(repo, patch, expected_file)
            print(f"{patch_name}: {status} ({repo})")
        return 0
    except (PatchError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
