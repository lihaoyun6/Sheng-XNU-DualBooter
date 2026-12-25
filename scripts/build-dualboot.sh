#!/usr/bin/env bash
# Build official UniXNU-sheng artifacts for a GPT 'unixnu' macOS partition and
# package the DualBooter combined boot images for every generated RAM target.
#
# Requires the same macOS toolchain as UniXNU-sheng scripts/package.sh
# (Xcode, Homebrew llvm/lld/etc.).  For cloud builds use .github/workflows/package.yml.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WORK_DIR="${DUALBOOT_WORK_DIR:-$ROOT/work}"
OUT_DIR="${DUALBOOT_OUT_DIR:-$ROOT/dist}"
PARTITION_GIB="${MACOS_PARTITION_GIB:-}"
DATA_GIB="${MACOS_DATA_GIB:-}"
OS_ARG="macos"
PAGE_SIZE=""
RAM="all"
UNIXNU_SHENG_REF="${UNIXNU_SHENG_REF:-main}"
UNIXNU_REF="${UNIXNU_REF:-main}"
NATIVEMETAL_REF="${NATIVEMETAL_REF:-main}"
UEFI_REF="${UEFI_REF:-f8cd5789f33614fabee0901fbb512b050efbaa58}"
UNIXNU_PATH="${UNIXNU_ROOT:-}"
NATIVEMETAL_PATH="${NATIVE_METAL_DIR:-}"
UEFI_PATH="${UNIXNU_UEFI:-}"
STOCK_BOOT="${STOCK_BOOT:-}"
DATA_RAMDISK=""
INIT_DATA=1
REFRESH_DEPS=0

usage() {
  cat <<'EOF'
Usage: scripts/build-dualboot.sh --partition-gib N [OPTIONS]

Builds the patched official UniXNU-sheng images and DualBooter combined images.
The script always fetches the latest UniXNU-sheng main (or --unixnu-sheng-ref)
into <work-dir>/UniXNU-sheng, applies tools/patch_unixnu_sheng.py, runs the
official scripts/package.sh, then builds selector and packs every
boot-<ram>gb.img into <output-dir>/dualboot/.

Required:
  --partition-gib N       GPT partition size reserved for macOS 'unixnu' (GiB, >= 64)

Optional:
  --data-gib N            Data seed GiB (default: partition - 20)
  --os NAME               macos (default), 27, 26, 17
  --page-size 16k|4k      CPU page size (default follows official package.sh)
  --ram all|8gb|12gb|16gb UEFI RAM target(s) to build (default: all)
  --init-data             Create a new Data seed if none exists (default)
  --no-init-data          Do not pass --init-data to package.sh
  --data-ramdisk FILE     Reuse a preserved Data seed
  --unixnu-sheng-ref REF  UniXNU-sheng branch/commit (default: main)
  --unixnu-ref REF        UniXNU core ref when auto-fetching missing deps (default: main)
  --nativemetal-ref REF   NativeMetal ref (default: main)
  --uefi-ref REF          uefi-sheng ref (default: official package.yml pin)
  --unixnu PATH           Use this UniXNU checkout instead of auto-fetching
  --nativemetal PATH      Use this NativeMetal checkout
  --uefi PATH             Use this uefi-sheng checkout
  --stock-boot FILE       Override stock HyperOS boot.img path
  --work-dir DIR          Generated checkout dir (default: ./work)
  --output-dir DIR        Staged artifact dir (default: ./dist)
  --refresh-deps          Re-fetch default UniXNU/NativeMetal/uefi-sheng dirs
  -h, --help              Show this help
EOF
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --partition-gib|--macos-partition-gib)
      [ "$#" -ge 2 ] || { echo "error: $1 requires a value" >&2; exit 2; }
      PARTITION_GIB="$2"; shift 2 ;;
    --data-gib)
      [ "$#" -ge 2 ] || { echo "error: $1 requires a value" >&2; exit 2; }
      DATA_GIB="$2"; shift 2 ;;
    --os)
      [ "$#" -ge 2 ] || { echo "error: $1 requires a value" >&2; exit 2; }
      OS_ARG="$2"; shift 2 ;;
    --page-size)
      [ "$#" -ge 2 ] || { echo "error: $1 requires a value" >&2; exit 2; }
      PAGE_SIZE="$2"; shift 2 ;;
    --ram)
      [ "$#" -ge 2 ] || { echo "error: $1 requires a value" >&2; exit 2; }
      RAM="$2"; shift 2 ;;
    --unixnu-sheng-ref)
      [ "$#" -ge 2 ] || { echo "error: $1 requires a value" >&2; exit 2; }
      UNIXNU_SHENG_REF="$2"; shift 2 ;;
    --unixnu-ref)
      [ "$#" -ge 2 ] || { echo "error: $1 requires a value" >&2; exit 2; }
      UNIXNU_REF="$2"; shift 2 ;;
    --nativemetal-ref)
      [ "$#" -ge 2 ] || { echo "error: $1 requires a value" >&2; exit 2; }
      NATIVEMETAL_REF="$2"; shift 2 ;;
    --uefi-ref)
      [ "$#" -ge 2 ] || { echo "error: $1 requires a value" >&2; exit 2; }
      UEFI_REF="$2"; shift 2 ;;
    --unixnu)
      [ "$#" -ge 2 ] || { echo "error: $1 requires a value" >&2; exit 2; }
      UNIXNU_PATH="$2"; shift 2 ;;
    --nativemetal)
      [ "$#" -ge 2 ] || { echo "error: $1 requires a value" >&2; exit 2; }
      NATIVEMETAL_PATH="$2"; shift 2 ;;
    --uefi)
      [ "$#" -ge 2 ] || { echo "error: $1 requires a value" >&2; exit 2; }
      UEFI_PATH="$2"; shift 2 ;;
    --stock-boot)
      [ "$#" -ge 2 ] || { echo "error: $1 requires a value" >&2; exit 2; }
      STOCK_BOOT="$2"; shift 2 ;;
    --data-ramdisk)
      [ "$#" -ge 2 ] || { echo "error: $1 requires a value" >&2; exit 2; }
      DATA_RAMDISK="$2"; INIT_DATA=0; shift 2 ;;
    --init-data) INIT_DATA=1; shift ;;
    --no-init-data) INIT_DATA=0; shift ;;
    --work-dir)
      [ "$#" -ge 2 ] || { echo "error: $1 requires a value" >&2; exit 2; }
      WORK_DIR="$2"; shift 2 ;;
    --output-dir)
      [ "$#" -ge 2 ] || { echo "error: $1 requires a value" >&2; exit 2; }
      OUT_DIR="$2"; shift 2 ;;
    --refresh-deps) REFRESH_DEPS=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "error: unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
