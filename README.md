# Unofficial OrangeFox Recovery (fox_14.1) Device Tree for Xiaomi Redmi Note 12/13 4G (`tapas` / `topaz` / SM6225-AD) — Linux 6.18.67

Maintainer: `sanketrohilla` (`FOX_BUILD_TYPE=Unofficial`)
Base reference: [`chkndrp/device_xiaomi_sm6225ad-recovery`](https://github.com/chkndrp/device_xiaomi_sm6225ad-recovery) (`fox-14.1`), adapted for the unified `6.18.67-android17-8` kernel (`SanketRohilla/android_kernel_xiaomi_sm6225_6.18`).

## Key 6.18.67 Fixes
- Bundles/loads out-of-tree `ashmem.ko` in `on early-init`, `TW_LOAD_VENDOR_MODULES`, and `runatboot.sh` so OrangeFox UI does not crash-loop on `ashmem_create_region`.
- Replaces stale `5.15` module names and blobs with `6.18.67` drivers (`ashmem.ko`, `xiaomi_touch.ko`, `focaltech_fts_i2c.ko`, `goodix_ts.ko`, `nt36xxx-i2c.ko`, `synaptics_tcm_ts.ko`, `leds-qpnp-vibrator-ldo-tz.ko`, `nopmi-chg.ko`, `sm5602_fg.ko`, `adsp_loader_dlkm.ko`).
- Symlinks `/vendor/lib/modules/6.18-gki -> 1.1` alongside `depmod` metadata.
- Preserves `BOARD_EXCLUDE_KERNEL_FROM_RECOVERY_IMAGE := true` (`HEADER_VER=4`, `KERNEL_SZ=0`) matching `tapas` slotted `recovery_a`/`recovery_b` architecture.
- Built exclusively via GitHub Actions (`.github/workflows/build-ofox-618.yml`).
