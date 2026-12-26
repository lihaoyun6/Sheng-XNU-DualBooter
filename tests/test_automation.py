#!/usr/bin/env python3
"""Host tests for the unixnu dual-boot automation scripts and workflow."""
from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import tempfile
import tomllib
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import apply_fix_battery_stats_patches as battery_patches  # noqa: E402
import apply_fix_watchdog_policy_patches as watchdog_patches  # noqa: E402
import apply_fix_lock_state_patches as lock_patches  # noqa: E402
import apply_fix_storage_group_patches as storage_patches  # noqa: E402
import apply_fix_next_boot_patches as next_boot_patches  # noqa: E402
import apply_fix_location_patches as location_patches  # noqa: E402
import apply_fix_powerlog_after_unlock_patches as powerlog_patches  # noqa: E402
import apply_fix_camera_privacy_led_patches as camera_led_patches  # noqa: E402
import apply_fix_camera_color_patches as camera_color_patches  # noqa: E402
import apply_fix_audio_hal_split_patches as audio_hal_patches  # noqa: E402
import apply_fix_orientation_sns_patches as orientation_patches  # noqa: E402
import apply_fix_display_rotation_patches as display_rotation_patches  # noqa: E402
import apply_fix_touchid_patches as touchid_patches  # noqa: E402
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
"data_seed_tool" = "scripts/make-macos-data-seed.py"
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
    def setUp(self) -> None:
        patcher = mock.patch.object(battery_patches, "main", return_value=0)
        self._battery_patch_main = patcher.start()
        self.addCleanup(patcher.stop)
        camera_led_patcher = mock.patch.object(camera_led_patches, "main", return_value=0)
        self._camera_led_patch_main = camera_led_patcher.start()
        self.addCleanup(camera_led_patcher.stop)
        camera_color_patcher = mock.patch.object(camera_color_patches, "main", return_value=0)
        self._camera_color_patch_main = camera_color_patcher.start()
        self.addCleanup(camera_color_patcher.stop)
        audio_hal_patcher = mock.patch.object(audio_hal_patches, "main", return_value=0)
        self._audio_hal_patch_main = audio_hal_patcher.start()
        self.addCleanup(audio_hal_patcher.stop)
        orientation_patcher = mock.patch.object(orientation_patches, "main", return_value=0)
        self._orientation_patch_main = orientation_patcher.start()
        self.addCleanup(orientation_patcher.stop)
        display_rotation_patcher = mock.patch.object(display_rotation_patches, "main", return_value=0)
        self._display_rotation_patch_main = display_rotation_patcher.start()
        self.addCleanup(display_rotation_patcher.stop)
        watchdog_patcher = mock.patch.object(watchdog_patches, "main", return_value=0)
        self._watchdog_patch_main = watchdog_patcher.start()
        self.addCleanup(watchdog_patcher.stop)
        storage_patcher = mock.patch.object(storage_patches, "main", return_value=0)
        self._storage_patch_main = storage_patcher.start()
        self.addCleanup(storage_patcher.stop)
        next_boot_patcher = mock.patch.object(next_boot_patches, "main", return_value=0)
        self._next_boot_patch_main = next_boot_patcher.start()
        self.addCleanup(next_boot_patcher.stop)
        location_patcher = mock.patch.object(location_patches, "main", return_value=0)
        self._location_patch_main = location_patcher.start()
        self.addCleanup(location_patcher.stop)
        powerlog_patcher = mock.patch.object(powerlog_patches, "main", return_value=0)
        self._powerlog_patch_main = powerlog_patcher.start()
        self.addCleanup(powerlog_patcher.stop)
        touchid_patcher = mock.patch.object(touchid_patches, "main", return_value=0)
        self._touchid_patch_main = touchid_patcher.start()
        self.addCleanup(touchid_patcher.stop)
        lock_device_patcher = mock.patch.object(lock_patches, "apply_device_patch", return_value="applied")
        self._lock_device_patch = lock_device_patcher.start()
        self.addCleanup(lock_device_patcher.stop)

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
                self.assertEqual(macos["data_seed_tool"], "scripts/make-macos-data-seed.py")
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

    def test_apply_patch_invokes_battery_patch_helper(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            device = make_device(Path(tmp))
            patch.apply_patch(device, 128)
            self._battery_patch_main.assert_called_once_with([str(device.resolve())])
            self._camera_led_patch_main.assert_called_once_with([str(device.resolve())])
            self._camera_color_patch_main.assert_called_once_with([str(device.resolve())])
            self._audio_hal_patch_main.assert_called_once_with([str(device.resolve())])
            self._orientation_patch_main.assert_called_once_with([str(device.resolve())])
            self._display_rotation_patch_main.assert_called_once_with(
                [str((Path(tmp) / "UniXNU").resolve())]
            )
            self._watchdog_patch_main.assert_called_once_with([str(device.resolve())])
            self._storage_patch_main.assert_called_once_with(
                [str(device.resolve()), "--unixnu", str((Path(tmp) / "UniXNU").resolve())]
            )
            self._powerlog_patch_main.assert_called_once_with([str((Path(tmp) / "UniXNU").resolve())])
            self._next_boot_patch_main.assert_called_once_with([str(device.resolve())])
            self._location_patch_main.assert_called_once_with([str(device.resolve())])
            self._lock_device_patch.assert_called_once_with(device.resolve())

    def test_apply_patch_accepts_custom_unixnu_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            device = make_device(base)
            custom = base / "custom-unixnu"
            (custom / "drivers/AppleKeyStoreState").mkdir(parents=True)
            (custom / "drivers/AppleKeyStoreState/NativeKeyStoreEvents.cpp").write_text("// test\n")
            with mock.patch.object(lock_patches, "main", return_value=0) as lock_main:
                patch.apply_patch(device, 128, unixnu_dir=custom)
                lock_main.assert_called_once_with([str(custom.resolve())])
            self._storage_patch_main.assert_called_once_with(
                [str(device.resolve()), "--unixnu", str(custom.resolve())]
            )
            self._powerlog_patch_main.assert_called_once_with([str(custom.resolve())])
            self._display_rotation_patch_main.assert_called_once_with([str(custom.resolve())])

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
        self.assertIn('tools/apply_fix_lock_state_patches.py" "$UNIXNU_PATH"', build)
        self.assertIn('--unixnu "$UNIXNU_PATH"', build)
        self.assertTrue((ROOT / "scripts/fetch-unixnu-sheng.sh").is_file())

    def test_lock_state_patches_wired_and_apply_idempotently(self) -> None:
        patch_file = ROOT / "patches/fix-lock-state/applekeystorestate-pr11.patch"
        self.assertTrue(patch_file.is_file())
        self.assertFalse((ROOT / "patches/fix-lock-state/applekeystorestate-verify-unlock.patch").exists())
        self.assertFalse((ROOT / "patches/fix-lock-state/unixnu-sheng-keybag-calendar-time.patch").exists())
        patch_text = patch_file.read_text()
        for marker in (
            "args->scalarInput[2] != 0",
            "args->scalarInput[4] != 0",
            "mapVersion1Class",
            "classAvailable",
            "native_aks_caller_uid",
            "native_aks_user_passcode_kernel",
            "native_aks_list_passcode_users_kernel",
            "kUserOpSet",
            "kSlotVersionUsers",
            "hasUsers",
        ):
            self.assertIn(marker, patch_text)
        build = (ROOT / "scripts/build-dualboot.sh").read_text()
        self.assertNotIn('apply_fix_lock_state_patches.py" "$DEVICE"', build)
        self.assertIn(
            "lock_patches.main([str(unixnu_dir)])",
            (ROOT / "tools/patch_unixnu_sheng.py").read_text(),
        )
        self.assertIn(
            "lock_patches.apply_device_patch(device_dir)",
            (ROOT / "tools/patch_unixnu_sheng.py").read_text(),
        )
        device_patch_file = ROOT / "patches/fix-lock-state/unixnu-sheng-aks-caller-uid.patch"
        self.assertTrue(device_patch_file.is_file())
        device_patch_text = device_patch_file.read_text()
        for marker in (
            "diff --git a/package/KeyStoreProbe.cpp b/package/KeyStoreProbe.cpp",
            'extern "C" unsigned kauth_getuid(void);',
            "uint32_t native_aks_caller_uid(void) { return kauth_getuid(); }",
        ):
            self.assertIn(marker, device_patch_text)

        def init_repo(directory: Path, files: dict[str, str]) -> None:
            directory.mkdir(parents=True, exist_ok=True)
            for rel, text in files.items():
                target = directory / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(text)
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
            repo = root / "repo"
            init_repo(repo, {"NativeKeyStoreEvents.cpp": "line1\nline2\n", "NativeKeyStoreKeybag.h": "h1\n"})
            mini = root / "mini.patch"
            mini.write_text(
                """\
diff --git a/NativeKeyStoreEvents.cpp b/NativeKeyStoreEvents.cpp
--- a/NativeKeyStoreEvents.cpp
+++ b/NativeKeyStoreEvents.cpp
@@ -1,2 +1,2 @@
 line1
-line2
+line2-patched
"""
            )
            self.assertEqual(
                lock_patches.apply_patch(repo, mini, (Path("NativeKeyStoreEvents.cpp"),)),
                "applied",
            )
            self.assertEqual(
                lock_patches.apply_patch(repo, mini, (Path("NativeKeyStoreEvents.cpp"),)),
                "already applied",
            )
            self.assertEqual((repo / "NativeKeyStoreEvents.cpp").read_text(), "line1\nline2-patched\n")
            with self.assertRaises(lock_patches.PatchError):
                lock_patches.apply_patch(repo, mini, (Path("Missing.cpp"),))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "device"
            init_repo(repo, {"package/KeyStoreProbe.cpp": "line1\nline2\n"})
            mini = root / "mini-device.patch"
            mini.write_text(
                """\
diff --git a/package/KeyStoreProbe.cpp b/package/KeyStoreProbe.cpp
--- a/package/KeyStoreProbe.cpp
+++ b/package/KeyStoreProbe.cpp
@@ -1,2 +1,2 @@
 line1
-line2
+line2-patched
"""
            )
            self.assertEqual(
                lock_patches.apply_device_patch(repo, mini, (Path("package/KeyStoreProbe.cpp"),)),
                "applied",
            )
            self.assertEqual(
                lock_patches.apply_device_patch(repo, mini, (Path("package/KeyStoreProbe.cpp"),)),
                "already applied",
            )
            self.assertEqual((repo / "package/KeyStoreProbe.cpp").read_text(), "line1\nline2-patched\n")
            with self.assertRaises(lock_patches.PatchError):
                lock_patches.apply_device_patch(repo, mini, (Path("package/Missing.cpp"),))

    def test_battery_patch_wired_and_applies_idempotently(self) -> None:
        patch_file = ROOT / "patches/fix-battery-stats/sheng-battery-smartpack.patch"
        self.assertTrue(patch_file.is_file())
        patch_text = patch_file.read_text()
        for marker in (
            "class AppleSmartBattery : public IOPMPowerSource",
            "class AppleSmartBatteryPack : public IOService",
            "OSDefineMetaClassAndStructors(AppleSmartBatteryPack, IOService)",
            "AppleSmartBatteryPack published (ID=0 FeatureFlags=1024)",
            "1ULL << 10",
            'putNum("RemainingCapacity"',
            'putNum("MaxCapacity"',
            'putNum("AppleRawMaxCapacity"',
            'putNum("DesignCapacity"',
            'putNum("NominalChargeCapacity"',
            'putNum("CycleCount"',
            'putNum("Voltage"',
            'putNum("AverageCurrent"',
            'putNum("FullyCharged"',
        ):
            self.assertIn(marker, patch_text)
        self.assertIn(
            "battery_patches.main([str(device_dir)])",
            (ROOT / "tools/patch_unixnu_sheng.py").read_text(),
        )
        helper = (ROOT / "tools/apply_fix_battery_stats_patches.py").read_text()
        self.assertIn(
            'PATCH = ROOT / "patches/fix-battery-stats/sheng-battery-smartpack.patch"',
            helper,
        )

        def init_repo(directory: Path, files: dict[str, str]) -> None:
            directory.mkdir(parents=True, exist_ok=True)
            for rel, text in files.items():
                target = directory / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(text)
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
            repo = root / "sheng"
            init_repo(repo, {"package/ShengBattery.cpp": "line1\nline2\n"})
            mini = root / "mini.patch"
            mini.write_text(
                """\
diff --git a/package/ShengBattery.cpp b/package/ShengBattery.cpp
--- a/package/ShengBattery.cpp
+++ b/package/ShengBattery.cpp
@@ -1,2 +1,2 @@
 line1
-line2
+line2-patched
"""
            )
            self.assertEqual(battery_patches.apply_patch(repo, mini), "applied")
            self.assertEqual(battery_patches.apply_patch(repo, mini), "already applied")
            self.assertEqual(
                (repo / "package/ShengBattery.cpp").read_text(),
                "line1\nline2-patched\n",
            )
            with self.assertRaises(battery_patches.PatchError):
                battery_patches.apply_patch(repo, mini, (Path("Missing.cpp"),))

    def test_storage_group_patches_wired_and_board_tool_switched(self) -> None:
        core_patch = ROOT / "patches/fix-storage-volume-group/unixnu-core-storage-group.patch"
        self.assertTrue(core_patch.is_file())
        for obsolete in (
            "darwinboot-packed-v2.patch",
            "ram-block-composite.patch",
            "sheng-ufs-composite.patch",
            "unixnu-sheng-composite.patch",
        ):
            self.assertFalse((ROOT / "patches/fix-storage-volume-group" / obsolete).exists(), obsolete)
        core = core_patch.read_text()
        for marker in (
            "macos-owner-volume-group.patch",
            "vfs_setmntsystemdata(data_mount)",
            "native_owner_data_volfsid",
            "native_union_export_ino",
            "native_union_export_parent_ino",
            "VOL_CAP_FMT_VOL_GROUPS",
            "native_union_get_paired_bsd_names",
            "native_rosv_copy_property",
            "native_rosv_needs_properties",
            "native_rosv_override_properties",
            "bool synthetic = native_rosv_needs_properties(entry);",
            "native_rosv_wrap_child_iterator",
            "native_rosv_wrap_child_iterator( wrapEntry, plane,",
            "native_rosv_wrap_child_iterator( entry, regPlane, iter, false )",
            "native_rosv_is_empty_whole_io_media",
            "native_rosv_entry_is_system_phys_store",
            "native_rosv_skip_recursive_enter",
            'strcmp(name, "Base") == 0',
            "IORegistryIterator::getNextObjectFlat",
            "native_rosv_rewrite_matching_alias",
            "native_rosv_bsd_slice_suffix",
            "native_rosv_uuid_object_nonzero",
            'is_sys ? "System" : "Data"',
            "is_sys ? 0x1ULL : 0x40ULL",
            "VolGroupMntFromName",
            "kIOBSDNameKey",
            "native_owner_macos_data_device_internal",
            "VATTR_CLEAR_SUPPORTED(args->a_vap, va_name)",
            "diskutil', 'mount', 'readOnly'",
            "'-nomount', '-plist', image",
            "sys.dont_write_bytecode = True",
        ):
            self.assertIn(marker, core)
        # The outer patch edits the inner XNU patch: an added inner line starts
        # with one '+' in the core patch (two total).  A third '+' leaks a
        # literal '+' into the C++ source and breaks compilation.
        self.assertIn("\n++static bool\n++native_rosv_needs_properties", core)
        self.assertNotRegex(core, r"(?m)^\+\+\+[A-Za-z_]")
        for removed in (
            "make-macos-combined-seed.py",
            "NATIVE_OWNER_COMBINED_DATA",
            "DBRDISK1 version 2",
            "native_owner_data_diag",
            "native_ram_block_volume_seed_diag",
            "native_rosv_find_base_system_bsd",
            "has_other_system",
            "scripts/unixnu/runtime.py",
            "macos-owner-data-firmlinks.patch",
        ):
            self.assertNotIn(removed, core)
        for reverted in (
            "base_vol == NULL",
            "native_union_identity(base) == base && native_union_identity(top) == base",
        ):
            self.assertNotIn(reverted, core)
        for obsolete in (
            "baseSharesDataContainer",
            "native_owner_macos_volume_group",
            "native_set_apfs_volume_group_props",
            "attachToParent(gIOServicePlane)",
        ):
            self.assertFalse(
                any(line.startswith("+") and obsolete in line for line in core.splitlines()),
                obsolete,
            )
        self.assertEqual(
            storage_patches.CORE_FILES,
            (
                Path("scripts/make-macos-data-seed.py"),
                Path("profiles/os/macos-27.3-26C5035r/patches/xnu-12377/macos-owner-volume-group.patch"),
            ),
        )
        self.assertIn(
            "storage_patches.main([str(device_dir), \"--unixnu\", str(unixnu_dir)])",
            (ROOT / "tools/patch_unixnu_sheng.py").read_text(),
        )

        old_board = ('["os_overrides"."macos-27.3-26C5035r"."payload"."runtime"]\n'
                     '"data_seed_tool" = "scripts/make-macos-data-seed.py"\n')
        combined_board = ('["os_overrides"."macos-27.3-26C5035r"."payload"."runtime"]\n'
                          '"data_seed_tool" = "scripts/make-macos-combined-seed.py"\n')
        expected_old = old_board + '\n["adt"."chosen"."asmb"."u64"]\n"lp-sip0" = 4\n'
        self.assertEqual(storage_patches.patch_board_text(old_board), expected_old)
        self.assertEqual(storage_patches.patch_board_text(expected_old), expected_old)
        self.assertEqual(storage_patches.patch_board_text(combined_board), expected_old)
        parsed = tomllib.loads(expected_old)
        self.assertEqual(parsed["adt"]["chosen"]["asmb"]["u64"]["lp-sip0"], 4)
        with self.assertRaises(storage_patches.PatchError):
            storage_patches.patch_board_text('["board"]\nname = "sheng"\n')
        with self.assertRaises(storage_patches.PatchError):
            storage_patches.patch_board_text(old_board + '\n["adt"."chosen"."asmb"."u64"]\n"lp-sip0" = 2\n')

        def init_repo(directory: Path, files: dict[str, str]) -> None:
            directory.mkdir(parents=True, exist_ok=True)
            for rel, text in files.items():
                target = directory / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(text)
            subprocess.run(["git", "-C", str(directory), "init", "-q"], check=True)
            subprocess.run(["git", "-C", str(directory), "add", "-A"], check=True)
            subprocess.run(
                ["git", "-C", str(directory), "-c", "user.name=test", "-c", "user.email=test@example.com",
                 "commit", "-qm", "init"],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )

        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            init_repo(repo, {"profile.patch": "line1\nline2\n"})
            mini = Path(tmp) / "mini.patch"
            mini.write_text(
                """\
diff --git a/profile.patch b/profile.patch
--- a/profile.patch
+++ b/profile.patch
@@ -1,2 +1,2 @@
 line1
-line2
+line2-patched
"""
            )
            self.assertEqual(storage_patches.apply_patch(repo, mini, (Path("profile.patch"),)), "applied")
            self.assertEqual(storage_patches.apply_patch(repo, mini, (Path("profile.patch"),)), "already applied")
            self.assertEqual((repo / "profile.patch").read_text(), "line1\nline2-patched\n")
            with self.assertRaises(storage_patches.PatchError):
                storage_patches.apply_patch(repo, mini, (Path("Missing.patch"),))

    def test_next_boot_sysctl_patch_wired_and_applies_idempotently(self) -> None:
        patch_file = ROOT / "patches/fix-next-boot/unixnu-sheng-next-boot.patch"
        self.assertTrue(patch_file.is_file())
        text = patch_file.read_text()
        for marker in (
            "diff --git a/package/BootDiagExport.c b/package/BootDiagExport.c",
            "BR_BOOTFLAG_CELL = 0x49",
            "br_bootflag_ours",
            "br_bootflag_apply",
            "unixnu_bootflag_read",
            "unixnu_bootflag_apply",
            "unixnu_next_boot",
            "SYSCTL_PROC(_kern, OID_AUTO, unixnu_next_boot",
            "CTLTYPE_INT | CTLFLAG_RW | CTLFLAG_LOCKED",
            "unixnu_require_root(req)",
            "unixnu_bootflag_read(unsigned *value) __attribute__((weak_import))",
            "unixnu_bootflag_apply(unsigned req) __attribute__((weak_import))",
            "BR_BOOTFLAG_REQ_ONCE_ANDROID",
            "SDAM cell 0x49",
        ):
            self.assertIn(marker, text)
        self.assertNotIn("+#include <sys/kauth.h>", text)
        self.assertNotIn("+#include <sys/sysctl.h>", text)
        self.assertIn(Path("package/BootDiagExport.c"), next_boot_patches.EXPECTED_FILES)
        self.assertIn(
            "next_boot_patches.main([str(device_dir)])",
            (ROOT / "tools/patch_unixnu_sheng.py").read_text(),
        )

        def init_repo(directory: Path, files: dict[str, str]) -> None:
            directory.mkdir(parents=True, exist_ok=True)
            for rel, content in files.items():
                target = directory / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content)
            subprocess.run(["git", "-C", str(directory), "init", "-q"], check=True)
            subprocess.run(["git", "-C", str(directory), "add", "-A"], check=True)
            subprocess.run(
                ["git", "-C", str(directory), "-c", "user.name=test", "-c", "user.email=test@example.com",
                 "commit", "-qm", "init"],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )

        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "sheng"
            init_repo(repo, {"package/BootReset.c": "line1\nline2\n"})
            mini = Path(tmp) / "mini.patch"
            mini.write_text(
                """\
diff --git a/package/BootReset.c b/package/BootReset.c
--- a/package/BootReset.c
+++ b/package/BootReset.c
@@ -1,2 +1,2 @@
 line1
-line2
+line2-patched
"""
            )
            self.assertEqual(
                next_boot_patches.apply_patch(repo, mini, (Path("package/BootReset.c"),)),
                "applied",
            )
            self.assertEqual(
                next_boot_patches.apply_patch(repo, mini, (Path("package/BootReset.c"),)),
                "already applied",
            )
            self.assertEqual((repo / "package/BootReset.c").read_text(), "line1\nline2-patched\n")
            with self.assertRaises(next_boot_patches.PatchError):
                next_boot_patches.apply_patch(repo, mini, (Path("package/Missing.c"),))

    def test_location_scan_cache_patches_wired_and_apply_idempotently(self) -> None:
        device_patch = ROOT / "patches/fix-location/unixnu-sheng-wifi-location.patch"
        driver_patch = ROOT / "patches/fix-location/ath12kwifi-scan-cache.patch"
        for path in (device_patch, driver_patch):
            self.assertTrue(path.is_file(), path)
        device = device_patch.read_text()
        for marker in (
            "diff --git a/package/WifiNet.cpp b/package/WifiNet.cpp",
            "kEvScanCacheUpdated = 15",
            "APPLE80211_M_SCAN_CACHE_UPDATED",
            "void on_scan_done(int success)",
            "sheng_wifi_air_mark(&gAir, gScanPending.mhz, gScanPending.count, now)",
            "gScanPending.wildcard = !ssid || !ssidLength",
            "void on_scan_cache_updated()",
            "if (gPower && gScanPending.success) post_event(kEvScanCacheUpdated, nullptr, 0);",
            "on_scan_cache_updated };",
            "diff --git a/scripts/check-wifi-association.py b/scripts/check-wifi-association.py",
            "gScanPending;",
        ):
            self.assertIn(marker, device)
        driver = driver_patch.read_text()
        for marker in (
            "diff --git a/include/nw_abi.h b/include/nw_abi.h",
            "void (*scan_done)(int success);",
            "void (*scan_cache_updated)(void);",
            "diff --git a/src/nw_cfg80211_control.c b/src/nw_cfg80211_control.c",
            "nw_cfg80211_scan_cache_updated",
            "time_after_eq(entry->ts, scan_cache_mark)",
            "nw_cfg80211_scan_cache_discard",
            "diff --git a/src/nw_mainline.c b/src/nw_mainline.c",
            "nw_events.scan_done(success ? 1 : 0)",
            "if (cache_updated && nw_events.scan_cache_updated) nw_events.scan_cache_updated();",
            "nw_events.scan_done(0)",
            "diff --git a/tests/mainline_runtime_test.c b/tests/mainline_runtime_test.c",
        ):
            self.assertIn(marker, driver)
        self.assertIn(Path("package/WifiNet.cpp"), location_patches.DEVICE_FILES)
        self.assertIn(Path("scripts/check-wifi-association.py"), location_patches.DEVICE_FILES)
        self.assertIn(Path("src/nw_mainline.c"), location_patches.DRIVER_FILES)
        self.assertIn(Path("src/nw_cfg80211_control.c"), location_patches.DRIVER_FILES)
        self.assertIn(Path("include/nw_abi.h"), location_patches.DRIVER_FILES)
        self.assertIn(
            "location_patches.main([str(device_dir)])",
            (ROOT / "tools/patch_unixnu_sheng.py").read_text(),
        )

        def init_repo(directory: Path, files: dict[str, str]) -> None:
            directory.mkdir(parents=True, exist_ok=True)
            for rel, content in files.items():
                target = directory / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content)
            subprocess.run(["git", "-C", str(directory), "init", "-q"], check=True)
            subprocess.run(["git", "-C", str(directory), "add", "-A"], check=True)
            subprocess.run(
                ["git", "-C", str(directory), "-c", "user.name=test", "-c", "user.email=test@example.com",
                 "commit", "-qm", "init"],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "device"
            init_repo(repo, {"package/WifiNet.cpp": "line1\nline2\n"})
            mini = root / "mini.patch"
            mini.write_text(
                """\
diff --git a/package/WifiNet.cpp b/package/WifiNet.cpp
--- a/package/WifiNet.cpp
+++ b/package/WifiNet.cpp
@@ -1,2 +1,2 @@
 line1
-line2
+line2-patched
"""
            )
            self.assertEqual(
                location_patches.apply_patch(repo, mini, (Path("package/WifiNet.cpp"),)),
                "applied",
            )
            self.assertEqual(
                location_patches.apply_patch(repo, mini, (Path("package/WifiNet.cpp"),)),
                "already applied",
            )
            self.assertEqual((repo / "package/WifiNet.cpp").read_text(), "line1\nline2-patched\n")
            with self.assertRaises(location_patches.PatchError):
                location_patches.apply_patch(repo, mini, (Path("package/Missing.cpp"),))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "ath12kwifi"
            init_repo(repo, {"src/nw_mainline.c": "line1\nline2\n"})
            mini = root / "mini-driver.patch"
            mini.write_text(
                """\
diff --git a/src/nw_mainline.c b/src/nw_mainline.c
--- a/src/nw_mainline.c
+++ b/src/nw_mainline.c
@@ -1,2 +1,2 @@
 line1
-line2
+line2-patched
"""
            )
            self.assertEqual(
                location_patches.apply_patch(repo, mini, (Path("src/nw_mainline.c"),)),
                "applied",
            )
            self.assertEqual(
                location_patches.apply_patch(repo, mini, (Path("src/nw_mainline.c"),)),
                "already applied",
            )
            self.assertEqual((repo / "src/nw_mainline.c").read_text(), "line1\nline2-patched\n")

    def test_powerlog_after_unlock_patch_wired_and_applies_idempotently(self) -> None:
        patch_file = ROOT / "patches/fix-powerlog-after-unlock/unixnu-desktop-powerlog-job.patch"
        self.assertTrue(patch_file.is_file(), patch_file)
        text = patch_file.read_text()
        for marker in (
            "diff --git a/scripts/build-boot-runtime.py b/scripts/build-boot-runtime.py",
            "def powerlog_after_unlock_job():",
            "org.unixnu.powerlog-after-unlock",
            "CurrentPowerlog.PLSQL",
            '/bin/kill "$pid"',
            "(jobs / 'org.unixnu.powerlog-after-unlock.plist').write_bytes(",
        ):
            self.assertIn(marker, text)
        self.assertIn(Path("scripts/build-boot-runtime.py"), powerlog_patches.EXPECTED_FILES)
        self.assertIn(
            "powerlog_patches.main([str(unixnu_dir)])",
            (ROOT / "tools/patch_unixnu_sheng.py").read_text(),
        )

        def init_repo(directory: Path, files: dict[str, str]) -> None:
            directory.mkdir(parents=True, exist_ok=True)
            for rel, content in files.items():
                target = directory / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content)
            subprocess.run(["git", "-C", str(directory), "init", "-q"], check=True)
            subprocess.run(["git", "-C", str(directory), "add", "-A"], check=True)
            subprocess.run(
                ["git", "-C", str(directory), "-c", "user.name=test", "-c", "user.email=test@example.com",
                 "commit", "-qm", "init"],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "unixnu"
            init_repo(repo, {"scripts/build-boot-runtime.py": "line1\nline2\n"})
            mini = root / "mini.patch"
            mini.write_text(
                """\
diff --git a/scripts/build-boot-runtime.py b/scripts/build-boot-runtime.py
--- a/scripts/build-boot-runtime.py
+++ b/scripts/build-boot-runtime.py
@@ -1,2 +1,2 @@
 line1
-line2
+line2-patched
"""
            )
            self.assertEqual(
                powerlog_patches.apply_patch(repo, mini, (Path("scripts/build-boot-runtime.py"),)),
                "applied",
            )
            self.assertEqual(
                powerlog_patches.apply_patch(repo, mini, (Path("scripts/build-boot-runtime.py"),)),
                "already applied",
            )
            self.assertEqual(
                (repo / "scripts/build-boot-runtime.py").read_text(),
                "line1\nline2-patched\n",
            )
            with self.assertRaises(powerlog_patches.PatchError):
                powerlog_patches.apply_patch(repo, mini, (Path("scripts/missing.py"),))

    def test_camera_privacy_led_patch_wired_and_applies_idempotently(self) -> None:
        patch_file = ROOT / "patches/fix-camera-led/unixnu-sheng-camera-privacy-led.patch"
        self.assertTrue(patch_file.is_file(), patch_file)
        text = patch_file.read_text()
        for marker in (
            "diff --git a/package/ShengLed.cpp b/package/ShengLed.cpp",
            "diff --git a/package/ShengLed.h b/package/ShengLed.h",
            "diff --git a/package/ShengVirtualUvc.cpp b/package/ShengVirtualUvc.cpp",
            "+extern \"C\" volatile uint32_t sheng_camera_active = 0;",
            "+static void setCameraActive(bool active)",
            "+    return camera_active != 0u;     // SHENG_LED_MODE_AUTO",
            "+                        setCameraActive(true);",
            "+        setCameraActive(false);",
        ):
            self.assertIn(marker, text)
        for expected in ("package/ShengLed.cpp", "package/ShengLed.h", "package/ShengVirtualUvc.cpp"):
            self.assertIn(Path(expected), camera_led_patches.EXPECTED_FILES)
        self.assertIn(
            "camera_led_patches.main([str(device_dir)])",
            (ROOT / "tools/patch_unixnu_sheng.py").read_text(),
        )

        def init_repo(directory: Path, files: dict[str, str]) -> None:
            directory.mkdir(parents=True, exist_ok=True)
            for rel, content in files.items():
                target = directory / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content)
            subprocess.run(["git", "-C", str(directory), "init", "-q"], check=True)
            subprocess.run(["git", "-C", str(directory), "add", "-A"], check=True)
            subprocess.run(
                ["git", "-C", str(directory), "-c", "user.name=test", "-c", "user.email=test@example.com",
                 "commit", "-qm", "init"],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )

        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "sheng"
            init_repo(repo, {"package/ShengLed.cpp": "line1\nline2\n"})
            mini = Path(tmp) / "mini.patch"
            mini.write_text(
                """\
diff --git a/package/ShengLed.cpp b/package/ShengLed.cpp
--- a/package/ShengLed.cpp
+++ b/package/ShengLed.cpp
@@ -1,2 +1,2 @@
 line1
-line2
+line2-patched
"""
            )
            self.assertEqual(
                camera_led_patches.apply_patch(repo, mini, (Path("package/ShengLed.cpp"),)),
                "applied",
            )
            self.assertEqual(
                camera_led_patches.apply_patch(repo, mini, (Path("package/ShengLed.cpp"),)),
                "already applied",
            )
            self.assertEqual((repo / "package/ShengLed.cpp").read_text(), "line1\nline2-patched\n")
            with self.assertRaises(camera_led_patches.PatchError):
                camera_led_patches.apply_patch(repo, mini, (Path("package/Missing.cpp"),))

    def test_camera_color_patch_wired_and_applies_idempotently(self) -> None:
        patch_file = ROOT / "patches/fix-camera-color/qcomcamera-color-enhancement.patch"
        device_patch_file = ROOT / "patches/fix-camera-color/unixnu-sheng-uvc-bt709.patch"
        self.assertTrue(patch_file.is_file(), patch_file)
        self.assertTrue(device_patch_file.is_file(), device_patch_file)
        text = patch_file.read_text() + "\n" + device_patch_file.read_text()
        for marker in (
            "diff --git a/package/ShengUvcProto.h b/package/ShengUvcProto.h",
            "diff --git a/package/tests/sheng_uvc_host.cpp b/package/tests/sheng_uvc_host.cpp",
            "diff --git a/include/QcomCamIsp.h b/include/QcomCamIsp.h",
            "diff --git a/src/QcomCamIsp.c b/src/QcomCamIsp.c",
            "diff --git a/tests/cam_isp_host.c b/tests/cam_isp_host.c",
            "bMatrixCoefficients = BT.709",
            "kConfigDesc[off + 5] == 1",
            "+    kAeTarget10 = kAeTarget8 * 4,",
            "+    kAeMaxGain = 10 * 256,",
            "+    kSaturationNum = 3,",
            "+    kContrastNum = 9,",
            "+    kBlackLevel10 = 64,",
            "const uint32_t w = (dx >= -10 && dx <= 10 && dy >= -6 && dy <= 6) ? 3U :",
            "+            if (p00 >= kClipLevel10 || p01 >= kClipLevel10 ||",
            "+static void denoise_luma_plane(uint8_t *plane, uint32_t w, uint32_t h,",
            "+static void denoise_chroma_pairs(uint8_t *plane, uint32_t pairs, uint32_t rows,",
            "47 * r0p + 157 * g0p + 16 * b0p",
            "chroma_map((-26 * r8 - 87 * g8 + 112 * b8 + 128) >> 8)",
            "Dim neutral gray (24 after black level) is exposed to a usable midtone with neutral chroma.",
            "Green-biased sensor response is neutralised by full gray-world AWB (no residual green cast).",
            "assert(max_delta <= 5);",
        ):
            self.assertIn(marker, text)
        self.assertNotIn("blend_gain", text)
        self.assertNotIn("kAwbStrengthNum", text)
        for expected in ("package/ShengUvcProto.h", "package/tests/sheng_uvc_host.cpp"):
            self.assertIn(Path(expected), camera_color_patches.DEVICE_FILES)
        for expected in ("include/QcomCamIsp.h", "src/QcomCamIsp.c", "tests/cam_isp_host.c"):
            self.assertIn(Path(expected), camera_color_patches.DRIVER_FILES)
        self.assertIn(
            "camera_color_patches.main([str(device_dir)])",
            (ROOT / "tools/patch_unixnu_sheng.py").read_text(),
        )

        def init_repo(directory: Path, files: dict[str, str]) -> None:
            directory.mkdir(parents=True, exist_ok=True)
            for rel, content in files.items():
                target = directory / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content)
            subprocess.run(["git", "-C", str(directory), "init", "-q"], check=True)
            subprocess.run(["git", "-C", str(directory), "add", "-A"], check=True)
            subprocess.run(
                ["git", "-C", str(directory), "-c", "user.name=test", "-c", "user.email=test@example.com",
                 "commit", "-qm", "init"],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )

        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "QcomCamera"
            init_repo(repo, {"src/QcomCamIsp.c": "line1\nline2\n"})
            mini = Path(tmp) / "mini.patch"
            mini.write_text(
                """\
diff --git a/src/QcomCamIsp.c b/src/QcomCamIsp.c
--- a/src/QcomCamIsp.c
+++ b/src/QcomCamIsp.c
@@ -1,2 +1,2 @@
 line1
-line2
+line2-patched
"""
            )
            self.assertEqual(
                camera_color_patches.apply_patch(repo, mini, (Path("src/QcomCamIsp.c"),)),
                "applied",
            )
            self.assertEqual(
                camera_color_patches.apply_patch(repo, mini, (Path("src/QcomCamIsp.c"),)),
                "already applied",
            )
            self.assertEqual((repo / "src/QcomCamIsp.c").read_text(), "line1\nline2-patched\n")
            with self.assertRaises(camera_color_patches.PatchError):
                camera_color_patches.apply_patch(repo, mini, (Path("src/Missing.c"),))

    def test_orientation_sns_patch_wired_and_board_text(self) -> None:
        patch_file = ROOT / "patches/fix-orientation-sns/unixnu-sheng-orientation-sns.patch"
        self.assertTrue(patch_file.is_file(), patch_file)
        text = patch_file.read_text()
        for marker in (
            "diff --git a/package/ShengOrientCore.h b/package/ShengOrientCore.h",
            "diff --git a/package/ShengOrient.c b/package/ShengOrient.c",
            "diff --git a/package/ShengOrientRegistry.cpp b/package/ShengOrientRegistry.cpp",
            "diff --git a/package/ShengQrtr.c b/package/ShengQrtr.c",
            "diff --git a/scripts/build-gop-legacy-display-27.py b/scripts/build-gop-legacy-display-27.py",
            "sheng_orient_filter_update_accel",
            "sheng_orient_map_device_milli",
            "sheng_orient_parse_report",
            "serviceHookDispatch",
            "sheng_orient_attach",
            "ShengOrientRegistry",
        ):
            self.assertIn(marker, text)
        for expected in ("package/ShengQrtr.c", "scripts/build-gop-legacy-display-27.py"):
            self.assertIn(Path(expected), orientation_patches.EXPECTED_FILES)
        self.assertIn(
            "orientation_sns_patches.main([str(device_dir)])",
            (ROOT / "tools/patch_unixnu_sheng.py").read_text(),
        )
        board = """\
["payload"]
"kernel_args" = ["als=2"]

["os_overrides"."macos-27.3-26C5035r"."payload"]
"kernel_args" = ["als=2", "fingerprint=1"]
"""
        patched = orientation_patches.patch_board_text(board)
        self.assertIn('"orient=1"', patched)
        self.assertEqual(tomllib.loads(patched)["os_overrides"]["macos-27.3-26C5035r"]["payload"]["kernel_args"][-1], "orient=1")
        self.assertEqual(orientation_patches.patch_board_text(patched), patched)
        self.assertEqual(orientation_patches.patch_board_text(BOARD_TOML), BOARD_TOML)

    def test_display_rotation_patch_wired_and_applies_idempotently(self) -> None:
        patch_file = ROOT / "patches/fix-display-rotation/gopframebuffer-macos-rotation.patch"
        self.assertTrue(patch_file.is_file(), patch_file)
        text = patch_file.read_text()
        for marker in (
            "diff --git a/NativeLegacyDisplay.cpp b/NativeLegacyDisplay.cpp",
            'setProperty("IOMFBSupportsRotation",kOSBooleanFalse)',
            'setProperty("SupportsRotation",kOSBooleanFalse)',
            'setProperty("IOMFBDisableFlip",kOSBooleanTrue)',
            'setObject("FullFrameRequired",full)',
            '-            publishOneLayer();removeProperty("IOMFBDisableFlip");return;',
            '+            publishOneLayer();return;',
        ):
            self.assertIn(marker, text)
        self.assertIn(Path("NativeLegacyDisplay.cpp"), display_rotation_patches.DRIVER_FILES)
        patch_tool = (ROOT / "tools/patch_unixnu_sheng.py").read_text()
        self.assertIn("display_rotation_patches.main([str(unixnu_dir)])", patch_tool)
        self.assertIn("display_rotation_patches.patch_board_text(board_text)", patch_tool)
        board = """\
["adt"."product"."u32"]
"thin-bezel" = 1

["os_overrides"."macos-27.3-26C5035r"."payload"]
"text_fixups" = [
  "dyld_shared_cache_arm64e.03,5de1134,08060037,1f2003d5",
  "appstoreagent,6d3388,412a009021801f91,c12a009021803391",
]
"""
        patched_board = display_rotation_patches.patch_board_text(board)
        for fixup in display_rotation_patches.TEXT_FIXUPS:
            self.assertIn(fixup, patched_board)
        parsed_board = tomllib.loads(patched_board)
        product = parsed_board["adt"]["product"]["u32"]
        self.assertEqual(product["artwork-device-subtype"], 1986)
        self.assertEqual(product["partially-occluded-display"], 0)
        self.assertEqual(product["has-round-cornered-mac-display"], 1)
        self.assertEqual(display_rotation_patches.patch_board_text(patched_board), patched_board)
        self.assertEqual(display_rotation_patches.patch_board_text(BOARD_TOML), BOARD_TOML)

        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            (repo / "NativeLegacyDisplay.cpp").write_text("line1\nline2\n")
            subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
            subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
            subprocess.run(
                ["git", "-C", str(repo), "-c", "user.name=test", "-c", "user.email=test@example.com",
                 "commit", "-qm", "init"],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            mini = Path(tmp) / "mini.patch"
            mini.write_text(
                """\
diff --git a/NativeLegacyDisplay.cpp b/NativeLegacyDisplay.cpp
--- a/NativeLegacyDisplay.cpp
+++ b/NativeLegacyDisplay.cpp
@@ -1,2 +1,2 @@
 line1
-line2
+line2-patched
"""
            )
            self.assertEqual(display_rotation_patches.apply_patch(repo, mini, (Path("NativeLegacyDisplay.cpp"),)), "applied")
            self.assertEqual(display_rotation_patches.apply_patch(repo, mini, (Path("NativeLegacyDisplay.cpp"),)), "already applied")
            self.assertEqual((repo / "NativeLegacyDisplay.cpp").read_text(), "line1\nline2-patched\n")
            with self.assertRaises(display_rotation_patches.PatchError):
                display_rotation_patches.apply_patch(repo, mini, (Path("Missing.cpp"),))

    def test_audio_hal_split_patch_wired_and_applies_idempotently(self) -> None:
        patch_file = ROOT / "patches/fix-audio-hal-split/unixnu-sheng-audio-hal-split-devices.patch"
        self.assertTrue(patch_file.is_file(), patch_file)
        text = patch_file.read_text()
        for marker in (
            "diff --git a/hal/ShengAudioPlugIn.c b/hal/ShengAudioPlugIn.c",
            "diff --git a/package/tests/audio_hal_host.c b/package/tests/audio_hal_host.c",
            "kSpeakerDevice = 2",
            "kMicDevice = 6",
            "kAudioDeviceTransportTypeBuiltIn",
            "REPLY(AudioObjectID, o == kSpeakerOutStream ? kSpeakerDevice : kMicDevice)",
            "if (gIoUsers[idx] == 0)",
            "if (o == kSpeakerDevice) *will = op == kAudioServerPlugInIOOperationWriteMix;",
            "else if (o == kMicDevice) *will = op == kAudioServerPlugInIOOperationReadInput;",
        ):
            self.assertIn(marker, text)
        for expected in ("hal/ShengAudioPlugIn.c", "package/tests/audio_hal_host.c"):
            self.assertIn(Path(expected), audio_hal_patches.EXPECTED_FILES)
        self.assertIn(
            "audio_hal_patches.main([str(device_dir)])",
            (ROOT / "tools/patch_unixnu_sheng.py").read_text(),
        )

        def init_repo(directory: Path, files: dict[str, str]) -> None:
            directory.mkdir(parents=True, exist_ok=True)
            for rel, content in files.items():
                target = directory / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content)
            subprocess.run(["git", "-C", str(directory), "init", "-q"], check=True)
            subprocess.run(["git", "-C", str(directory), "add", "-A"], check=True)
            subprocess.run(
                ["git", "-C", str(directory), "-c", "user.name=test", "-c", "user.email=test@example.com",
                 "commit", "-qm", "init"],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )

        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "sheng"
            init_repo(repo, {"hal/ShengAudioPlugIn.c": "line1\nline2\n"})
            mini = Path(tmp) / "mini.patch"
            mini.write_text(
                """\
diff --git a/hal/ShengAudioPlugIn.c b/hal/ShengAudioPlugIn.c
--- a/hal/ShengAudioPlugIn.c
+++ b/hal/ShengAudioPlugIn.c
@@ -1,2 +1,2 @@
 line1
-line2
+line2-patched
"""
            )
            self.assertEqual(
                audio_hal_patches.apply_patch(repo, mini, (Path("hal/ShengAudioPlugIn.c"),)),
                "applied",
            )
            self.assertEqual(
                audio_hal_patches.apply_patch(repo, mini, (Path("hal/ShengAudioPlugIn.c"),)),
                "already applied",
            )
            self.assertEqual((repo / "hal/ShengAudioPlugIn.c").read_text(), "line1\nline2-patched\n")
            with self.assertRaises(audio_hal_patches.PatchError):
                audio_hal_patches.apply_patch(repo, mini, (Path("hal/Missing.c"),))

    def test_watchdog_policy_merge_patch_wired_and_applies_idempotently(self) -> None:
        patch_file = ROOT / "patches/fix-watchdog-policy/unixnu-sheng-watchdog-policy-merge.patch"
        self.assertTrue(patch_file.is_file())
        text = patch_file.read_text()
        for marker in (
            "diff --git a/package/BootWatchdogPolicy.c b/package/BootWatchdogPolicy.c",
            "diff --git a/scripts/check-boot-watchdog-policy.py b/scripts/check-boot-watchdog-policy.py",
            "static int merge_job_state(",
            "static char *sheng_find_substr(",
            "static int merge_updates(",
            "if((error=merge_updates(policy,sizeof(policy))))",
            "O_RDONLY|O_NOFOLLOW",
            "disabled.plist.policy.tmp",
            "rename(p,&rn,&result)",
            "existing plist: keep every unrelated override, only merge the required keys",
            "Existing SSH enablement survives the boot policy",
            "<key>com.openssh.sshd</key><false/>",
            "Weather,WeatherWidget,system_profiler",
        ):
            self.assertIn(marker, text)
        self.assertIn(Path("package/BootWatchdogPolicy.c"), watchdog_patches.EXPECTED_FILES)
        self.assertIn(Path("scripts/check-boot-watchdog-policy.py"), watchdog_patches.EXPECTED_FILES)
        self.assertIn(
            "watchdog_patches.main([str(device_dir)])",
            (ROOT / "tools/patch_unixnu_sheng.py").read_text(),
        )

        def init_repo(directory: Path, files: dict[str, str]) -> None:
            directory.mkdir(parents=True, exist_ok=True)
            for rel, content in files.items():
                target = directory / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content)
            subprocess.run(["git", "-C", str(directory), "init", "-q"], check=True)
            subprocess.run(["git", "-C", str(directory), "add", "-A"], check=True)
            subprocess.run(
                ["git", "-C", str(directory), "-c", "user.name=test", "-c", "user.email=test@example.com",
                 "commit", "-qm", "init"],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )

        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "sheng"
            init_repo(repo, {"package/BootWatchdogPolicy.c": "line1\nline2\n"})
            mini = Path(tmp) / "mini.patch"
            mini.write_text(
                """\
diff --git a/package/BootWatchdogPolicy.c b/package/BootWatchdogPolicy.c
--- a/package/BootWatchdogPolicy.c
+++ b/package/BootWatchdogPolicy.c
@@ -1,2 +1,2 @@
 line1
-line2
+line2-patched
"""
            )
            self.assertEqual(
                watchdog_patches.apply_patch(
                    repo, mini, (Path("package/BootWatchdogPolicy.c"),)
                ),
                "applied",
            )
            self.assertEqual(
                watchdog_patches.apply_patch(
                    repo, mini, (Path("package/BootWatchdogPolicy.c"),)
                ),
                "already applied",
            )
            self.assertEqual(
                (repo / "package/BootWatchdogPolicy.c").read_text(), "line1\nline2-patched\n"
            )
            with self.assertRaises(watchdog_patches.PatchError):
                watchdog_patches.apply_patch(repo, mini, (Path("package/Missing.c"),))

    def test_touchid_patches_wired_and_apply_idempotently(self) -> None:
        for name in (
            "sheng_biometricd.m",
            "sheng_fpc_bridge.c",
            "sheng_fpc_bridge.h",
            "sheng_auth_private.h",
            "sheng_auth_alignment.h",
            "sheng_auth_policy.h",
            "stubs/BiometricKit.framework/BiometricKit.tbd",
            "stubs/BiometricSupport.framework/BiometricSupport.tbd",
            "unixnu-build-boot-runtime-touchid.patch",
            "unixnu-sheng-build-fingerprint-app-touchid.patch",
            "unixnu-sheng-fingerprint-probe-mesa.patch",
            "unixnu-check-fingerprint-runtime-host-touchid.patch",
            "unixnu-sheng-fingerprint-ctl-bio-unlock.patch",
            "applekeystorestate-bio-unlock.patch",
        ):
            self.assertTrue((ROOT / "patches/fix-touchid" / name).is_file(), name)
        patch_tool = (ROOT / "tools/patch_unixnu_sheng.py").read_text()
        self.assertIn('touchid_patches.main([str(device_dir), "--unixnu", str(unixnu_dir)])', patch_tool)
        boot_patch = (ROOT / "patches/fix-touchid/unixnu-build-boot-runtime-touchid.patch").read_text()
        self.assertIn("ProgramArguments", boot_patch)
        self.assertIn("fingerprint-launchd-cache", boot_patch)
        self.assertIn("/private/var/ngpu/fingerprint/sheng-biometricd", boot_patch)
        probe_patch = (ROOT / "patches/fix-touchid/unixnu-sheng-fingerprint-probe-mesa.patch").read_text()
        self.assertIn("sheng_fingerprint_publish_mesa_node", probe_patch)
        self.assertIn('setName("mesa", gIODTPlane)', probe_patch)
        builder_patch = (ROOT / "patches/fix-touchid/unixnu-sheng-build-fingerprint-app-touchid.patch").read_text()
        self.assertIn("sheng-biometricd", builder_patch)
        self.assertIn("'-framework','BiometricSupport'", builder_patch.replace('"', "'"))

        with tempfile.TemporaryDirectory() as tmp:
            device = Path(tmp) / "device"
            (device / "scripts/fp").mkdir(parents=True)
            written = touchid_patches.copy_device_files(device, "sheng_biometricd")
            self.assertEqual(len(written), len(touchid_patches.DEVICE_FILES))
            self.assertEqual(touchid_patches.copy_device_files(device, "sheng_biometricd"), [])
            self.assertTrue((device / "scripts/fp/sheng_biometricd.m").is_file())
            # apply_patch idempotence on a toy repo/patch.
            repo = Path(tmp) / "repo"
            repo.mkdir()
            (repo / "file.txt").write_text("one\ntwo\n")
            subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
            mini = Path(tmp) / "mini.patch"
            mini.write_text(
                "diff --git a/file.txt b/file.txt\n--- a/file.txt\n+++ b/file.txt\n"
                "@@ -1,2 +1,2 @@\n one\n-two\n+two-patched\n"
            )
            self.assertEqual(touchid_patches.apply_patch(repo, mini, (Path("file.txt"),)), "applied")
            self.assertEqual(touchid_patches.apply_patch(repo, mini, (Path("file.txt"),)), "already applied")
            self.assertEqual((repo / "file.txt").read_text(), "one\ntwo-patched\n")

        # Compile and exercise the pure alignment/policy headers on the host.
        with tempfile.TemporaryDirectory() as tmp2:
            self._run_touchid_header_test(Path(tmp2))

    def _run_touchid_header_test(self, tmp: Path) -> None:
        csrc = Path(tmp) / "align_policy_test.c"
        csrc.write_text(
            '#include "sheng_auth_alignment.h"\n'
            '#include "sheng_auth_policy.h"\n'
            '#include <assert.h>\n'
            'int main(void) {\n'
            '  uint8_t p[SHENG_ALIGN_BYTES];\n'
            '  sheng_align_build(p, 3, false);\n'
            '  assert(p[0] == (SHENG_ALIGN_BYTES & 0xff) && p[1] == (SHENG_ALIGN_BYTES >> 8));\n'
            '  assert(p[4] == 3 && p[6] == 2);\n'
            '  assert(sheng_sks_lockout_state(false, 0, 0, false, true, true) == SHENG_SKS_UNAVAILABLE);\n'
            '  assert(sheng_sks_lockout_state(true, SHENG_AKS_FLAG_BEEN_UNLOCKED, 0, false, true, true) == (SHENG_SKS_UNLOCK_AVAILABLE | SHENG_SKS_APPLE_PAY));\n'
            '  assert(sheng_sks_lockout_state(true, SHENG_AKS_FLAG_BEEN_UNLOCKED, 60, false, true, true) == SHENG_SKS_PASSCODE_LOCKOUT);\n'
            '  return 0;\n'
            '}\n'
        )
        exe = Path(tmp) / "align_policy_test"
        subprocess.run(
            ["xcrun", "clang", "-Wall", "-Wextra", "-Werror", "-I",
             str(ROOT / "patches/fix-touchid"), str(csrc), "-o", str(exe)],
            check=True,
        )
        subprocess.run([str(exe)], check=True)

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
