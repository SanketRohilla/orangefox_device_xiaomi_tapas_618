#!/system/bin/sh
#
#       This file is part of the OrangeFox Recovery Project
#       Copyright (C) 2024 The OrangeFox Recovery Project
#
#       OrangeFox is free software: you can redistribute it and/or modify
#       it under the terms of the GNU General Public License as published by
#       the Free Software Foundation, either version 3 of the License, or
#       any later version.
#
#       OrangeFox is distributed in the hope that it will be useful,
#       but WITHOUT ANY WARRANTY; without even the implied warranty of
#       MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#       GNU General Public License for more details.
#
#       This software is released under GPL version 3 or any later version.
#       See <http://www.gnu.org/licenses/>.
#
#       Please maintain this if you use this script or any part of it
#

load_from_dir() {
    dir="$1"
    [ -d "$dir" ] || return 1

    # Load shared Xiaomi touch framework first if present
    if ! grep -qw "^xiaomi_touch" /proc/modules; then
        modprobe -d "$dir" xiaomi_touch >/dev/null 2>&1 || \
            { [ -f "$dir/xiaomi_touch.ko" ] && insmod "$dir/xiaomi_touch.ko" >/dev/null 2>&1; }
    fi

    # Load any FocalTech, Goodix, Novatek, or Synaptics touch driver in the directory
    for ko in "$dir"/*focaltech*.ko "$dir"/*fts*.ko "$dir"/*goodix*.ko \
              "$dir"/*nt36*.ko "$dir"/*synaptics*.ko "$dir"/*touch*.ko; do
        [ -f "$ko" ] || continue
        name=$(basename "$ko" .ko)
        mod_norm=$(echo "$name" | tr '-' '_')
        if ! grep -qw "^${mod_norm}" /proc/modules; then
            modprobe -d "$dir" "$name" >/dev/null 2>&1 || insmod "$ko" >/dev/null 2>&1
        fi
    done
}

load_touch_drivers_618() {
    paths="/lib/modules /vendor/lib/modules/1.1 /vendor/lib/modules/6.18-gki /vendor_dlkm/lib/modules"
    modules="ashmem xiaomi_touch focaltech_fts_i2c goodix_ts nt36xxx-i2c synaptics_tcm_ts leds-qpnp-vibrator-ldo-tz adsp_loader_dlkm"

    for module in $modules; do
        mod_norm=$(echo "$module" | tr '-' '_')
        if ! grep -qw "^${mod_norm}" /proc/modules; then
            for path in $paths; do
                if [ -d "$path" ]; then
                    modprobe -d "$path" "$module" >/dev/null 2>&1 && break
                    [ -f "$path/${module}.ko" ] && insmod "$path/${module}.ko" >/dev/null 2>&1 && break
                fi
            done
        fi
    done
}

load_touch_drivers_515() {
    slot=$(getprop ro.boot.slot_suffix)
    [ -n "$slot" ] || slot=$(sed -n 's/.*androidboot\.slot_suffix=\([^ ]*\).*/\1/p' /proc/cmdline)
    mounted=0
    mapped=0
    vdlkm_dir="/vendor_dlkm/lib/modules"

    # Wait briefly for super block device at early on-boot before dynamic mapping
    i=0
    while [ ! -e /dev/block/by-name/super ] && [ "$i" -lt 15 ]; do
        sleep 0.2
        i=$((i + 1))
    done

    # Mount active slot's vendor_dlkm read-only, mapping it via lptools if not yet mapped
    if [ ! -d "$vdlkm_dir" ] || [ -z "$(ls -A "$vdlkm_dir" 2>/dev/null)" ]; then
        blk="/dev/block/mapper/vendor_dlkm${slot}"
        if [ ! -e "$blk" ] && command -v lptools >/dev/null 2>&1; then
            lptools map "vendor_dlkm${slot}" >/dev/null 2>&1 && mapped=1
            sleep 0.2
        fi
        [ -e "$blk" ] || blk="/dev/block/by-name/vendor_dlkm${slot}"
        mkdir -p /tmp/vdlkm_ts
        if [ -e "$blk" ] && mount -o ro "$blk" /tmp/vdlkm_ts >/dev/null 2>&1; then
            vdlkm_dir="/tmp/vdlkm_ts/lib/modules"
            mounted=1
        fi
    fi

    load_from_dir "$vdlkm_dir"
    load_from_dir "/vendor/lib/modules"
    load_from_dir "/lib/modules"

    # Unmount & unmap temporary mount so dynamic partitions stay free for OTA/AK3 flashing
    if [ "$mounted" = "1" ]; then
        umount /tmp/vdlkm_ts >/dev/null 2>&1
        rmdir /tmp/vdlkm_ts >/dev/null 2>&1
    fi
    if [ "$mapped" = "1" ] && command -v lptools >/dev/null 2>&1; then
        lptools unmap "vendor_dlkm${slot}" >/dev/null 2>&1 || true
    fi
}

case "$(uname -r)" in
    5.15.*)
        load_touch_drivers_515
        ;;
    *)
        load_touch_drivers_618
        ;;
esac

exit 0
