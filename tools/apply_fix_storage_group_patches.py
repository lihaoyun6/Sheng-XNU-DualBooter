#!/usr/bin/env python3
"""Apply the v1 cross-container volume-group XNU patch to a UniXNU checkout.

The owner Data seed is the original Data-only DBRDISK1 v1 image
(scripts/make-macos-data-seed.py).  The System root is the separate SystemOS
cryptex; the XNU patch mirrors shared capacity and synthesizes the virtual
System/Data APFS volume group at the IOKit userland boundary.

patch_unixnu_sheng.py calls patch_board_text() to keep board.toml on the v1
Data-only seed builder; this helper is idempotent.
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

CORE_FILES = (
    Path("scripts/make-macos-data-seed.py"),
    Path("profiles/os/macos-27.3-26C5035r/patches/xnu-12377/macos-owner-volume-group.patch"),
)

DATA_SEED_TOOL = "scripts/make-macos-data-seed.py"
SIP_DEBUG_SECTION = '["adt"."chosen"."asmb"."u64"]\n"lp-sip0" = 4\n'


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


def patch_sip_debug_board_text(text: str) -> str:
    """Enable CSR_ALLOW_TASK_FOR_PID (0x4) in the ADT local boot policy."""
    try:
        parsed = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise PatchError(f"board.toml is not valid TOML before SIP debug patch: {exc}") from exc
    asmb = parsed.get("adt", {}).get("chosen", {}).get("asmb", {})
    u64 = asmb.get("u64", {}) if isinstance(asmb, dict) else {}
    current = u64.get("lp-sip0") if isinstance(u64, dict) else None
    if current == 4:
        return text
    if current is not None:
        raise PatchError(
            f"board.toml adt.chosen.asmb.u64.lp-sip0 is {current!r}; refusing to override"
        )
    if isinstance(asmb, dict) and "u64" in asmb:
        raise PatchError(
            "board.toml has adt.chosen.asmb.u64 without lp-sip0; refusing to add a duplicate table"
        )
    patched = text
    if patched and not patched.endswith("\n"):
        patched += "\n"
    if patched and not patched.endswith("\n\n"):
        patched += "\n"
    patched += SIP_DEBUG_SECTION
    try:
        parsed = tomllib.loads(patched)
    except tomllib.TOMLDecodeError as exc:
        raise PatchError(f"board.toml is not valid TOML after SIP debug patch: {exc}") from exc
    if parsed.get("adt", {}).get("chosen", {}).get("asmb", {}).get("u64", {}).get("lp-sip0") != 4:
        raise PatchError("board.toml lp-sip0 debug validation failed")
    return patched


def patch_board_text(text: str) -> str:
    """Restore board.toml to the v1 Data-only seed builder and allow task_for_pid debug."""
    pattern = re.compile(
        r'^([ \t]*"?data_seed_tool"?[ \t]*=[ \t]*)"scripts/make-macos-(?:combined|data)-seed\.py"(.*)$',
        flags=re.MULTILINE,
    )
    patched, count = pattern.subn(rf'\1"{DATA_SEED_TOOL}"\2', text)
    if count != 1:
        raise PatchError(
            'board.toml: expected exactly one data_seed_tool entry in the macOS runtime override, '
            f"found {count}"
        )
    try:
        parsed = tomllib.loads(patched)
    except tomllib.TOMLDecodeError as exc:
        raise PatchError(f"board.toml is not valid TOML after data_seed_tool restore: {exc}") from exc
    macos = parsed.get("os_overrides", {}).get("macos-27.3-26C5035r", {})
    tool = macos.get("payload", {}).get("runtime", {}).get("data_seed_tool")
    if tool != DATA_SEED_TOOL:
        raise PatchError("board.toml data_seed_tool validation failed")
    patched = patch_sip_debug_board_text(patched)
    return patched


def apply_all(device: Path, unixnu: Path) -> list[tuple[str, str]]:
    unixnu = unixnu.resolve()
    if not unixnu.is_dir():
        raise PatchError(f"UniXNU core checkout not found: {unixnu}")
    return [("unixnu-core", apply_patch(unixnu, CORE_PATCH, CORE_FILES))]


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
