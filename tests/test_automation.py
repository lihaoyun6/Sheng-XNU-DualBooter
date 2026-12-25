#!/usr/bin/env python3
"""Host tests for the unixnu dual-boot automation scripts and workflow."""
from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import tempfile
import tomllib
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import apply_fix_lock_state_patches as lock_patches  # noqa: E402
import patch_unixnu_sheng as patch  # noqa: E402

# Representative of the latest UniXNU-sheng board.toml layout: the top-level
# payload runtime uses a bare key while the macOS override is quoted.
BOARD_TOML = """\
schema_version = 2

["board"]
name = "sheng"

["userdata"]
"first_lba" = 3094592
"last_lba" = 64007162
"lba_bytes" = 4096

[payload.runtime]
data_gib = 215

["os_overrides"."macos-27.3-26C5035r"."payload"."runtime"]
# keep this comment
"data_gib" = 210
"""

ROOT_LAYOUT_H = """\
static bool findRootLayout (RootLayout *layout, const char **why)
{
  static const char wanted[] = "userdata";
  for (unsigned c = 0; c < sizeof (wanted); c++) {
  }
}
"""


def make_device(base: Path) -> Path:
    device = base / "device"
    (device / "drivers/ShengUfs").mkdir(parents=True)
    (device / "board.toml").write_text(BOARD_TOML)
    (device / "drivers/ShengUfs/RootLayout.h").write_text(ROOT_LAYOUT_H)
    return device


def reference_geometry(first: int, last: int, sector: int, gib: int) -> tuple[int, int]:
    """Same arithmetic as UniXNU/scripts/dual_sys/gpt.py GPT.split for whole GiB."""
    mib = 1 << 20
    align = mib // sector
    end = (last + 1) // align * align - 1
    start = end + 1 - gib * (1 << 30) // sector
    return start, end