done

if [ -z "$PARTITION_GIB" ] || ! [[ "$PARTITION_GIB" =~ ^[0-9]+$ ]] || [ "$PARTITION_GIB" -lt 64 ]; then
  echo "error: --partition-gib expects an integer >= 64 GiB" >&2
  usage >&2
  exit 2
fi
if [ -n "$DATA_GIB" ] && ! [[ "$DATA_GIB" =~ ^[0-9]+$ ]]; then
  echo "error: --data-gib expects a positive integer GiB" >&2
  exit 2
fi
case "$RAM" in
  all|8gb|12gb|16gb|8|12|16) ;;
  *) echo "error: --ram must be all, 8gb, 12gb or 16gb" >&2; exit 2 ;;
esac

mkdir -p "$WORK_DIR" "$OUT_DIR"
WORK_DIR="$(cd "$WORK_DIR" && pwd)"
OUT_DIR="$(cd "$OUT_DIR" && pwd)"

fetch_repo() {
  local url="$1" ref="$2" dest="$3" submodules="$4"
  [ -n "$dest" ] && [ "$dest" != "/" ] || { echo "unsafe destination: $dest" >&2; exit 2; }
  rm -rf -- "$dest"
  mkdir -p "$dest"
  git -C "$dest" init -q
  git -C "$dest" remote add origin "$url"
  git -C "$dest" fetch --depth 1 origin "$ref"
  git -C "$dest" checkout -q --detach FETCH_HEAD
  if [ "$submodules" = 1 ]; then
    git -C "$dest" submodule update --init --recursive --depth 1
  fi
  echo "fetched $url @ $ref -> $(git -C "$dest" rev-parse --short HEAD)" >&2
}

# Always refresh the device repository to the requested latest ref.
DEVICE="$WORK_DIR/UniXNU-sheng"
bash "$ROOT/scripts/fetch-unixnu-sheng.sh" "$DEVICE" "$UNIXNU_SHENG_REF"

# Dependencies: use explicit paths if provided; otherwise fetch missing default dirs.
if [ -n "$UNIXNU_PATH" ]; then
  [ -f "$UNIXNU_PATH/unixnu" ] || { echo "error: $UNIXNU_PATH is not a UniXNU checkout" >&2; exit 1; }
