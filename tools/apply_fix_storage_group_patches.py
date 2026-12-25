#!/usr/bin/env python3
"""Apply the single APFS container/volume group storage patches to UniXNU checkouts.

The fixes span five git repositories:
  * UniXNU core (runtime/seed builder, storage build flag, macOS XNU patch files)
  * UniXNU/drivers/DarwinBoot (accept DBRDISK1 version 2 combined-container packed seed)
  * UniXNU/drivers/RamBlock (composite OS base + delta seed + persistent overlay)
  * UniXNU-sheng device package (root authorization accepts the composite provider)
  * UniXNU-sheng/drivers/ShengUfs (verified OS window as the composite base and its exports)

The board.toml change selecting scripts/make-macos-combined-seed.py is made by
patch_unixnu_sheng.py through patch_board_text(); this helper only applies the
repository patches and is idempotent.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import re
import subprocess
import sys
import tomllib

ROOT = Path(__file__).resolve().parents[1]
PATCH_DIR = ROOT / "patches/fix-storage-volume-group"
CORE_PATCH = PATCH_DIR / "unixnu-core-storage-group.patch"
DARWINBOOT_PATCH = PATCH_DIR / "darwinboot-packed-v2.patch"
RAM_PATCH = PATCH_DIR / "ram-block-composite.patch"
UFS_PATCH = PATCH_DIR / "sheng-ufs-composite.patch"
DEVICE_PATCH = PATCH_DIR / "unixnu-sheng-composite.patch"

CORE_FILES = (
    Path("scripts/build-sheng-source-storage.py"),
    Path("scripts/unixnu/runtime.py"),
    Path("profiles/os/macos-27.3-26C5035r/patches/xnu-12377/macos-owner-data-firmlinks.patch"),
    Path("profiles/os/macos-27.3-26C5035r/patches/xnu-12377/macos-union-one-volume.patch"),
    Path("profiles/os/macos-27.3-26C5035r/patches/xnu-12377/macos-droidvm-k27-parity.patch"),
    Path("profiles/os/macos-27.3-26C5035r/patches/xnu-12377/macos-owner-volume-group.patch"),
    Path("profiles/os/macos-27.3-26C5035r/patches/xnu-12377/macos-union-shutdown.patch"),
)
DARWINBOOT_FILES = (
    Path("DarwinBootPkg/Driver/PackedRamdisk.h"),
    Path("Test/packed_ramdisk.py"),
    Path("Test/test-packed-ramdisk.py"),
)
RAM_FILES = (Path("NativeRamBlock.cpp"), Path("DirectDisk.h"), Path("SparseDisk.h"))
UFS_FILES = (Path("NativeUfs.cpp"),)
DEVICE_FILES = (
    Path("package/SourceRootBinding.cpp"),
    Path("patches/xnu-12377/sheng-startup-failure-log.patch"),
)

OLD_SEED_TOOL = '"scripts/make-macos-data-seed.py"'
NEW_SEED_TOOL = '"scripts/make-macos-combined-seed.py"'
MACOS_LAUNCHSERVICES_FIXUPS = (
    "dyld_shared_cache_arm64e.01,5aacc7c,01518594,a97d8594",
    "dyld_shared_cache_arm64e.01,58b4f90,03008052,03048052",
    "dyld_shared_cache_arm64e.01,5953320,23008052,23048052",
    "dyld_shared_cache_arm64e.01,5a3b2bc,23008052,23048052",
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


def patch_board_text(text: str) -> str:
    """Patch the macOS runtime seed tool and LaunchServices text fixups in board.toml."""
    if OLD_SEED_TOOL in text and NEW_SEED_TOOL not in text:
        pattern = re.compile(
            r'^([ \t]*"?data_seed_tool"?[ \t]*=[ \t]*)"scripts/make-macos-data-seed\.py"(.*)$',
            flags=re.MULTILINE,
        )
        patched, count = pattern.subn(rf'\1"scripts/make-macos-combined-seed.py"\2', text)
        if count != 1:
            raise PatchError(
                'board.toml: expected exactly one data_seed_tool = '
                '"scripts/make-macos-data-seed.py" entry in the macOS runtime override, '
                f"found {count}"
            )
        text = patched
    elif NEW_SEED_TOOL not in text:
        raise PatchError(
            'board.toml: expected data_seed_tool = "scripts/make-macos-combined-seed.py"'
        )
    try:
        parsed = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise PatchError(f"board.toml is not valid TOML after data_seed_tool patch: {exc}") from exc
    macos = parsed.get("os_overrides", {}).get("macos-27.3-26C5035r", {})
    tool = macos.get("payload", {}).get("runtime", {}).get("data_seed_tool")
    if tool != "scripts/make-macos-combined-seed.py":
        raise PatchError("board.toml data_seed_tool validation failed")
    fixups = macos.get("payload", {}).get("text_fixups")
    if not isinstance(fixups, list):
        raise PatchError("board.toml: macOS payload has no text_fixups list")
    missing = [entry for entry in MACOS_LAUNCHSERVICES_FIXUPS if entry not in fixups]
    if missing:
        if text.count('"text_fixups" = [') != 1:
            raise PatchError("board.toml: expected exactly one text_fixups array")
        start = text.index('"text_fixups" = [')
        open_bracket = text.index('[', start)
        close_bracket = text.index(']', open_bracket)
        body = text[open_bracket + 1:close_bracket].rstrip()
        if body and not body.endswith(','):
            body += ','
        added = "".join(f'\n  "{entry}",' for entry in missing)
        text = text[:open_bracket + 1] + body + added + "\n" + text[close_bracket:]
    try:
        parsed = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise PatchError(f"board.toml is not valid TOML after LaunchServices fixups: {exc}") from exc
    fixups = parsed.get("os_overrides", {}).get("macos-27.3-26C5035r", {}).get("payload", {}).get("text_fixups")
    if not isinstance(fixups, list) or any(entry not in fixups for entry in MACOS_LAUNCHSERVICES_FIXUPS):
        raise PatchError("board.toml LaunchServices text_fixups validation failed")
    return text


def apply_all(device: Path, unixnu: Path) -> list[tuple[str, str]]:
    device = device.resolve()
    unixnu = unixnu.resolve()
    if not unixnu.is_dir():
        raise PatchError(f"UniXNU core checkout not found: {unixnu}")
    results = [
        ("unixnu-core", apply_patch(unixnu, CORE_PATCH, CORE_FILES)),
        ("darwinboot", apply_patch(unixnu / "drivers/DarwinBoot", DARWINBOOT_PATCH, DARWINBOOT_FILES)),
        ("ram-block", apply_patch(unixnu / "drivers/RamBlock", RAM_PATCH, RAM_FILES)),
        ("unixnu-sheng", apply_patch(device, DEVICE_PATCH, DEVICE_FILES)),
        ("sheng-ufs", apply_patch(device / "drivers/ShengUfs", UFS_PATCH, UFS_FILES)),
    ]
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("device", type=Path, help="UniXNU-sheng checkout")
    parser.add_argument("--unixnu", type=Path, help="UniXNU core checkout (default: sibling UniXNU)")
    args = parser.parse_args(argv)
    unixnu = args.unixnu if args.unixnu else args.device.resolve().parent / "UniXNU"
    try:
        results = apply_all(args.device, unixnu)
    except (PatchError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    for name, status in results:
        print(f"storage-group {name}: {status}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
