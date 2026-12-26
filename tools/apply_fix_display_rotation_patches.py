#!/usr/bin/env python3
"""Apply the macOS runtime-rotation patches for sheng.

Two repositories are touched:
  * UniXNU/drivers/GopFramebuffer/NativeLegacyDisplay.cpp: advertise that the
    framebuffer has no hardware rotation/flip (IOMFBSupportsRotation=false,
    SupportsRotation=false, IOMFBDisableFlip=true) and require full-frame
    single layers.
  * UniXNU-sheng/board.toml: add the QuartzCore
    IOMFBDisplay::use_assembly_surface (26C5035r +0x5de5d24) text fixup so
    rotated/scaled output is GPU-assembled into a 1:1 native surface for
    direct scanout.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import re
import subprocess
import sys
import tomllib

ROOT = Path(__file__).resolve().parents[1]
PATCH_DIR = ROOT / "patches/fix-display-rotation"
DRIVER_PATCH = PATCH_DIR / "gopframebuffer-macos-rotation.patch"
DRIVER_FILES = (Path("NativeLegacyDisplay.cpp"),)
ROTATION_FIXUP = "dyld_shared_cache_arm64e.03,5de5d24,09030037,18000014"
TARGET_SECTION = "os_overrides.macos-27.3-26C5035r.payload"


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


def _section_name(header: str) -> str:
    return "".join(header.replace('"', "").split())


def patch_board_text(text: str) -> str:
    """Add the rotation assembly text fixup to the macOS payload once."""
    if f'"{ROTATION_FIXUP}"' in text:
        return text
    if "text_fixups" not in text:
        return text
    lines = text.splitlines(keepends=True)
    out: list[str] = []
    section = ""
    in_fixups = False
    changed = False
    for raw in lines:
        newline = "\n" if raw.endswith("\n") else ""
        body = raw[:-1] if raw.endswith("\n") else raw
        stripped = body.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            section = _section_name(stripped[1:-1])
            in_fixups = False
        elif section == TARGET_SECTION:
            if not in_fixups and re.match(r'^\s*"?text_fixups"?\s*=\s*\[', body):
                in_fixups = True
            elif in_fixups:
                match = re.match(r'^(\s*)"([^"]+)",\s*$', body)
                if match and match.group(2).startswith("dyld_shared_cache_arm64e.03,5de1134,"):
                    indent = match.group(1)
                    out.append(body + newline)
                    out.append(f'{indent}"{ROTATION_FIXUP}",{newline}')
                    changed = True
                    continue
                if stripped.startswith("]"):
                    in_fixups = False
        out.append(body + newline)
    if not changed:
        raise PatchError("board.toml: macOS text_fixups entry 5de1134 not found")
    patched = "".join(out)
    try:
        parsed = tomllib.loads(patched)
    except tomllib.TOMLDecodeError as exc:
        raise PatchError(f"board.toml is not valid TOML after rotation fixup: {exc}") from exc
    fixups = (
        parsed.get("os_overrides", {})
        .get("macos-27.3-26C5035r", {})
        .get("payload", {})
        .get("text_fixups", [])
    )
    if ROTATION_FIXUP not in fixups:
        raise PatchError("board.toml rotation text fixup validation failed")
    return patched


def apply_board(device: Path) -> str:
    board_path = device / "board.toml"
    if not board_path.is_file():
        raise PatchError(f"board.toml not found under {device}")
    text = board_path.read_text()
    patched = patch_board_text(text)
    if patched == text:
        return "already applied"
    board_path.write_text(patched)
    return "applied"


def apply_all(device: Path, unixnu: Path) -> list[tuple[str, str]]:
    device = device.resolve()
    unixnu = unixnu.resolve()
    driver = unixnu / "drivers/GopFramebuffer"
    return [
        ("gopframebuffer", apply_patch(driver, DRIVER_PATCH, DRIVER_FILES)),
        ("board-fixup", apply_board(device)),
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("device", type=Path, help="UniXNU-sheng checkout")
    parser.add_argument("--unixnu", type=Path, help="UniXNU core checkout (default: sibling UniXNU)")
    args = parser.parse_args(argv)
    unixnu = args.unixnu if args.unixnu is not None else args.device.parent / "UniXNU"
    try:
        results = apply_all(args.device, unixnu)
    except (PatchError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    for name, status in results:
        print(f"display-rotation {name}: {status}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
