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

load_with_params() {
    dir="$1"
    ko="$2"
    [ -f "$ko" ] || return 1
    name=$(basename "$ko" .ko)
    mod_norm=$(echo "$name" | tr '-' '_')
    if grep -qw "^${mod_norm}" /proc/modules; then
        return 0
    fi

    # Extract any `<module>.<param>=<val>` arguments from /proc/cmdline (e.g. focaltech_ts_i2c.tpsensor=focaltech_ts)
    params=""
    for tok in $(cat /proc/cmdline 2>/dev/null); do
        case "$tok" in
            "${name}."*)
                params="$params ${tok#${name}.}"
                ;;
            "${mod_norm}."*)
                params="$params ${tok#${mod_norm}.}"
                ;;
        esac
    done

    modprobe -d "$dir" "$name" >/dev/null 2>&1 || insmod "$ko" $params >/dev/null 2>&1
}

load_from_dir() {
    dir="$1"
    [ -d "$dir" ] || return 1

    # Load shared 5.15 touch framework & display/charger notifier dependencies first
    for dep in panel_event_notifier qcom-pmic-voter xm_adapter_class nopmi-chg \
               xiaomi_touch_game xiaomi_touch lct_tp; do
        dep_norm=$(echo "$dep" | tr '-' '_')
        if ! grep -qw "^${dep_norm}" /proc/modules; then
            if [ -f "$dir/${dep}.ko" ]; then
                load_with_params "$dir" "$dir/${dep}.ko"
            elif [ -f "$dir/${dep_norm}.ko" ]; then
                load_with_params "$dir" "$dir/${dep_norm}.ko"
            else
                modprobe -d "$dir" "$dep" >/dev/null 2>&1 || true
            fi
        fi
    done

    # Load any FocalTech, Goodix, Novatek, or Synaptics touch driver in the directory
    for ko in "$dir"/*focaltech*.ko "$dir"/*fts*.ko "$dir"/*goodix*ts*.ko \
              "$dir"/*goodix*.ko "$dir"/*nt36*.ko "$dir"/*synaptics*.ko "$dir"/*touch*.ko; do
        [ -f "$ko" ] || continue
        case "$(basename "$ko")" in
            *goodix_fp*) continue ;;
        esac
        load_with_params "$dir" "$ko"
    done
}

load_touch_drivers_618() {
    paths="/lib/modules /vendor/lib/modules/1.1 /vendor/lib/modules/6.18-gki /vendor_dlkm/lib/modules"
    modules="ashmem panel_event_notifier xiaomi_touch focaltech_fts_i2c goodix_ts_9896 goodix_ts nt36xxx-i2c synaptics_tcm_ts leds-qpnp-vibrator-ldo-tz adsp_loader_dlkm"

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
    [ -n "$slot" ] || slot=$(sed -n 's/.*androidboot\.slot_suffix *= *"\([^"]*\)".*/\1/p' /proc/bootconfig 2>/dev/null | head -n1)
    mounted=0
    mapped=0
    vdlkm_dir="/vendor_dlkm/lib/modules"

    # Wait briefly for super block device at early on-boot before dynamic mapping
    i=0
    while [ ! -e /dev/block/by-name/super ] && [ "$i" -lt 15 ]; do
        sleep 0.2
        i=$((i + 1))
    done

    for d in /vendor_dlkm/lib/modules /vendor/lib/modules /lib/modules; do
        [ -d "$d" ] && load_from_dir "$d"
    done

    # Load from active vendor_dlkm, or fall back to sibling slot's vendor_dlkm / vendor modules
    # if the active ROM keeps modules in _a or inside /vendor/lib/modules
    if ! grep -qiE "fts_ts|goodix_ts|nt36|synaptics" /proc/bus/input/devices 2>/dev/null; then
        try_slots="$slot"
        [ "$slot" != "_a" ] && try_slots="$try_slots _a"
        [ "$slot" != "_b" ] && try_slots="$try_slots _b"
        for try_s in $try_slots; do
            for part_prefix in vendor_dlkm vendor; do
                part="${part_prefix}${try_s}"
                blk="/dev/block/mapper/${part}"
                mapped_here=0
                if [ ! -e "$blk" ] && command -v lptools >/dev/null 2>&1; then
                    lptools map "$part" >/dev/null 2>&1 && mapped_here=1
                    sleep 0.2
                fi
                [ -e "$blk" ] || blk="/dev/block/by-name/${part}"
                mkdir -p /tmp/vdlkm_ts
                if [ -e "$blk" ] && mount -o ro "$blk" /tmp/vdlkm_ts >/dev/null 2>&1; then
                    for sub in lib/modules lib/modules/1.1; do
                        [ -d "/tmp/vdlkm_ts/$sub" ] && load_from_dir "/tmp/vdlkm_ts/$sub"
                    done
                    umount /tmp/vdlkm_ts >/dev/null 2>&1
                fi
                rmdir /tmp/vdlkm_ts >/dev/null 2>&1
                if [ "$mapped_here" = "1" ] && command -v lptools >/dev/null 2>&1; then
                    lptools unmap "$part" >/dev/null 2>&1 || true
                fi
                if grep -qiE "fts_ts|goodix_ts|nt36|synaptics" /proc/bus/input/devices 2>/dev/null; then
                    break 2
                fi
            done
        done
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