class PatchUnixnuShengTests(unittest.TestCase):
    def test_geometry_and_patch_match_latest_board(self) -> None:
        for gib in (64, 128, 192):
            with tempfile.TemporaryDirectory() as tmp:
                device = make_device(Path(tmp))
                report = patch.apply_patch(device, gib)
                start, end = reference_geometry(3094592, 64007162, 4096, gib)
                self.assertEqual(report["unixnu_first_lba"], start)
                self.assertEqual(report["unixnu_last_lba"], end)
                self.assertEqual(report["unixnu_bytes"], gib << 30)
                self.assertEqual(report["new_userdata_end_lba"], start - 1)
                self.assertEqual(report["data_gib"], gib - 20)

                board = tomllib.loads((device / "board.toml").read_text())
                self.assertEqual(board["userdata"]["first_lba"], start)
                self.assertEqual(board["userdata"]["last_lba"], end)
                self.assertEqual(board["payload"]["runtime"]["data_gib"], gib - 20)
                macos = board["os_overrides"]["macos-27.3-26C5035r"]["payload"]["runtime"]
                self.assertEqual(macos["data_gib"], gib - 20)
                self.assertEqual(board["board"]["name"], "sheng")

                header = (device / "drivers/ShengUfs/RootLayout.h").read_text()
                self.assertIn('static const char wanted[] = "unixnu";', header)
                self.assertNotIn('static const char wanted[] = "userdata";', header)

    def test_explicit_data_gib(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            device = make_device(Path(tmp))
            report = patch.apply_patch(device, 128, data_gib=100)
            self.assertEqual(report["data_gib"], 100)
            board = tomllib.loads((device / "board.toml").read_text())
            self.assertEqual(board["payload"]["runtime"]["data_gib"], 100)

    def test_rejects_invalid_sizes_without_modifying_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            device = make_device(Path(tmp))
            for kwargs in (
                {"partition_gib": 63},
                {"partition_gib": 32},
                {"partition_gib": 256},
                {"partition_gib": 64, "data_gib": 45},
                {"partition_gib": 64, "data_gib": 7},
            ):
                with self.assertRaises(patch.PatchError):
                    patch.apply_patch(device, **kwargs)
                self.assertEqual((device / "board.toml").read_text(), BOARD_TOML)
                self.assertEqual((device / "drivers/ShengUfs/RootLayout.h").read_text(), ROOT_LAYOUT_H)

    def test_refuses_to_repatch_and_root_layout_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            device = make_device(Path(tmp))
            patch.apply_patch(device, 128)
            with self.assertRaises(patch.PatchError):
                patch.apply_patch(device, 128)
            header = (device / "drivers/ShengUfs/RootLayout.h").read_text()
            self.assertEqual(patch.patch_root_layout_text(header), header)

    def test_rejects_missing_or_duplicate_root_layout_line(self) -> None:
        with self.assertRaises(patch.PatchError):
            patch.patch_root_layout_text("no wanted line here")
        with self.assertRaises(patch.PatchError):
            patch.patch_root_layout_text(
                'static const char wanted[] = "userdata";\n'
                'static const char wanted[] = "userdata";\n'
            )


class WorkflowAndScriptChecks(unittest.TestCase):
    def test_workflow_inputs_and_artifacts(self) -> None:
        text = (ROOT / ".github/workflows/package.yml").read_text()
        self.assertIn("macos_partition_gib:", text)
        self.assertIn('default: "128"', text)
        self.assertIn("required: true", text)
        self.assertIn("repository: UniXNU/UniXNU-sheng", text)
        self.assertIn("ref: main", text)
        self.assertIn("tools/patch_unixnu_sheng.py", text)
        self.assertNotIn("--device-dir", text)
        self.assertIn('args=(device --partition-gib "$MACOS_PARTITION_GIB"', text)
        self.assertIn("tools/build_dualboot_images.py", text)
        self.assertIn("name: installation-seed-", text)
        self.assertIn("name: images-", text)
        self.assertIn("name: dualboot-images-", text)
        self.assertIn("path: dualboot-images/", text)
        self.assertIn("porting-inputs/boot.img", text)
        self.assertIn("-lt 64", text)
        self.assertIn(">= 64", text)

    def test_local_scripts_exist_and_reference_tools(self) -> None:
        build = (ROOT / "scripts/build-dualboot.sh").read_text()
        self.assertIn("scripts/fetch-unixnu-sheng.sh", build)
        self.assertIn("tools/patch_unixnu_sheng.py", build)
        self.assertIn("scripts/package.sh", build)
        self.assertIn("tools/build_dualboot_images.py", build)
        self.assertIn('tools/apply_fix_lock_state_patches.py" "$DEVICE" "$UNIXNU_PATH"', build)
        self.assertTrue((ROOT / "scripts/fetch-unixnu-sheng.sh").is_file())

    def test_lock_state_patches_wired_and_apply_idempotently(self) -> None:
        for name in (
            "unixnu-sheng-keybag-calendar-time.patch",
            "applekeystorestate-verify-unlock.patch",
        ):
            self.assertTrue((ROOT / "patches/fix-lock-state" / name).is_file())

        def init_repo(directory: Path) -> None:
            subprocess.run(["git", "-C", str(directory), "init", "-q"], check=True)
            subprocess.run(["git", "-C", str(directory), "add", "-A"], check=True)
            subprocess.run(
                [
                    "git", "-C", str(directory),
                    "-c", "user.name=test", "-c", "user.email=test@example.com",
                    "commit", "-qm", "init",
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            device = root / "device"
            unixnu = root / "UniXNU"
            aks = unixnu / "drivers/AppleKeyStoreState"
            (device / "package").mkdir(parents=True)
            (device / "drivers/ShengUfs").mkdir(parents=True)
            (device / "board.toml").write_text(BOARD_TOML)
            (device / "drivers/ShengUfs/RootLayout.h").write_text(ROOT_LAYOUT_H)
            (device / "package/KeyStoreProbe.cpp").write_text(
                """\
int native_aks_keybag_copyin(uint64_t uaddr, void *dst, size_t len) { return 0; }
uint64_t native_aks_keybag_now_seconds(void) {
    clock_sec_t sec = 0;
    clock_nsec_t nsec = 0;
    clock_get_system_nanotime(&sec, &nsec);
    return static_cast<uint64_t>(sec);
}
void *native_aks_keybag_alloc_scratch(size_t bytes) {
"""
            )
            aks.mkdir(parents=True)
            (aks / "NativeKeyStoreEvents.cpp").write_text(
                """\
        case kSelVerifyPassword: {
            if (!derived) {
                rc = kIOReturnBadArgument;
                break;
            }
            KeybagLockGuard guard;
            rc = static_cast<IOReturn>(gKeybag.verifyWithPrepared(prep, cb));
            break;
        }
        case kSelSaveBag: {
"""
            )
            init_repo(device)
            init_repo(aks)

            report = patch.apply_patch(device, 128)
            self.assertEqual(report["data_gib"], 108)
            ksp = (device / "package/KeyStoreProbe.cpp").read_text()
            self.assertIn("clock_get_calendar_nanotime(&sec, &nsec);", ksp)
            self.assertNotIn("clock_get_system_nanotime(&sec, &nsec);", ksp)
            events = (aks / "NativeKeyStoreEvents.cpp").read_text()
            self.assertIn("gKeybag.unlockWithPrepared(prep, cb)", events)
            self.assertIn("__atomic_store_n(&gSoftDeviceLocked, 0u, __ATOMIC_RELEASE);", events)
            self.assertNotIn("gKeybag.verifyWithPrepared(prep, cb)", events)
            self.assertEqual(lock_patches.main([str(device), str(unixnu)]), 0)

    def test_vroot_table_hash_matches_manifest_format(self) -> None:
        sys.path.insert(0, str(ROOT / "tools"))
        import hashlib
        import io
        import struct
        import make_unixnu_root as root

        raw = bytes(range(256)) * 40  # 10240 bytes: 2 full blocks + partial block
        expected_table = b"".join(
            hashlib.sha256(raw[i : i + 4096]).digest() for i in range(0, len(raw), 4096)
        )
        sink = io.BytesIO()
        total, count, image_sha, table_sha = root.hash_chunks([raw[:1000], raw[1000:], b""], sink)
        self.assertEqual(total, len(raw))
        self.assertEqual(count, 3)
        self.assertEqual(image_sha, hashlib.sha256(raw).hexdigest())
        self.assertEqual(table_sha, hashlib.sha256(expected_table).hexdigest())
        self.assertEqual(sink.getvalue(), expected_table)

        header = struct.pack(
            "<8s4I2Q16s32s32s32sQ",
            b"VROOT01\0", 1, 160, 4096, 0, len(raw), count,
            b"\x11" * 16, hashlib.sha256(raw).digest(),
            hashlib.sha256(expected_table).digest(), b"\x22" * 32, 1,
        ) + b"\0" * 384
        parsed = root.parse_header(header)
        self.assertEqual(parsed["image_bytes"], len(raw))
        self.assertEqual(parsed["block_count"], count)
        self.assertEqual(parsed["image_sha256"], image_sha)
        self.assertEqual(parsed["table_sha256"], table_sha)
        self.assertEqual(root.DEFAULT_PARTITION_GIB, 128)
        self.assertEqual(root.MIN_PARTITION_GIB, 64)
        self.assertEqual(root.partition_bytes(128), 128 << 30)
        self.assertEqual(root.partition_bytes(64), 64 << 30)
        with self.assertRaises(SystemExit):
            root.partition_bytes(63)
        self.assertIn("--raw", (ROOT / "tools/make_unixnu_root.py").read_text())


if __name__ == "__main__":
    unittest.main()
