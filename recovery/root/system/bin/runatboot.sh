#!/system/bin/sh
#
#	This file is part of the OrangeFox Recovery Project
# 	Copyright (C) 2024 The OrangeFox Recovery Project
#
#	OrangeFox is free software: you can redistribute it and/or modify
#	it under the terms of the GNU General Public License as published by
#	the Free Software Foundation, either version 3 of the License, or
#	any later version.
#
#	OrangeFox is distributed in the hope that it will be useful,
#	but WITHOUT ANY WARRANTY; without even the implied warranty of
#	MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#	GNU General Public License for more details.
#
# 	This software is released under GPL version 3 or any later version.
#	See <http://www.gnu.org/licenses/>.
#
# 	Please maintain this if you use this script or any part of it
#

load_touch_drivers() {
    paths="/lib/modules /vendor/lib/modules/1.1 /vendor/lib/modules/6.18-gki /vendor_dlkm/lib/modules";
    modules="ashmem xiaomi_touch focaltech_fts_i2c goodix_ts nt36xxx-i2c synaptics_tcm_ts leds-qpnp-vibrator-ldo-tz adsp_loader_dlkm";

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

load_touch_drivers;
exit 0;