else
  UNIXNU_PATH="$WORK_DIR/UniXNU"
  if [ "$REFRESH_DEPS" = 1 ] || [ ! -f "$UNIXNU_PATH/unixnu" ]; then
    fetch_repo "https://github.com/UniXNU/UniXNU.git" "$UNIXNU_REF" "$UNIXNU_PATH" 1
  fi
fi
if [ -n "$NATIVEMETAL_PATH" ]; then
  [ -d "$NATIVEMETAL_PATH" ] || { echo "error: NativeMetal directory not found: $NATIVEMETAL_PATH" >&2; exit 1; }
else
  NATIVEMETAL_PATH="$WORK_DIR/NativeMetal"
  if [ "$REFRESH_DEPS" = 1 ] || [ ! -d "$NATIVEMETAL_PATH" ] || [ -z "$(ls -A "$NATIVEMETAL_PATH" 2>/dev/null || true)" ]; then
    fetch_repo "https://github.com/UniXNU/NativeMetal.git" "$NATIVEMETAL_REF" "$NATIVEMETAL_PATH" 0
  fi
fi
if [ -n "$UEFI_PATH" ]; then
  [ -d "$UEFI_PATH" ] || { echo "error: uefi-sheng directory not found: $UEFI_PATH" >&2; exit 1; }
else
  UEFI_PATH="$WORK_DIR/uefi-sheng"
  if [ "$REFRESH_DEPS" = 1 ] || [ ! -d "$UEFI_PATH" ] || [ -z "$(ls -A "$UEFI_PATH" 2>/dev/null || true)" ]; then
    fetch_repo "https://github.com/UniXNU/uefi-sheng.git" "$UEFI_REF" "$UEFI_PATH" 0
  fi
fi
UNIXNU_PATH="$(cd "$UNIXNU_PATH" && pwd)"
NATIVEMETAL_PATH="$(cd "$NATIVEMETAL_PATH" && pwd)"
UEFI_PATH="$(cd "$UEFI_PATH" && pwd)"

python3 "$ROOT/tools/apply_fix_lock_state_patches.py" "$UNIXNU_PATH"

patch_args=("$DEVICE" --partition-gib "$PARTITION_GIB" --report "$WORK_DIR/unixnu-patch.json" \
            --github-output "$WORK_DIR/unixnu-patch.env" --unixnu "$UNIXNU_PATH")
if [ -n "$DATA_GIB" ]; then
  patch_args+=(--data-gib "$DATA_GIB")
fi
python3 "$ROOT/tools/patch_unixnu_sheng.py" "${patch_args[@]}"
DATA_GIB_ACTUAL="$(python3 - "$WORK_DIR/unixnu-patch.json" <<'PY'
import json, sys
print(json.load(open(sys.argv[1]))["data_gib"])
PY
)"

export UNIXNU_DATA_GIB="$DATA_GIB_ACTUAL"
export NATIVE_METAL_DIR="$NATIVEMETAL_PATH"
export UNIXNU_NATIVEMETAL_DIR="$NATIVEMETAL_PATH"
export UNIXNU_UNIQUE_CHIP_ID="${UNIXNU_UNIQUE_CHIP_ID:-00000001}"
if [ -z "${UNIXNU_LAB_PASSWORD:-}" ]; then
  export UNIXNU_LAB_PASSWORD="password"
  echo "warning: UNIXNU_LAB_PASSWORD is not set; using default 'password' for user unixnu" >&2
fi

case "$OS_ARG" in
  macos|macos-27|macos-27.3-26C5035r)
    OS_PROFILE="macos-27.3-26C5035r"; CFG_BASE="sheng_macos"; DEFAULT_PAGE="16k" ;;
  27|ipados-27|ipados-27.0.1-24A446)
    OS_PROFILE="ipados-27.0.1-24A446"; CFG_BASE="sheng_ipados27"; DEFAULT_PAGE="16k" ;;
  26|ipados-26|ipados-26.2-23F84)
    OS_PROFILE="ipados-26.2-23F84"; CFG_BASE="sheng_ipados26"; DEFAULT_PAGE="4k" ;;
  17|ipados-17|ipados-17.0-21A5248v)
    OS_PROFILE="ipados-17.0-21A5248v"; CFG_BASE="sheng"; DEFAULT_PAGE="4k" ;;
  *) echo "error: unsupported --os '$OS_ARG'" >&2; exit 2 ;;
esac
PAGE_EFFECTIVE="${PAGE_SIZE:-$DEFAULT_PAGE}"
case "$PAGE_EFFECTIVE" in
  16k|16K|16384) PAGE_EFFECTIVE="16k" ;;
  4k|4K|4096) PAGE_EFFECTIVE="4k" ;;
  *) echo "error: --page-size must be 16k or 4k" >&2; exit 2 ;;
