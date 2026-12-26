#!/usr/bin/env python3
"""Build and ad-hoc sign the arm64 macOS Sheng Orientation reader and rotation agent."""
from __future__ import annotations

import argparse
import plistlib
from pathlib import Path
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "tools/orientation-app/ShengOrientation.m"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "out/orientation-app/Sheng Orientation.app")
    args = parser.parse_args()
    app = args.output.resolve()
    if app.exists():
        shutil.rmtree(app)
    macos = app / "Contents/MacOS"
    macos.mkdir(parents=True)
    executable = macos / "ShengOrientation"
    flags = [
        "xcrun", "--sdk", "macosx", "clang",
        "-arch", "arm64", "-mmacosx-version-min=13.0",
        "-fobjc-arc", "-O2", "-Wall", "-Wextra", "-Werror",
        "-framework", "Cocoa", "-framework", "IOKit", "-framework", "CoreGraphics",
        str(SOURCE), "-o", str(executable),
    ]
    subprocess.run(flags, check=True)
    info = {
        "CFBundleInfoDictionaryVersion": "6.0",
        "CFBundleIdentifier": "org.unixnu.sheng.orientation",
        "CFBundleName": "Sheng Orientation",
        "CFBundleDisplayName": "Sheng Orientation",
        "CFBundleExecutable": "ShengOrientation",
        "CFBundlePackageType": "APPL",
        "CFBundleVersion": "2",
        "CFBundleShortVersionString": "2.0",
        "LSMinimumSystemVersion": "13.0",
        "NSHighResolutionCapable": True,
        "NSPrincipalClass": "NSApplication",
    }
    (app / "Contents/Info.plist").write_bytes(plistlib.dumps(info))
    subprocess.run([
        "codesign", "--force", "--sign", "-", "--pagesize", "16384",
        "--identifier", "org.unixnu.sheng.orientation", str(app),
    ], check=True)
    subprocess.run(["codesign", "--verify", "--strict", "--deep", str(app)], check=True)
    print(app)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
