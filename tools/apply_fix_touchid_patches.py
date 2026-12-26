#!/usr/bin/env python3
"""Apply the sheng Touch ID (Mesa) daemon patches to UniXNU and UniXNU-sheng.

The daemon speaks the BiometricKit XPC protocol using BiometricSupport's
BiometricKitXPCServer, backed by the existing FPC1020 TA control channel.
The owner launchd cache redirects the stock com.apple.biometrickitd job to
the new /private/var/ngpu/fingerprint/sheng-biometricd daemon, and the kernel
fingerprint probe publishes /arm-io/mesa for MobileGestalt.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
PATCH_DIR = ROOT / "patches/fix-touchid"

DEVICE_FILES = (
    "sheng_fpc_bridge.h",
    "sheng_fpc_bridge.c",
    "sheng_auth_private.h",
    "sheng_auth_alignment.h",
    "sheng_auth_policy.h",
    "sheng_biometricd.m",
    "stubs/BiometricKit.framework/BiometricKit.tbd",
    "stubs/BiometricSupport.framework/BiometricSupport.tbd",
)

PATCHES = (
    (
        "device",
        "unixnu-sheng-build-fingerprint-app-touchid.patch",
        Path("scripts/build-fingerprint-app.py"),
        "sheng-biometricd",
    ),
    (
        "device",
        "unixnu-sheng-fingerprint-ctl-bio-unlock.patch",
        Path("package/ShengFingerprint.h"),
        "SHENG_FP_CTL_BIO_UNLOCKED",
    ),
    (
        "device",
        "unixnu-sheng-fingerprint-probe-mesa.patch",
        Path("package/FingerprintProbe.cpp"),
        "sheng_fingerprint_publish_mesa_node",
    ),
    (
        "aks",
        "applekeystorestate-bio-unlock.patch",
        Path("NativeKeyStoreKeybag.h"),
        "unlockWithBioMaster",
    ),
    (
        "unixnu",
        "unixnu-build-boot-runtime-touchid.patch",
        Path("scripts/build-boot-runtime.py"),
        "fingerprint-launchd-cache",
    ),
    (
        "unixnu",
        "unixnu-check-fingerprint-runtime-host-touchid.patch",
        Path("scripts/check-fingerprint-runtime-host.py"),
        "fingerprint/sheng-biometricd",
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


def apply_patch(repo: Path, patch: Path, expected: tuple[Path, ...]) -> str:
    if not repo.is_dir():
        raise PatchError(f"patch target directory not found: {repo}")
    for rel in expected:
        if not (repo / rel).is_file():
            raise PatchError(f"patch target file not found: {repo / rel}")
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
    raise PatchError(f"patch does not apply cleanly to {repo}: {patch}\n{check.stderr.strip()}")


def copy_device_files(device: Path, marker: str) -> list[str]:
    """Copy the new bridge/daemon sources into scripts/fp (idempotent)."""
    target_dir = device / "scripts/fp"
    if not target_dir.is_dir():
        raise PatchError(f"device scripts/fp directory not found: {target_dir}")
    written: list[str] = []
    for rel in DEVICE_FILES:
        source = PATCH_DIR / rel
        if not source.is_file():
            raise PatchError(f"missing Touch ID source: {source}")
        destination = target_dir / rel
        destination.parent.mkdir(parents=True, exist_ok=True)
        data = source.read_bytes()
        if not destination.is_file() or destination.read_bytes() != data:
            destination.write_bytes(data)
            written.append(rel)
    # Guard against a broken partial copy.
    for required in ("sheng_biometricd.m", "sheng_fpc_bridge.c"):
        if not (target_dir / required).is_file():
            raise PatchError(f"Touch ID source missing after copy: {target_dir / required}")
    del marker
    return written


def apply(device: Path, unixnu: Path | None = None) -> dict:
    device = device.resolve()
    if unixnu is None:
        unixnu = device.parent / "UniXNU"
    unixnu = unixnu.resolve()
    written = copy_device_files(device, "sheng_biometricd")
    applied: list[str] = []
    aks = unixnu / "drivers/AppleKeyStoreState"
    for repo_key, patch_name, expected, marker in PATCHES:
        repo = device if repo_key == "device" else aks if repo_key == "aks" else unixnu
        patch = PATCH_DIR / patch_name
        status = apply_patch(repo, patch, (expected,))
        applied.append(f"{patch_name}: {status}")
        target = repo / expected
        marker_file = target if marker in target.read_text() else repo / "NativeKeyStoreEvents.cpp"
        if marker not in marker_file.read_text():
            # git apply says already applied but the expected marker is absent.
            raise PatchError(f"{target} lacks expected marker {marker!r} after {patch_name}")
    return {"written": written, "patches": applied}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("device", type=Path, help="UniXNU-sheng checkout")
    parser.add_argument("--unixnu", type=Path, help="UniXNU core checkout (default: sibling)")
    args = parser.parse_args(argv)
    try:
        report = apply(args.device, args.unixnu)
    except (PatchError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(f"touchid: copied {len(report['written'])} file(s); " + "; ".join(report["patches"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
