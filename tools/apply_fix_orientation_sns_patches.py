#!/usr/bin/env python3
"""Apply the kernel ADSP SNS orientation infrastructure patch to a UniXNU-sheng checkout.

The patch adds ShengOrientCore.h (SNS device_orient/accel decoder and 4-way
orientation debounce filter), ShengOrient.c (QRTR SNS subscription and publish),
ShengOrientRegistry.cpp (IODeviceTree:/chosen ShengOrient/ShengOrientSeq), a
host test and checker, and wires them into ShengQrtr and the macOS build.
patch_board_text() enables orient=1 in the macOS kernel arguments.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import re
import subprocess
import sys
import tomllib

ROOT = Path(__file__).resolve().parents[1]
PATCH_DIR = ROOT / "patches/fix-orientation-sns"
PATCH = PATCH_DIR / "unixnu-sheng-orientation-sns.patch"
EXPECTED_FILES = (
    Path("package/ShengQrtr.c"),
    Path("scripts/build-gop-legacy-display-27.py"),
)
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


def _section_name(header: str) -> str:
    return "".join(header.replace('"', "").split())


def patch_board_text(text: str) -> str:
    """Enable orient=1 in the macOS override payload kernel_args list.

    Boards without that list (for example minimal unit-test fixtures) are left
    unchanged.  On a real sheng board.toml the entry is appended once and the
    resulting TOML is validated.
    """
    lines = text.splitlines(keepends=True)
    out: list[str] = []
    section = ""
    found = 0
    changed = False
    for raw in lines:
        newline = "\n" if raw.endswith("\n") else ""
        body = raw[:-1] if raw.endswith("\n") else raw
        stripped = body.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            section = _section_name(stripped[1:-1])
        elif section == TARGET_SECTION:
            match = re.match(r'^(\s*"?kernel_args"?\s*=\s*\[)(.*)(\].*)$', body)
            if match:
                found += 1
                if found > 1:
                    raise PatchError("board.toml: duplicate macOS payload kernel_args")
                content = match.group(2)
                if '"orient=1"' not in content:
                    trimmed = content.rstrip()
                    if trimmed.strip():
                        body = match.group(1) + trimmed + ', "orient=1"' + match.group(3)
                    else:
                        body = match.group(1) + '"orient=1"' + match.group(3)
                    changed = True
        out.append(body + newline)
    if not changed:
        return text
    patched = "".join(out)
    try:
        parsed = tomllib.loads(patched)
    except tomllib.TOMLDecodeError as exc:
        raise PatchError(f"board.toml is not valid TOML after orient=1 patch: {exc}") from exc
    kernel_args = (
        parsed.get("os_overrides", {})
        .get("macos-27.3-26C5035r", {})
        .get("payload", {})
        .get("kernel_args", [])
    )
    if "orient=1" not in kernel_args:
        raise PatchError("board.toml orient=1 validation failed")
    return patched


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