esac
if [ "$PAGE_EFFECTIVE" = "4k" ] && { [ "$OS_PROFILE" = "macos-27.3-26C5035r" ] || [ "$OS_PROFILE" = "ipados-27.0.1-24A446" ]; }; then
  CFG_DIR="${CFG_BASE}_4k"
else
  CFG_DIR="$CFG_BASE"
fi

# Drop a stale seed when the partition/Data geometry changes; package.sh then
# creates the new seed and rebuilds the kernel bound to its UUID.
STATE_FILE="$WORK_DIR/dualboot-build-state"
BUILD_ID="${PARTITION_GIB}/${DATA_GIB_ACTUAL}/${OS_ARG}/${PAGE_EFFECTIVE}"
if [ "$(cat "$STATE_FILE" 2>/dev/null || true)" != "$BUILD_ID" ]; then
  rm -f "$UNIXNU_PATH/out/sheng/$OS_PROFILE/$CFG_DIR/runtime/data.dbr" \
        "$UNIXNU_PATH/out/sheng/$OS_PROFILE/$CFG_DIR/runtime/inputs.json"
  printf '%s\n' "$BUILD_ID" > "$STATE_FILE"
fi

pkg_args=(--os "$OS_ARG" --page-size "$PAGE_EFFECTIVE" --ram "$RAM" --gpu-backend native \
          --unixnu "$UNIXNU_PATH" --uefi "$UEFI_PATH")
if [ -n "$DATA_RAMDISK" ]; then
  pkg_args+=(--data-ramdisk "$DATA_RAMDISK")
elif [ "$INIT_DATA" = 1 ]; then
  pkg_args+=(--init-data)
fi

echo "building official UniXNU-sheng artifacts: partition=${PARTITION_GIB}GiB data=${DATA_GIB_ACTUAL}GiB os=${OS_ARG} page=${PAGE_EFFECTIVE} ram=${RAM}"
(cd "$DEVICE" && scripts/package.sh "${pkg_args[@]}")

WORK_OUT="$UNIXNU_PATH/out/sheng/$OS_PROFILE/$CFG_DIR"
[ -d "$WORK_OUT/boot" ] || { echo "error: official boot output not found: $WORK_OUT/boot" >&2; exit 1; }

if [ -z "$STOCK_BOOT" ]; then
  STOCK_BOOT="$DEVICE/.cache/firmware/sheng/porting-inputs/boot.img"
  if [ ! -f "$STOCK_BOOT" ]; then
    STOCK_BOOT="$(find "$DEVICE/.cache/firmware" -name boot.img -print -quit 2>/dev/null || true)"
  fi
fi
[ -n "$STOCK_BOOT" ] && [ -f "$STOCK_BOOT" ] || {
  echo "error: stock HyperOS boot.img not found; pass --stock-boot FILE or let official firmware extraction run" >&2
  exit 1
}

rm -rf "$OUT_DIR/seed" "$OUT_DIR/images" "$OUT_DIR/dualboot"
mkdir -p "$OUT_DIR/seed" "$OUT_DIR/images" "$OUT_DIR/dualboot"
cp -f "$WORK_OUT"/boot/boot*.img "$OUT_DIR/images/"
for rel in payload/payload.img kernel/kernel.macho package.manifest.json; do
  [ -f "$WORK_OUT/$rel" ] && cp -f "$WORK_OUT/$rel" "$OUT_DIR/images/"
done
if [ -f "$WORK_OUT/runtime/data.dbr" ]; then
  cp -f "$WORK_OUT/runtime/data.dbr" "$OUT_DIR/seed/"
  [ -f "$WORK_OUT/runtime/inputs.json" ] && cp -f "$WORK_OUT/runtime/inputs.json" "$OUT_DIR/seed/"
fi

make -C "$ROOT" selector
python3 "$ROOT/tools/build_dualboot_images.py" \
  --boot-dir "$WORK_OUT/boot" \
  --stock-boot "$STOCK_BOOT" \
  --selector "$ROOT/firmware/selector/build/selector.bin" \
  --output-dir "$OUT_DIR/dualboot" \
  --patch-report "$WORK_DIR/unixnu-patch.json"

echo "dual-boot build complete"
echo "  device: $DEVICE ($(git -C "$DEVICE" rev-parse --short HEAD))"
echo "  patch:  $WORK_DIR/unixnu-patch.json"
echo "  seed:   $OUT_DIR/seed"
echo "  images: $OUT_DIR/images"
echo "  dualboot: $OUT_DIR/dualboot"
