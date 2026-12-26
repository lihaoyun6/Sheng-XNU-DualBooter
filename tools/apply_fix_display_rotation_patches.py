#!/usr/bin/env python3
"""Apply the macOS runtime-rotation and display-shape patches for sheng.

Two repositories are touched:
  * UniXNU/drivers/GopFramebuffer/NativeLegacyDisplay.cpp: advertise that the
    framebuffer has no hardware rotation/flip (IOMFBSupportsRotation=false,
    SupportsRotation=false, IOMFBDisableFlip=true) and require full-frame
    single layers.
  * UniXNU-sheng/board.toml: add the QuartzCore use_assembly_surface text fixup
    (26C5035r +0x5de5d24) for direct scanout of rotated/scaled output, the
    CoreUI display-shape fixups (part=9 Dynamic Island suppression) and the
    non-occluded rounded-display ADT properties.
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
TEXT_FIXUPS = (
    ROTATION_FIXUP,
    "dyld_shared_cache_arm64e.03,6fcd28c,3f270071,3f230071",
    "dyld_shared_cache_arm64e.03,6fcd7b4,400900b4,4a000014",
)
PRODUCT_U32 = {
    "artwork-device-subtype": 1986,
    "partially-occluded-display": 0,
    "has-round-cornered-mac-display": 1,
}
TARGET_SECTION = "os_overrides.macos-27.3-26C5035r.payload"
PRODUCT_SECTION = "adt.product.u32"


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


def _line_end(raw: str) -> tuple[str, str]:
    if raw.endswith("\n"):
        return raw[:-1], "\n"
    return raw, ""


def _patch_fixups(text: str) -> str:
    if "text_fixups" not in text:
        return text
    lines = text.splitlines(keepends=True)
    out: list[str] = []
    section = ""
    in_fixups = False
    entry_indent = "  "
    saw_anchor = False
    for raw in lines:
        body, newline = _line_end(raw)
        stripped = body.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            section = _section_name(stripped[1:-1])
            in_fixups = False
        elif section == TARGET_SECTION:
            if not in_fixups and re.match(r'^\s*"?text_fixups"?\s*=\s*\[', body):
                in_fixups = True
                if "]" in body:
                    in_fixups = False
            elif in_fixups:
                match = re.match(r'^(\s*)"([^"]+)",\s*$', body)
                if match:
                    entry_indent = match.group(1) or entry_indent
                    out.append(body + newline)
                    if match.group(2).startswith("dyld_shared_cache_arm64e.03,5de1134,"):
                        for fixup in TEXT_FIXUPS:
                            if f'"{fixup}"' not in text:
                                out.append(f'{entry_indent}"{fixup}",{newline}')
                        saw_anchor = True
                    continue
                if stripped.startswith("]"):
                    in_fixups = False
        out.append(body + newline)
    patched = "".join(out)
    if any(f'"{fixup}"' not in text for fixup in TEXT_FIXUPS) and not saw_anchor:
        raise PatchError("board.toml: macOS text_fixups anchor entry 5de1134 not found")
    return patched


def _has_section(text: str, target: str) -> bool:
    for raw in text.splitlines():
        body, _ = _line_end(raw)
        stripped = body.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            if _section_name(stripped[1:-1]) == target:
                return True
    return False


def _patch_product_u32(text: str) -> str:
    if not _has_section(text, PRODUCT_SECTION):
        return text
    lines = text.splitlines(keepends=True)
    # Locate the [adt.product.u32] section block.
    start = -1
    end = len(lines)
    for i, raw in enumerate(lines):
        body, _ = _line_end(raw)
        stripped = body.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            name = _section_name(stripped[1:-1])
            if start >= 0:
                end = i
                break
            if name == PRODUCT_SECTION:
                start = i
    if start < 0:
        return text
    seen: set[str] = set()
    for i in range(start + 1, end):
        body, _ = _line_end(lines[i])
        match = re.match(r'^(\s*)"?([A-Za-z0-9_-]+)"?\s*=\s*(-?\d+)(.*)$', body)
        if not match or match.group(2) not in PRODUCT_U32:
            continue
        key = match.group(2)
        seen.add(key)
        desired = PRODUCT_U32[key]
        if int(match.group(3)) != desired:
            lines[i] = f'{match.group(1)}"{key}" = {desired}{match.group(4)}\n'
    missing = [f'  "{key}" = {value}\n' for key, value in PRODUCT_U32.items() if key not in seen]
    if missing:
        insert_at = end
        while insert_at > start + 1 and not lines[insert_at - 1].strip():
            insert_at -= 1
        if insert_at > 0 and not lines[insert_at - 1].endswith("\n"):
            lines[insert_at - 1] += "\n"
        lines[insert_at:insert_at] = missing
    return "".join(lines)


def patch_board_text(text: str) -> str:
    """Add the rotation/CoreUI fixups and non-occluded display properties."""
    patched = _patch_product_u32(_patch_fixups(text))
    if patched == text:
        return text
    try:
        parsed = tomllib.loads(patched)
    except tomllib.TOMLDecodeError as exc:
        raise PatchError(f"board.toml is not valid TOML after display patches: {exc}") from exc
    if "text_fixups" in text:
        fixups = (
            parsed.get("os_overrides", {})
            .get("macos-27.3-26C5035r", {})
            .get("payload", {})
            .get("text_fixups", [])
        )
        for fixup in TEXT_FIXUPS:
            if fixup not in fixups:
                raise PatchError(f"board.toml display text fixup validation failed: {fixup}")
    if _has_section(text, PRODUCT_SECTION):
        try:
            values = parsed["adt"]["product"]["u32"]
        except KeyError as exc:
            raise PatchError(f"board.toml: missing {PRODUCT_SECTION}") from exc
        for key, value in PRODUCT_U32.items():
            if values.get(key) != value:
                raise PatchError(f"board.toml: {key} validation failed")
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


def apply_all(unixnu: Path, device: Path | None = None) -> list[tuple[str, str]]:
    unixnu = unixnu.resolve()
    driver = unixnu / "drivers/GopFramebuffer"
    results = [("gopframebuffer", apply_patch(driver, DRIVER_PATCH, DRIVER_FILES))]
    if device is not None:
        results.append(("board-fixup", apply_board(device)))
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("unixnu", type=Path, help="UniXNU core checkout")
    parser.add_argument("--device", type=Path, help="optional UniXNU-sheng checkout; also patch board.toml")
    args = parser.parse_args(argv)
    try:
        results = apply_all(args.unixnu, args.device)
    except (PatchError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    for name, status in results:
        print(f"display-rotation {name}: {status}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
