#!/usr/bin/env python3
import pathlib
import sys


def replace_once(path: pathlib.Path, old: str, new: str, label: str) -> None:
    text = path.read_text(encoding="utf-8")
    count = text.count(old)
    if count != 1:
        raise RuntimeError(f"[{label}] expected 1 match in {path}, found {count}")
    path.write_text(text.replace(old, new, 1), encoding="utf-8")
    print(f"OK: {label} ({path.name})")


def main() -> int:
    if len(sys.argv) != 2:
        print(f"Usage: {sys.argv[0]} <FOX_DIR>", file=sys.stderr)
        return 2

    fox_dir = pathlib.Path(sys.argv[1])
    rec_dir = fox_dir / "bootable" / "recovery"

    # 1. Default TW_FRAMERATE to 120 Hz cleanly (Soong twrpVarsPlugin ignores device.mk TW_FRAMERATE)
    replace_once(
        rec_dir / "gui" / "objects.hpp",
        "#ifndef TW_FRAMERATE\n#define TW_FRAMERATE 30\n#endif",
        "#ifndef TW_FRAMERATE\n#define TW_FRAMERATE 120\n#endif",
        "objects.hpp TW_FRAMERATE=120",
    )

    # 2. Replace busy-spinning loopTimer() in gui/gui.cpp with clean sleeping poll/nanosleep + event drain
    replace_once(
        rec_dir / "gui" / "gui.cpp",
        """bool InputHandler::processInput(int timeout_ms)
{
\tinput_event ev;
\tint ret = ev_get(&ev, timeout_ms);""",
        """bool InputHandler::processInput(int timeout_ms)
{
\tinput_event ev = {};
\tint ret = ev_get(&ev, timeout_ms);""",
        "gui.cpp zero-init input_event",
    )

    replace_once(
        rec_dir / "gui" / "gui.cpp",
        """static void loopTimer(int input_timeout_ms)
{
\tstatic timespec lastCall;
\tstatic int initialized = 0;

\tif (!initialized)
\t{
\t\tclock_gettime(CLOCK_MONOTONIC, &lastCall);
\t\tinitialized = 1;
\t\treturn;
\t}

\tdo
\t{
\t\tbool got_event = input_handler.processInput(input_timeout_ms); // get inputs but don't send drag notices
\t\ttimespec curTime;
\t\tclock_gettime(CLOCK_MONOTONIC, &curTime);

\t\ttimespec diff = TWFunc::timespec_diff(lastCall, curTime);

\t\t// This is really 2 or TW_FRAMERATE times per second
\t\t// As long as we get events, increase the timeout so we can catch up with input
\t\tlong timeout = got_event ? 500000000 : (1.0 / TW_FRAMERATE * 1000000000);

\t\tif (diff.tv_sec || diff.tv_nsec > timeout)
\t\t{
\t\t\t// int32_t input_time = TWFunc::timespec_diff_ms(lastCall, curTime);
\t\t\t// LOGINFO("loopTimer(): %u ms, count: %u\\n", input_time, count);

\t\t\tlastCall = curTime;
\t\t\tinput_handler.handleDrag(); // send only drag notices if needed
\t\t\treturn;
\t\t}

\t\t// We need to sleep some period time microseconds
\t\t//unsigned int sleepTime = 33333 -(diff.tv_nsec / 1000);
\t\t//usleep(sleepTime); // removed so we can scan for input
\t\tinput_timeout_ms = 0;
\t} while (1);
}""",
        """static void loopTimer(int input_timeout_ms)
{
\tstatic timespec lastCall;
\tstatic int initialized = 0;

\tif (!initialized)
\t{
\t\tclock_gettime(CLOCK_MONOTONIC, &lastCall);
\t\tinitialized = 1;
\t\treturn;
\t}

\tconst long frame_ns = (long)(1000000000.0 / TW_FRAMERATE);
\tint wait_ms = input_timeout_ms;

\tfor (;;)
\t{
\t\tint drained = 0;
\t\twhile (input_handler.processInput(wait_ms))
\t\t{
\t\t\twait_ms = 0;
\t\t\tinput_timeout_ms = 0;
\t\t\tif (++drained >= 64)
\t\t\t\tbreak;
\t\t}
\t\twait_ms = 0;

\t\ttimespec curTime;
\t\tclock_gettime(CLOCK_MONOTONIC, &curTime);
\t\ttimespec diff = TWFunc::timespec_diff(lastCall, curTime);

\t\tif (diff.tv_sec || diff.tv_nsec >= frame_ns)
\t\t{
\t\t\tlastCall = curTime;
\t\t\tinput_handler.handleDrag();
\t\t\treturn;
\t\t}

\t\tlong remaining_ns = frame_ns - diff.tv_nsec;
\t\tif (input_timeout_ms > 0)
\t\t{
\t\t\twait_ms = input_timeout_ms;
\t\t}
\t\telse if (remaining_ns >= 1000000L)
\t\t{
\t\t\twait_ms = (int)(remaining_ns / 1000000L);
\t\t}
\t\telse
\t\t{
\t\t\tstruct timespec ts = { 0, remaining_ns };
\t\t\tnanosleep(&ts, NULL);
\t\t\tclock_gettime(CLOCK_MONOTONIC, &lastCall);
\t\t\tinput_handler.handleDrag();
\t\t\treturn;
\t\t}
\t}
}""",
        "gui.cpp loopTimer sleep + coalescing",
    )

    # 3. Fix GUIConsole::Update() unconditional scrollToEnd + wasted double Render()
    replace_once(
        rec_dir / "gui" / "console.cpp",
        """int GUIConsole::Update(void)
{
\tif (mSlideout && mSlideoutState != visible)
\t{
\t\tif (mSlideoutState == hidden)
\t\t\treturn 0;

\t\tif (mSlideoutState == request_hide)
\t\t\tmSlideoutState = hidden;

\t\tif (mSlideoutState == request_show)
\t\t\tmSlideoutState = visible;

\t\t// Any time we activate the console, we reset the position
\t\tSetVisibleListLocation(rConsole.size() - 1);
\t\tmUpdate = 1;
\t\tscrollToEnd = true;
\t}

\tpthread_mutex_lock(&console_lock);
\tbool addedNewText = AddLines(&gConsole, &gConsoleColor, &mLastCount, &rConsole, &rConsoleColor);
\tpthread_mutex_unlock(&console_lock);
\tif (addedNewText) {
\t\t// someone added new text
\t\t// at least the scrollbar must be updated, even if the new lines are currently not visible
\t\tmUpdate = 1;
\t}

\tif (scrollToEnd) {
\t\t// keep the last line in view
\t\tSetVisibleListLocation(rConsole.size() - 1);
\t}

\tGUIScrollList::Update();

\tif (mUpdate) {
\t\tmUpdate = 0;
\t\tif (Render() == 0)
\t\t\treturn 2;
\t}
\treturn 0;
}""",
        """int GUIConsole::Update(void)
{
\tbool slideoutChanged = false;
\tif (mSlideout && mSlideoutState != visible)
\t{
\t\tif (mSlideoutState == hidden)
\t\t\treturn 0;

\t\tif (mSlideoutState == request_hide)
\t\t\tmSlideoutState = hidden;

\t\tif (mSlideoutState == request_show)
\t\t\tmSlideoutState = visible;

\t\t// Any time we activate the console, we reset the position
\t\tif (!rConsole.empty())
\t\t\tSetVisibleListLocation(rConsole.size() - 1);
\t\tmUpdate = 1;
\t\tscrollToEnd = true;
\t\tslideoutChanged = true;
\t}

\tpthread_mutex_lock(&console_lock);
\tbool addedNewText = AddLines(&gConsole, &gConsoleColor, &mLastCount, &rConsole, &rConsoleColor);
\tpthread_mutex_unlock(&console_lock);
\tif (addedNewText) {
\t\tmUpdate = 1;
\t}

\tif ((addedNewText || slideoutChanged) && scrollToEnd && !rConsole.empty()) {
\t\t// keep the last line in view only when new text arrived or slideout state changed
\t\tSetVisibleListLocation(rConsole.size() - 1);
\t}

\tGUIScrollList::Update();

\tif (mUpdate) {
\t\tmUpdate = 0;
\t\tif (isConditionTrue())
\t\t\treturn 2;
\t}
\treturn 0;
}""",
        "console.cpp eliminate double Render & idle redraw",
    )

    # 4. ScrollList 120Hz fling physics + cached rounded-corner surfaces + opaque fast path
    replace_once(
        rec_dir / "gui" / "scrolllist.cpp",
        "const float SCROLLING_SPEED_DECREMENT = 0.9; // friction",
        "const float SCROLLING_SPEED_DECREMENT = 0.972f; // friction tuned for 120Hz",
        "scrolllist.cpp 120Hz fling friction",
    )

    replace_once(
        rec_dir / "gui" / "scrolllist.cpp",
        """\t\tGGLSurface *surface = nullptr;
\t\tuint32_t* img = nullptr;
\t\tuint32_t* hl_img = nullptr;
\t\tsurface = (GGLSurface *)malloc(sizeof(GGLSurface));
\t\tmemset(surface, 0, sizeof(GGLSurface));
\t\tsurface->version = sizeof(surface);

\t\t// [Yacha] Apply padding correctly to the group background
\t\tif (groupStatus == 1 || groupStatus == 4) { // First or single item
\t\t\t// Add top padding to the background of the first/single element
\t\t\ty -= mItemPaddingTop;
\t\t\th += mItemPaddingTop;
\t\t}

\t\tif (groupStatus == 3 || groupStatus == 4) { // Last or single item
\t\t\t// Add bottom padding to the background of the last/single element
\t\t\th += mItemPaddingBottom;
\t\t}

\t\tif (groupStatus == 1) {
\t\t\tcorners = RoundedCornerFlags::TOP_LEFT | RoundedCornerFlags::TOP_RIGHT;
\t\t} else if (groupStatus == 2) {
\t\t\tr = 0;
\t\t} else if (groupStatus == 3) {
\t\t\tcorners = RoundedCornerFlags::BOTTOM_LEFT | RoundedCornerFlags::BOTTOM_RIGHT;
\t\t} else if (groupStatus == 4) {
\t\t\tcorners = RoundedCornerFlags::ALL;
\t\t}

\t\timg = createShape(w, h, r, s, groupColor, corners);

\t\tsurface->width = w;
\t\tsurface->height = h;
\t\tsurface->stride = w;
\t\tsurface->data = (GGLubyte*)img;
\t\tsurface->format = res_get_pixel_format();

\t\tgr_blit((gr_surface)surface, 0, 0, w, h, x, y);
\t\tif (isHighlight) {
\t\t\thl_img = createShape(w, h, r, s, highlightColor, corners);
\t\t\tsurface->data = (GGLubyte*)hl_img;
\t\t\tgr_blit((gr_surface)surface, 0, 0, w, h, x, y);
\t\t}
\t\tres_free_surface(surface);
\t\tfree(img);
\t\tfree(hl_img);""",
        """\t\t// [Yacha] Apply padding correctly to the group background
\t\tif (groupStatus == 1 || groupStatus == 4) { // First or single item
\t\t\t// Add top padding to the background of the first/single element
\t\t\ty -= mItemPaddingTop;
\t\t\th += mItemPaddingTop;
\t\t}

\t\tif (groupStatus == 3 || groupStatus == 4) { // Last or single item
\t\t\t// Add bottom padding to the background of the last/single element
\t\t\th += mItemPaddingBottom;
\t\t}

\t\tif (groupStatus == 1) {
\t\t\tcorners = RoundedCornerFlags::TOP_LEFT | RoundedCornerFlags::TOP_RIGHT;
\t\t} else if (groupStatus == 2) {
\t\t\tr = 0;
\t\t} else if (groupStatus == 3) {
\t\t\tcorners = RoundedCornerFlags::BOTTOM_LEFT | RoundedCornerFlags::BOTTOM_RIGHT;
\t\t} else if (groupStatus == 4) {
\t\t\tcorners = RoundedCornerFlags::ALL;
\t\t}

\t\tauto get_cached_shape = [](int sw, int sh, int sr, int ss, COLOR col, RoundedCornerFlags sc) -> GGLSurface* {
\t\t\tstruct CachedShape {
\t\t\t\tint w, h, r, s;
\t\t\t\tuint32_t rgba;
\t\t\t\tuint8_t corners;
\t\t\t\tGGLSurface* surf;
\t\t\t\tuint32_t* pixels;
\t\t\t};
\t\t\tstatic std::vector<CachedShape> cache;
\t\t\tstatic size_t next_evict = 0;
\t\t\tuint32_t rgba = ((uint32_t)col.alpha << 24) | ((uint32_t)col.blue << 16) |
\t\t\t                ((uint32_t)col.green << 8) | (uint32_t)col.red;
\t\t\tuint8_t cbits = static_cast<uint8_t>(sc);
\t\t\tfor (const auto& entry : cache) {
\t\t\t\tif (entry.w == sw && entry.h == sh && entry.r == sr && entry.s == ss &&
\t\t\t\t    entry.rgba == rgba && entry.corners == cbits)
\t\t\t\t\treturn entry.surf;
\t\t\t}
\t\t\tuint32_t* px = createShape(sw, sh, sr, ss, col, sc);
\t\t\tGGLSurface* surf = (GGLSurface*)calloc(1, sizeof(GGLSurface));
\t\t\tsurf->version = sizeof(GGLSurface);
\t\t\tsurf->width = sw;
\t\t\tsurf->height = sh;
\t\t\tsurf->stride = sw;
\t\t\tsurf->data = (GGLubyte*)px;
\t\t\tbool fully_opaque = (col.alpha == 255) && (sr == 0 || sc == RoundedCornerFlags::NONE) && (ss == 0);
\t\t\tsurf->format = fully_opaque ? GGL_PIXEL_FORMAT_RGBX_8888 : res_get_pixel_format();
\t\t\tCachedShape item = { sw, sh, sr, ss, rgba, cbits, surf, px };
\t\t\tif (cache.size() < 48) {
\t\t\t\tcache.push_back(item);
\t\t\t} else {
\t\t\t\tfree(cache[next_evict].pixels);
\t\t\t\tres_free_surface(cache[next_evict].surf);
\t\t\t\tcache[next_evict] = item;
\t\t\t\tnext_evict = (next_evict + 1) % cache.size();
\t\t\t}
\t\t\treturn surf;
\t\t};

\t\tif ((r == 0 || corners == RoundedCornerFlags::NONE) && s == 0) {
\t\t\tgr_color(groupColor.red, groupColor.green, groupColor.blue, groupColor.alpha);
\t\t\tgr_fill(x, y, w, h);
\t\t\tif (isHighlight) {
\t\t\t\tgr_color(highlightColor.red, highlightColor.green, highlightColor.blue, highlightColor.alpha);
\t\t\t\tgr_fill(x, y, w, h);
\t\t\t}
\t\t} else {
\t\t\tGGLSurface* bg = get_cached_shape(w, h, r, s, groupColor, corners);
\t\t\tif (bg) gr_blit((gr_surface)bg, 0, 0, w, h, x, y);
\t\t\tif (isHighlight) {
\t\t\t\tGGLSurface* hl = get_cached_shape(w, h, r, s, highlightColor, corners);
\t\t\t\tif (hl) gr_blit((gr_surface)hl, 0, 0, w, h, x, y);
\t\t\t}
\t\t}""",
        "scrolllist.cpp cached group shapes + opaque gr_fill",
    )

    # 5. Fast-path straight rows & non-corner pixels inside createShape() (gui/resources.cpp)
    replace_once(
        rec_dir / "gui" / "resources.cpp",
        """    // Iterate through the entire potential shape buffer
    for (int y = 0; y < h; ++y) {
        for (int x = 0; x < w; ++x) {
            uint32_t final_px = 0; // Pixel color for this position, start with transparent

            // Determine relative coordinates to the nearest rounded corner center (if applicable)
            float rx = x - radius2;          // Relative to left edge circle center X
            float ry = y - radius2;          // Relative to top edge circle center Y
            float rx_right = x - (w - radius2 - 1); // Relative to right edge circle center X
            float ry_bottom = y - (h - radius2 - 1); // Relative to bottom edge circle center Y

            bool in_top_left_corner = (x < radius && y < radius && (corners_to_round & RoundedCornerFlags::TOP_LEFT));
            bool in_top_right_corner = (x >= w - radius && y < radius && (corners_to_round & RoundedCornerFlags::TOP_RIGHT));
            bool in_bottom_left_corner = (x < radius && y >= h - radius && (corners_to_round & RoundedCornerFlags::BOTTOM_LEFT));
            bool in_bottom_right_corner = (x >= w - radius && y >= h - radius && (corners_to_round & RoundedCornerFlags::BOTTOM_RIGHT));

            float dist_sq = -1.0f; // Negative indicates not in a rounded corner check area

            // Calculate squared distance only if inside a potential corner area
            if (in_top_left_corner) {
                dist_sq = rx * rx + ry * ry;
            } else if (in_top_right_corner) {
                dist_sq = rx_right * rx_right + ry * ry;
            } else if (in_bottom_left_corner) {
                dist_sq = rx * rx + ry_bottom * ry_bottom;
            } else if (in_bottom_right_corner) {
                dist_sq = rx_right * rx_right + ry_bottom * ry_bottom;
            }

            // --- Determine pixel color based on fill/stroke and position ---

            if (dist_sq >= 0) { // Pixel is inside a rounded corner's quadrant
                 if (!is_stroking) { // --- Filled Shape ---
                    if (dist_sq <= radius_check) final_px = px;
                    else if (dist_sq <= radius_check_aa) final_px = px_aa;
                    // else final_px remains 0 (transparent)
                } else { // --- Stroked Shape ---
                    if (dist_sq <= radius_check && dist_sq > radius_check_hollow) final_px = px;
                    else if (dist_sq <= radius_check_aa && dist_sq > radius_check_hollow_aa) final_px = px_aa; // Anti-alias edges
                    // else final_px remains 0 (transparent outside stroke or inside hole)
                }
            } else { // Pixel is in the straight part of the rectangle
                 if (!is_stroking) { // --- Filled Shape ---
                    final_px = px;
                 } else { // --- Stroked Shape ---
                     // Check if pixel falls within the stroke thickness on any straight edge
                    if (x < stroke || x >= w - stroke || y < stroke || y >= h - stroke) {
                         // Basic check, add AA possibility near inner edge
                         final_px = px;
                        // Very basic AA attempt on inner edge of straight stroke (can be improved)
                        if (x == stroke || x == w - stroke - 1 || y == stroke || y == h - stroke-1) {
                           final_px = px_aa;
                        }
                    }
                    // else final_px remains 0 (transparent center for stroke)
                 }
            }

            *(data + y * w + x) = final_px;
        }
    }""",
        """    const bool round_tl = (corners_to_round & RoundedCornerFlags::TOP_LEFT);
    const bool round_tr = (corners_to_round & RoundedCornerFlags::TOP_RIGHT);
    const bool round_bl = (corners_to_round & RoundedCornerFlags::BOTTOM_LEFT);
    const bool round_br = (corners_to_round & RoundedCornerFlags::BOTTOM_RIGHT);

    for (int y = 0; y < h; ++y) {
        uint32_t* row = data + y * w;
        const bool in_top = (y < radius);
        const bool in_bot = (y >= h - radius);

        if (!is_stroking && (!in_top || (!round_tl && !round_tr)) && (!in_bot || (!round_bl && !round_br))) {
            std::fill_n(row, w, px);
            continue;
        }

        const bool check_left = (in_top && round_tl) || (in_bot && round_bl);
        const bool check_right = (in_top && round_tr) || (in_bot && round_br);
        int mid_start = check_left ? std::min(radius, w) : 0;
        int mid_end = check_right ? std::max(mid_start, w - radius) : w;

        if (!is_stroking && mid_end > mid_start) {
            std::fill_n(row + mid_start, mid_end - mid_start, px);
        }

        const float ry = in_top ? (y - radius2) : (y - (h - radius2 - 1));
        const float ry_sq = ry * ry;

        for (int pass = 0; pass < 2; ++pass) {
            int xb = (pass == 0) ? 0 : (is_stroking ? mid_start : mid_end);
            int xe = (pass == 0) ? mid_start : w;
            if (!is_stroking && pass == 0 && !check_left) continue;
            if (!is_stroking && pass == 1 && !check_right) continue;
            if (is_stroking && pass == 1) { xb = mid_start; xe = w; }
            if (is_stroking && pass == 0 && mid_start == 0) continue;

            for (int x = xb; x < xe; ++x) {
                uint32_t final_px = 0;
                const bool in_tl = (x < radius && in_top && round_tl);
                const bool in_tr = (x >= w - radius && in_top && round_tr);
                const bool in_bl = (x < radius && in_bot && round_bl);
                const bool in_br = (x >= w - radius && in_bot && round_br);

                if (in_tl || in_tr || in_bl || in_br) {
                    const float rx = (in_tl || in_bl) ? (x - radius2) : (x - (w - radius2 - 1));
                    const float dist_sq = rx * rx + ry_sq;
                    if (!is_stroking) {
                        if (dist_sq <= radius_check) final_px = px;
                        else if (dist_sq <= radius_check_aa) final_px = px_aa;
                    } else {
                        if (dist_sq <= radius_check && dist_sq > radius_check_hollow) final_px = px;
                        else if (dist_sq <= radius_check_aa && dist_sq > radius_check_hollow_aa) final_px = px_aa;
                    }
                } else {
                    if (!is_stroking) {
                        final_px = px;
                    } else if (x < stroke || x >= w - stroke || y < stroke || y >= h - stroke) {
                        final_px = px;
                        if (x == stroke || x == w - stroke - 1 || y == stroke || y == h - stroke - 1)
                            final_px = px_aa;
                    }
                }
                row[x] = final_px;
            }
        }
    }""",
        "resources.cpp fast-path createShape",
    )

    # 6. Skip redundant CRTC_ID + ALLOW_MODESET on every DRM page flip
    replace_once(
        rec_dir / "minuitwrp" / "graphics_drm.cpp",
        """static void update_plane_fb() {
  uint32_t i, prop_id;

  /* Set atomic req */
  drmModeAtomicReqPtr atomic_req = drmModeAtomicAlloc();
  if (!atomic_req) {
     printf("Atomic Alloc failed. Could not update fb_id\\n");
     return;
  }

  /* Add conn-crtc association property required
   * for driver to recognize quadpipe topology.
   */
  add_prop(&conn_res, connector, Connector, main_monitor_connector->connector_id,
           "CRTC_ID", main_monitor_crtc->crtc_id);

  /* Add property */
  for(i = 0; i < number_of_lms; i++)
    drmModeAtomicAddProperty(atomic_req, plane_res[i].plane->plane_id,
                             fb_prop_id, drm_surfaces[current_buffer]->fb_id);

  /* Commit changes */
  int32_t ret;
  ret = drmModeAtomicCommit(drm_fd, atomic_req,
                 DRM_MODE_ATOMIC_ALLOW_MODESET, NULL);

  drmModeAtomicFree(atomic_req);

  if (ret)
    printf("Atomic commit failed ret=%d\\n", ret);

}""",
        """static void update_plane_fb() {
  static bool modeset_done = false;
  uint32_t i, prop_id;

  drmModeAtomicReqPtr atomic_req = drmModeAtomicAlloc();
  if (!atomic_req) {
     printf("Atomic Alloc failed. Could not update fb_id\\n");
     return;
  }

  if (!modeset_done) {
    add_prop(&conn_res, connector, Connector, main_monitor_connector->connector_id,
             "CRTC_ID", main_monitor_crtc->crtc_id);
  }

  for(i = 0; i < number_of_lms; i++)
    drmModeAtomicAddProperty(atomic_req, plane_res[i].plane->plane_id,
                             fb_prop_id, drm_surfaces[current_buffer]->fb_id);

  int32_t ret = drmModeAtomicCommit(drm_fd, atomic_req,
                 modeset_done ? 0 : DRM_MODE_ATOMIC_ALLOW_MODESET, NULL);
  drmModeAtomicFree(atomic_req);

  if (!ret) {
    modeset_done = true;
    return;
  }

  if (modeset_done) {
    atomic_req = drmModeAtomicAlloc();
    if (atomic_req) {
      add_prop(&conn_res, connector, Connector, main_monitor_connector->connector_id,
               "CRTC_ID", main_monitor_crtc->crtc_id);
      for(i = 0; i < number_of_lms; i++)
        drmModeAtomicAddProperty(atomic_req, plane_res[i].plane->plane_id,
                                 fb_prop_id, drm_surfaces[current_buffer]->fb_id);
      ret = drmModeAtomicCommit(drm_fd, atomic_req, DRM_MODE_ATOMIC_ALLOW_MODESET, NULL);
      drmModeAtomicFree(atomic_req);
    }
  }

  if (ret)
    printf("Atomic commit failed ret=%d\\n", ret);
}""",
        "graphics_drm.cpp non-modeset atomic flip",
    )

    # 7. Keep CPU governor at performance on boot (even if .foxs saved fox_boot_balance_check=1)
    replace_once(
        rec_dir / "data.cpp",
        """  mPersist.SetValue(FOX_PERFORMANCE_CHECK, "0");
  mPersist.SetValue(FOX_BALANCE_CHECK, "1");""",
        """  mPersist.SetValue(FOX_PERFORMANCE_CHECK, "1");
  mPersist.SetValue(FOX_BALANCE_CHECK, "0");""",
        "data.cpp default FOX_PERFORMANCE_CHECK=1",
    )

    replace_once(
        rec_dir / "twrp-functions.cpp",
        """  if (DataManager::GetIntValue(FOX_BALANCE_CHECK) == 1)
    {
      std::string balance = TWFunc::Get_Balanced_Governor();
      DataManager::SetValue(FOX_GOVERNOR_STABLE, balance);

      for (i = 0; i < 9; i++)
\t{
\t  std::string k = to_string(i);
\t  a = cpu_one + k + cpu_two;
\t  if (TWFunc::Path_Exists(a))
\t    TWFunc::write_to_file(a, balance);
\t}
    }""",
        """  if (DataManager::GetIntValue(FOX_BALANCE_CHECK) == 1 &&
      DataManager::GetIntValue(FOX_POWERSAVE_CHECK) != 1)
    {
      DataManager::SetValue(FOX_GOVERNOR_STABLE, performance);

      for (i = 0; i < 9; i++)
\t{
\t  std::string k = to_string(i);
\t  a = cpu_one + k + cpu_two;
\t  if (TWFunc::Path_Exists(a))
\t    TWFunc::write_to_file(a, performance);
\t}
    }""",
        "twrp-functions.cpp keep performance governor over balance",
    )

    # 8. Wire KTD2691 V4L2 cam-flash-dev torch + lazy camera.ko loader into GUIAction::flashlightImpl
    replace_once(
        rec_dir / "gui" / "action.cpp",
        "#include <linux/input.h>",
        """#include <linux/input.h>
#include <linux/videodev2.h>
#include <sys/mount.h>
#include <sys/syscall.h>
#include <errno.h>""",
        "action.cpp v4l2/mount includes",
    )

    replace_once(
        rec_dir / "gui" / "action.cpp",
        """int GUIAction::flashlightImpl(std::string arg __unused)
{""",
        """namespace {
#ifndef VIDIOC_CAM_CONTROL
struct cam_control_k {
    uint32_t op_code;
    uint32_t size;
    uint32_t handle_type;
    uint32_t reserved;
    uint64_t handle;
};
#define VIDIOC_CAM_CONTROL _IOWR('V', BASE_VIDIOC_PRIVATE, struct cam_control_k)
#endif

struct cam_cmd_buf_desc_k {
    int32_t mem_handle;
    uint32_t offset;
    uint32_t size;
    uint32_t length;
    uint32_t type;
    uint32_t meta_data;
};
struct cam_packet_header_k {
    uint32_t op_code;
    uint32_t size;
    uint64_t request_id;
    uint32_t flags;
    uint32_t padding;
};
struct cam_packet_k {
    struct cam_packet_header_k header;
    uint32_t cmd_buf_offset;
    uint32_t num_cmd_buf;
    uint32_t io_configs_offset;
    uint32_t num_io_configs;
    uint32_t patch_offset;
    uint32_t num_patches;
    uint32_t kmd_cmd_buf_index;
    uint32_t kmd_cmd_buf_offset;
    uint64_t payload[1];
};
struct cam_config_dev_cmd_k {
    int32_t session_handle;
    int32_t dev_handle;
    uint64_t offset;
    uint64_t packet_handle;
};
struct cam_release_dev_cmd_k {
    int32_t session_handle;
    int32_t dev_handle;
};
struct cam_req_mgr_session_info_k {
    int32_t session_hdl;
    int32_t reserved;
};
struct cam_mem_alloc_out_params_k {
    uint32_t buf_handle;
    int32_t fd;
    uint64_t vaddr;
};
struct cam_mem_mgr_alloc_cmd_k {
    uint64_t len;
    uint64_t align;
    int32_t mmu_hdls[16];
    uint32_t num_hdl;
    uint32_t flags;
    struct cam_mem_alloc_out_params_k out;
};
struct cam_mem_mgr_release_cmd_k {
    int32_t buf_handle;
    uint32_t reserved;
};
struct __attribute__((packed)) cam_sensor_acquire_dev_k {
    uint32_t session_handle;
    uint32_t device_handle;
    uint32_t handle_type;
    uint32_t reserved;
    uint64_t info_handle;
};
struct __attribute__((packed)) cam_flash_init_k {
    uint32_t flash_type;
    uint8_t reserved;
    uint8_t cmd_type;
    uint16_t reserved1;
};
struct __attribute__((packed)) cam_cmd_i2c_info_k {
    uint32_t slave_addr;
    uint8_t i2c_freq_mode;
    uint8_t cmd_type;
    uint16_t reserved;
};
struct __attribute__((packed)) cam_power_settings_k {
    uint16_t power_seq_type;
    uint16_t reserved;
    uint32_t config_val_low;
    uint32_t config_val_high;
};
struct __attribute__((packed)) cam_cmd_power_k {
    uint32_t count;
    uint8_t reserved;
    uint8_t cmd_type;
    uint16_t more_reserved;
    struct cam_power_settings_k power_settings[1];
};
struct __attribute__((packed)) i2c_rdwr_header_k {
    uint32_t count;
    uint8_t op_code;
    uint8_t cmd_type;
    uint8_t data_type;
    uint8_t addr_type;
};
struct __attribute__((packed)) i2c_random_wr_payload_k {
    uint32_t reg_addr;
    uint32_t reg_data;
};
struct __attribute__((packed)) cam_cmd_i2c_random_wr_k {
    struct i2c_rdwr_header_k header;
    struct i2c_random_wr_payload_k random_wr_payload[2];
};

static bool find_v4l_dev_by_name(const char* dev_prefix, const char* expected_name, std::string& out_dev) {
    DIR* dir = opendir("/sys/class/video4linux");
    if (!dir) return false;
    struct dirent* ent;
    while ((ent = readdir(dir)) != nullptr) {
        if (strncmp(ent->d_name, dev_prefix, strlen(dev_prefix)) != 0)
            continue;
        std::string name_path = std::string("/sys/class/video4linux/") + ent->d_name + "/name";
        std::string val;
        if (TWFunc::read_file(name_path, val) == 0) {
            if (val.find(expected_name) != std::string::npos) {
                out_dev = std::string("/dev/") + ent->d_name;
                closedir(dir);
                return true;
            }
        }
    }
    closedir(dir);
    return false;
}

static bool try_finit_module(const char* ko_path) {
    int fd = open(ko_path, O_RDONLY | O_CLOEXEC);
    if (fd < 0) return false;
    int rc = syscall(__NR_finit_module, fd, "", 0);
    close(fd);
    return (rc == 0 || errno == EEXIST);
}

static bool try_finit_flash_dir(const std::string& dir) {
    static const char* dep_mods[] = {
        "qcom-scm.ko", "qcom_scm.ko",
        "mem-prot.ko", "mem_prot.ko",
        "secure_buffer.ko", "mem_buf_dev.ko",
        "leds-qti-flash.ko", "leds_qti_flash.ko",
    };
    for (const char* m : dep_mods) {
        try_finit_module((dir + "/" + m).c_str());
    }
    return try_finit_module((dir + "/camera.ko").c_str());
}

static bool ensure_cam_flash_ready(std::string& crm_dev, std::string& flash_dev) {
    if (find_v4l_dev_by_name("video", "cam-req-mgr", crm_dev) &&
        find_v4l_dev_by_name("v4l-subdev", "cam-flash-dev", flash_dev))
        return true;

    bool loaded = false;
    // Prefer vendor_dlkm matching the booted kernel first, then recovery prebuilt fallbacks
    const char* direct_dirs[] = {
        "/vendor_dlkm/lib/modules",
        "/vendor/lib/modules/1.1",
        "/vendor/lib/modules",
        "/lib/modules",
    };
    for (const char* d : direct_dirs) {
        if (try_finit_flash_dir(d)) {
            loaded = true;
            break;
        }
    }

    if (!loaded) {
        std::string slot = android::base::GetProperty("ro.boot.slot_suffix", "");
        std::string blk = "/dev/block/mapper/vendor_dlkm" + slot;
        bool mapped_here = false;
        if (!TWFunc::Path_Exists(blk)) {
            TWFunc::Exec_Cmd("lptools map vendor_dlkm" + slot + " >/dev/null 2>&1", false);
            usleep(100000);
            mapped_here = TWFunc::Path_Exists(blk);
        }
        if (TWFunc::Path_Exists(blk)) {
            mkdir("/tmp/_vdlkm_fl", 0755);
            if (mount(blk.c_str(), "/tmp/_vdlkm_fl", "ext4", MS_RDONLY, nullptr) == 0 ||
                mount(blk.c_str(), "/tmp/_vdlkm_fl", "erofs", MS_RDONLY, nullptr) == 0) {
                loaded = try_finit_flash_dir("/tmp/_vdlkm_fl/lib/modules");
                umount("/tmp/_vdlkm_fl");
            }
            rmdir("/tmp/_vdlkm_fl");
        }
        if (mapped_here) {
            TWFunc::Exec_Cmd("lptools unmap vendor_dlkm" + slot + " >/dev/null 2>&1", false);
        }
    }

    for (int i = 0; i < 20; ++i) {
        if (find_v4l_dev_by_name("video", "cam-req-mgr", crm_dev) &&
            find_v4l_dev_by_name("v4l-subdev", "cam-flash-dev", flash_dev))
            return true;
        usleep(25000);
    }
    return false;
}

static bool alloc_cam_buf(int crm_fd, struct cam_mem_alloc_out_params_k& out, void*& ptr) {
    struct cam_mem_mgr_alloc_cmd_k cmd = {};
    cmd.len = 4096;
    cmd.align = 4096;
    cmd.flags = (1U << 3) | (1U << 4) | (1U << 6); // KMD_ACCESS | UMD_ACCESS | CMD_BUF_TYPE
    struct cam_control_k ctrl = { 0x109 + 9, sizeof(cmd), 1, 0, (uint64_t)(uintptr_t)&cmd };
    if (ioctl(crm_fd, VIDIOC_CAM_CONTROL, &ctrl) < 0)
        return false;
    out = cmd.out;
    ptr = mmap(nullptr, 4096, PROT_READ | PROT_WRITE, MAP_SHARED, out.fd, 0);
    if (ptr == MAP_FAILED) {
        ptr = nullptr;
        return false;
    }
    memset(ptr, 0, 4096);
    return true;
}

static void free_cam_buf(int crm_fd, struct cam_mem_alloc_out_params_k& out, void*& ptr) {
    if (ptr) {
        munmap(ptr, 4096);
        ptr = nullptr;
    }
    if (out.buf_handle) {
        struct cam_mem_mgr_release_cmd_k rel = { (int32_t)out.buf_handle, 0 };
        struct cam_control_k ctrl = { 0x109 + 11, sizeof(rel), 1, 0, (uint64_t)(uintptr_t)&rel };
        ioctl(crm_fd, VIDIOC_CAM_CONTROL, &ctrl);
        out.buf_handle = 0;
    }
    if (out.fd >= 0) {
        close(out.fd);
        out.fd = -1;
    }
}

static bool ktd2691_set_torch(bool enable) {
    static int s_crm_fd = -1;
    static int s_fl_fd = -1;
    static int32_t s_session_hdl = -1;
    static int32_t s_dev_hdl = -1;

    auto release_handles = []() {
        if (s_fl_fd >= 0 && s_session_hdl >= 0 && s_dev_hdl >= 0) {
            struct cam_release_dev_cmd_k rel = { s_session_hdl, s_dev_hdl };
            struct cam_control_k ctrl = { 0x106, sizeof(rel), 1, 0, (uint64_t)(uintptr_t)&rel };
            ioctl(s_fl_fd, VIDIOC_CAM_CONTROL, &ctrl);
        }
        if (s_crm_fd >= 0 && s_session_hdl >= 0) {
            struct cam_req_mgr_session_info_k ses = { s_session_hdl, 0 };
            struct cam_control_k ctrl = { 0x109 + 3, sizeof(ses), 1, 0, (uint64_t)(uintptr_t)&ses };
            ioctl(s_crm_fd, VIDIOC_CAM_CONTROL, &ctrl);
        }
        if (s_fl_fd >= 0) { close(s_fl_fd); s_fl_fd = -1; }
        if (s_crm_fd >= 0) { close(s_crm_fd); s_crm_fd = -1; }
        s_session_hdl = -1;
        s_dev_hdl = -1;
    };

    if (!enable) {
        if (s_crm_fd < 0 || s_fl_fd < 0) {
            release_handles();
            return true;
        }
        struct cam_mem_alloc_out_params_k pkt_m = {}, wr_m = {};
        pkt_m.fd = -1; wr_m.fd = -1;
        void *pkt_p = nullptr, *wr_p = nullptr;
        if (alloc_cam_buf(s_crm_fd, pkt_m, pkt_p) && alloc_cam_buf(s_crm_fd, wr_m, wr_p)) {
            auto* wr = (struct cam_cmd_i2c_random_wr_k*)wr_p;
            wr->header.count = 1;
            wr->header.op_code = 1;
            wr->header.cmd_type = 5;
            wr->header.data_type = 1;
            wr->header.addr_type = 1;
            wr->random_wr_payload[0].reg_addr = 0x01;
            wr->random_wr_payload[0].reg_data = 0x00;
            auto* pkt = (struct cam_packet_k*)pkt_p;
            pkt->header.op_code = 2; // NON_REALTIME_SET_OPS
            pkt->header.request_id = 2;
            pkt->num_cmd_buf = 1;
            auto* descs = (struct cam_cmd_buf_desc_k*)((uint8_t*)&pkt->payload);
            descs[0] = { (int32_t)wr_m.buf_handle, 0, 4096, (uint32_t)(sizeof(struct i2c_rdwr_header_k) + sizeof(struct i2c_random_wr_payload_k)), 0x7, 0 };
            pkt->header.size = sizeof(*pkt) + sizeof(struct cam_cmd_buf_desc_k);
            struct cam_config_dev_cmd_k cfg = { s_session_hdl, s_dev_hdl, 0, pkt_m.buf_handle };
            struct cam_control_k ctrl = { 0x105, sizeof(cfg), 1, 0, (uint64_t)(uintptr_t)&cfg };
            ioctl(s_fl_fd, VIDIOC_CAM_CONTROL, &ctrl);
        }
        free_cam_buf(s_crm_fd, wr_m, wr_p);
        free_cam_buf(s_crm_fd, pkt_m, pkt_p);
        release_handles();
        return true;
    }

    if (s_crm_fd >= 0 && s_fl_fd >= 0) {
        release_handles();
    }

    std::string crm_dev, flash_dev;
    if (!ensure_cam_flash_ready(crm_dev, flash_dev))
        return false;

    s_crm_fd = open(crm_dev.c_str(), O_RDWR | O_CLOEXEC);
    s_fl_fd = open(flash_dev.c_str(), O_RDWR | O_CLOEXEC);
    if (s_crm_fd < 0 || s_fl_fd < 0) {
        release_handles();
        return false;
    }

    struct cam_req_mgr_session_info_k ses = {};
    struct cam_control_k ctrl = { 0x109 + 2, sizeof(ses), 1, 0, (uint64_t)(uintptr_t)&ses };
    if (ioctl(s_crm_fd, VIDIOC_CAM_CONTROL, &ctrl) < 0) {
        release_handles();
        return false;
    }
    s_session_hdl = ses.session_hdl;

    struct cam_sensor_acquire_dev_k acq = {};
    acq.session_handle = (uint32_t)s_session_hdl;
    acq.handle_type = 1;
    ctrl = { 0x102, sizeof(acq), 1, 0, (uint64_t)(uintptr_t)&acq };
    if (ioctl(s_fl_fd, VIDIOC_CAM_CONTROL, &ctrl) < 0) {
        release_handles();
        return false;
    }
    s_dev_hdl = (int32_t)acq.device_handle;

    struct cam_mem_alloc_out_params_k m[6];
    void* p[6] = {};
    for (int i = 0; i < 6; ++i) {
        m[i] = {};
        m[i].fd = -1;
        if (!alloc_cam_buf(s_crm_fd, m[i], p[i])) {
            for (int j = 0; j <= i; ++j) free_cam_buf(s_crm_fd, m[j], p[j]);
            release_handles();
            return false;
        }
    }

    auto* finit = (struct cam_flash_init_k*)p[2];
    finit->flash_type = 1;
    finit->cmd_type = 10;

    auto* i2c = (struct cam_cmd_i2c_info_k*)p[3];
    i2c->slave_addr = 0xc8;
    i2c->i2c_freq_mode = 1;
    i2c->cmd_type = 4;

    auto* pup = (struct cam_cmd_power_k*)p[4];
    pup->count = 1;
    pup->cmd_type = 2;
    pup->power_settings[0].power_seq_type = 3; // SENSOR_VIO
    pup->power_settings[0].config_val_low = 1800000;
    pup->power_settings[0].config_val_high = 1800000;

    auto* wr = (struct cam_cmd_i2c_random_wr_k*)p[5];
    wr->header.count = 2;
    wr->header.op_code = 1;
    wr->header.cmd_type = 5;
    wr->header.data_type = 1;
    wr->header.addr_type = 1;
    wr->random_wr_payload[0] = { 0x04, 0x2f };
    wr->random_wr_payload[1] = { 0x01, 0x02 };

    auto* pkt = (struct cam_packet_k*)p[0];
    pkt->header.op_code = 0; // CAM_FLASH_PACKET_OPCODE_INIT
    pkt->header.request_id = 1;
    pkt->num_cmd_buf = 5;
    auto* descs = (struct cam_cmd_buf_desc_k*)((uint8_t*)&pkt->payload);
    descs[0] = { (int32_t)m[1].buf_handle, 0, 4096, 0, 0x9, 0 };
    descs[1] = { (int32_t)m[2].buf_handle, 0, 4096, sizeof(*finit), 0x9, 0 };
    descs[2] = { (int32_t)m[3].buf_handle, 0, 4096, sizeof(*i2c), 0x9, 0 };
    descs[3] = { (int32_t)m[4].buf_handle, 0, 4096, sizeof(*pup), 0x9, 0 };
    descs[4] = { (int32_t)m[5].buf_handle, 0, 4096, sizeof(*wr), 0x7, 0 };
    pkt->header.size = sizeof(*pkt) + 5 * sizeof(struct cam_cmd_buf_desc_k);

    struct cam_config_dev_cmd_k cfg = { s_session_hdl, s_dev_hdl, 0, m[0].buf_handle };
    ctrl = { 0x105, sizeof(cfg), 1, 0, (uint64_t)(uintptr_t)&cfg };
    bool ok = (ioctl(s_fl_fd, VIDIOC_CAM_CONTROL, &ctrl) == 0);

    for (int i = 0; i < 6; ++i)
        free_cam_buf(s_crm_fd, m[i], p[i]);

    if (!ok) {
        release_handles();
        return false;
    }
    return true;
}
} // namespace

int GUIAction::flashlightImpl(std::string arg __unused)
{""",
        "action.cpp add KTD2691 torch helpers",
    )

    replace_once(
        rec_dir / "gui" / "action.cpp",
        """\t\t\t} else {
\t\t\t\tgui_print_color("warning", "Flashlight file not found!\\n");
\t\t\t\treturn 0;
\t\t\t}""",
        """\t\t\t} else {
\t\t\t\tbool want_on = (fl_used != "1");
\t\t\t\tbool ok = ktd2691_set_torch(want_on);
\t\t\t\tif (!ok && want_on) {
\t\t\t\t\tusleep(300000);
\t\t\t\t\tok = ktd2691_set_torch(true);
\t\t\t\t}
\t\t\t\tif (ok) {
\t\t\t\t\tDataManager::SetValue("of_flash_on", want_on ? "1" : "0");
\t\t\t\t\treturn 0;
\t\t\t\t}
\t\t\t\tgui_print_color("warning", "Flashlight file not found!\\n");
\t\t\t\treturn 0;
\t\t\t}""",
        "action.cpp fallback to KTD2691 when sysfs brightness missing",
    )

    # 9. ARM64 NEON fast paths in minuitwrp/graphics.{h,cpp} and truetype.cpp to bypass slow scalar CodeFlinger JIT
    replace_once(
        rec_dir / "minuitwrp" / "graphics.h",
        """minui_backend* open_overlay();

#endif""",
        """minui_backend* open_overlay();
bool gr_fast_blit_a8(int dx, int dy, int w, int h, int src_stride, const unsigned char* src);

#endif""",
        "graphics.h declare gr_fast_blit_a8",
    )

    replace_once(
        rec_dir / "minuitwrp" / "graphics.cpp",
        '#include <algorithm>\n#include "minuitwrp/truetype.hpp"',
        '#include <algorithm>\n#if defined(__aarch64__)\n#include <arm_neon.h>\n#endif\n#include "minuitwrp/truetype.hpp"',
        "graphics.cpp include arm_neon.h",
    )

    replace_once(
        rec_dir / "minuitwrp" / "graphics.cpp",
        """static unsigned char gr_current_r = 255;
static unsigned char gr_current_g = 255;
static unsigned char gr_current_b = 255;

GRSurface* gr_draw = NULL;

static GGLContext *gr_context = 0;
GGLSurface gr_mem_surface;
static int gr_is_curr_clr_opaque = 0;

unsigned int gr_rotation = 0;""",
        """static unsigned char gr_current_r = 255;
static unsigned char gr_current_g = 255;
static unsigned char gr_current_b = 255;
static unsigned char gr_current_a = 255;

GRSurface* gr_draw = NULL;

static GGLContext *gr_context = 0;
GGLSurface gr_mem_surface;
static int gr_is_curr_clr_opaque = 0;
static bool gr_clip_enabled = false;
static int gr_clip_x0 = 0;
static int gr_clip_y0 = 0;
static int gr_clip_x1 = 0;
static int gr_clip_y1 = 0;

unsigned int gr_rotation = 0;

static inline bool gr_can_fast_rgba32() {
    return gr_rotation == 0 && overscan_offset_x == 0 && overscan_offset_y == 0 &&
           gr_draw && gr_draw->data && gr_draw->pixel_bytes == 4 &&
           (gr_draw->format == GGL_PIXEL_FORMAT_RGBA_8888 ||
            gr_draw->format == GGL_PIXEL_FORMAT_RGBX_8888);
}

static inline void gr_clip_rect(int& x0, int& y0, int& x1, int& y1) {
    int cx0 = 0, cy0 = 0;
    int cx1 = (int)gr_draw->width, cy1 = (int)gr_draw->height;
    if (gr_clip_enabled) {
        if (gr_clip_x0 > cx0) cx0 = gr_clip_x0;
        if (gr_clip_y0 > cy0) cy0 = gr_clip_y0;
        if (gr_clip_x1 < cx1) cx1 = gr_clip_x1;
        if (gr_clip_y1 < cy1) cy1 = gr_clip_y1;
    }
    if (x0 < cx0) x0 = cx0;
    if (y0 < cy0) y0 = cy0;
    if (x1 > cx1) x1 = cx1;
    if (y1 > cy1) y1 = cy1;
}

static inline uint32_t gr_pack_current_rgba(unsigned char a) {
#if defined(RECOVERY_ARGB) || defined(RECOVERY_BGRA) || defined(RECOVERY_ABGR)
    return ((uint32_t)a << 24) | ((uint32_t)gr_current_r << 16) |
           ((uint32_t)gr_current_g << 8) | (uint32_t)gr_current_b;
#else
    return ((uint32_t)a << 24) | ((uint32_t)gr_current_b << 16) |
           ((uint32_t)gr_current_g << 8) | (uint32_t)gr_current_r;
#endif
}

static inline void blend_rgba8888_row(uint8_t* __restrict dst, const uint8_t* __restrict src, int w) {
    int x = 0;
#if defined(__aarch64__)
    const uint8x8_t v255 = vdup_n_u8(255);
    const uint16x8_t v128 = vdupq_n_u16(128);
    for (; x + 8 <= w; x += 8) {
        uint8x8x4_t s = vld4_u8(src + x * 4);
        if (vmaxv_u8(s.val[3]) == 0)
            continue;
        if (vminv_u8(s.val[3]) == 255) {
            vst1q_u8(dst + x * 4, vld1q_u8(src + x * 4));
            vst1q_u8(dst + x * 4 + 16, vld1q_u8(src + x * 4 + 16));
            continue;
        }
        uint8x8x4_t d = vld4_u8(dst + x * 4);
        uint8x8_t a = s.val[3];
        uint8x8_t ia = vsub_u8(v255, a);
        uint16x8_t r = vaddq_u16(vmlal_u8(vmull_u8(d.val[0], ia), s.val[0], a), v128);
        uint16x8_t g = vaddq_u16(vmlal_u8(vmull_u8(d.val[1], ia), s.val[1], a), v128);
        uint16x8_t b = vaddq_u16(vmlal_u8(vmull_u8(d.val[2], ia), s.val[2], a), v128);
        d.val[0] = vshrn_n_u16(vaddq_u16(r, vshrq_n_u16(r, 8)), 8);
        d.val[1] = vshrn_n_u16(vaddq_u16(g, vshrq_n_u16(g, 8)), 8);
        d.val[2] = vshrn_n_u16(vaddq_u16(b, vshrq_n_u16(b, 8)), 8);
        d.val[3] = v255;
        vst4_u8(dst + x * 4, d);
    }
#endif
    for (; x < w; x++) {
        uint8_t a = src[x * 4 + 3];
        if (a == 0) continue;
        if (a == 255) {
            memcpy(dst + x * 4, src + x * 4, 4);
            continue;
        }
        uint32_t ia = 255 - a;
        dst[x * 4 + 0] = (uint8_t)((dst[x * 4 + 0] * ia + src[x * 4 + 0] * a + 127) / 255);
        dst[x * 4 + 1] = (uint8_t)((dst[x * 4 + 1] * ia + src[x * 4 + 1] * a + 127) / 255);
        dst[x * 4 + 2] = (uint8_t)((dst[x * 4 + 2] * ia + src[x * 4 + 2] * a + 127) / 255);
        dst[x * 4 + 3] = 255;
    }
}""",
        "graphics.cpp NEON helpers and state",
    )

    replace_once(
        rec_dir / "minuitwrp" / "graphics.cpp",
        """void gr_clip(int x, int y, int w, int h)
{
    GGLContext *gl = gr_context;

    switch (gr_rotation) {
        case 90:
            gl->scissor(gl, gr_draw->width - y - h, x, h, w);
            break;
        case 180:
            gl->scissor(gl, gr_draw->width - x - w, gr_draw->height - y - h, w, h);
            break;
        case 270:
            gl->scissor(gl, y, gr_draw->height - x - w, h, w);
            break;
        default:
            gl->scissor(gl, x, y, w, h);
            break;
    }
    gl->enable(gl, GGL_SCISSOR_TEST);
}

void gr_noclip()
{
    GGLContext *gl = gr_context;
    gl->scissor(gl, 0, 0,
                gr_draw->width - 2 * overscan_offset_x,
                gr_draw->height - 2 * overscan_offset_y);
    gl->disable(gl, GGL_SCISSOR_TEST);
}""",
        """void gr_clip(int x, int y, int w, int h)
{
    GGLContext *gl = gr_context;

    gr_clip_enabled = true;
    gr_clip_x0 = x;
    gr_clip_y0 = y;
    gr_clip_x1 = x + w;
    gr_clip_y1 = y + h;

    switch (gr_rotation) {
        case 90:
            gl->scissor(gl, gr_draw->width - y - h, x, h, w);
            break;
        case 180:
            gl->scissor(gl, gr_draw->width - x - w, gr_draw->height - y - h, w, h);
            break;
        case 270:
            gl->scissor(gl, y, gr_draw->height - x - w, h, w);
            break;
        default:
            gl->scissor(gl, x, y, w, h);
            break;
    }
    gl->enable(gl, GGL_SCISSOR_TEST);
}

void gr_noclip()
{
    GGLContext *gl = gr_context;
    gr_clip_enabled = false;
    gl->scissor(gl, 0, 0,
                gr_draw->width - 2 * overscan_offset_x,
                gr_draw->height - 2 * overscan_offset_y);
    gl->disable(gl, GGL_SCISSOR_TEST);
}""",
        "graphics.cpp track gr_clip bounds",
    )

    replace_once(
        rec_dir / "minuitwrp" / "graphics.cpp",
        """    gl->color4xv(gl, color);

    gr_is_curr_clr_opaque = (a == 255);
}""",
        """    gl->color4xv(gl, color);

    gr_current_r = r;
    gr_current_g = g;
    gr_current_b = b;
    gr_current_a = a;
    gr_is_curr_clr_opaque = (a == 255);
}""",
        "graphics.cpp save current RGBA in gr_color",
    )

    replace_once(
        rec_dir / "minuitwrp" / "graphics.cpp",
        """void gr_fill(int x, int y, int w, int h)
{
    GGLContext *gl = gr_context;""",
        """void gr_fill(int x, int y, int w, int h)
{
    if (gr_can_fast_rgba32()) {
        int x0 = x, y0 = y, x1 = x + w, y1 = y + h;
        gr_clip_rect(x0, y0, x1, y1);
        int cw = x1 - x0;
        if (cw <= 0 || y0 >= y1 || gr_current_a == 0)
            return;
        if (gr_current_a == 255) {
            uint32_t px = gr_pack_current_rgba(255);
            for (int yy = y0; yy < y1; ++yy) {
                uint32_t* row = (uint32_t*)(gr_draw->data + yy * gr_draw->row_bytes) + x0;
                std::fill_n(row, cw, px);
            }
            return;
        }
#if defined(RECOVERY_ARGB) || defined(RECOVERY_BGRA) || defined(RECOVERY_ABGR)
        const uint8_t c0 = gr_current_b, c1 = gr_current_g, c2 = gr_current_r;
#else
        const uint8_t c0 = gr_current_r, c1 = gr_current_g, c2 = gr_current_b;
#endif
        const uint8_t a = gr_current_a;
        const uint8_t ia = 255 - a;
        const uint16_t s0 = (uint16_t)c0 * a + 128;
        const uint16_t s1 = (uint16_t)c1 * a + 128;
        const uint16_t s2 = (uint16_t)c2 * a + 128;
        for (int yy = y0; yy < y1; ++yy) {
            uint8_t* row = gr_draw->data + yy * gr_draw->row_bytes + x0 * 4;
            int xx = 0;
#if defined(__aarch64__)
            const uint8x8_t via = vdup_n_u8(ia);
            const uint8x8_t v255 = vdup_n_u8(255);
            const uint16x8_t vs0 = vdupq_n_u16(s0);
            const uint16x8_t vs1 = vdupq_n_u16(s1);
            const uint16x8_t vs2 = vdupq_n_u16(s2);
            for (; xx + 8 <= cw; xx += 8) {
                uint8x8x4_t d = vld4_u8(row + xx * 4);
                uint16x8_t r0 = vmlal_u8(vs0, d.val[0], via);
                uint16x8_t r1 = vmlal_u8(vs1, d.val[1], via);
                uint16x8_t r2 = vmlal_u8(vs2, d.val[2], via);
                d.val[0] = vshrn_n_u16(vaddq_u16(r0, vshrq_n_u16(r0, 8)), 8);
                d.val[1] = vshrn_n_u16(vaddq_u16(r1, vshrq_n_u16(r1, 8)), 8);
                d.val[2] = vshrn_n_u16(vaddq_u16(r2, vshrq_n_u16(r2, 8)), 8);
                d.val[3] = v255;
                vst4_u8(row + xx * 4, d);
            }
#endif
            for (; xx < cw; ++xx) {
                uint8_t* p = row + xx * 4;
                p[0] = (uint8_t)((p[0] * ia + c0 * a + 127) / 255);
                p[1] = (uint8_t)((p[1] * ia + c1 * a + 127) / 255);
                p[2] = (uint8_t)((p[2] * ia + c2 * a + 127) / 255);
                p[3] = 255;
            }
        }
        return;
    }

    GGLContext *gl = gr_context;""",
        "graphics.cpp fast NEON gr_fill",
    )

    replace_once(
        rec_dir / "minuitwrp" / "graphics.cpp",
        """void gr_blit(gr_surface source, int sx, int sy, int w, int h, int dx, int dy)
{
    if (gr_context == NULL) {
        return;
    }

    GGLContext *gl = gr_context;
    GGLSurface *surface = (GGLSurface*)source;""",
        """bool gr_fast_blit_a8(int dx, int dy, int w, int h, int src_stride, const unsigned char* src)
{
    if (!gr_can_fast_rgba32() || !src || gr_current_a != 255)
        return false;
    int x0 = dx, y0 = dy, x1 = dx + w, y1 = dy + h;
    int sx = 0, sy = 0;
    int cx0 = 0, cy0 = 0, cx1 = (int)gr_draw->width, cy1 = (int)gr_draw->height;
    if (gr_clip_enabled) {
        if (gr_clip_x0 > cx0) cx0 = gr_clip_x0;
        if (gr_clip_y0 > cy0) cy0 = gr_clip_y0;
        if (gr_clip_x1 < cx1) cx1 = gr_clip_x1;
        if (gr_clip_y1 < cy1) cy1 = gr_clip_y1;
    }
    if (x0 < cx0) { sx += (cx0 - x0); x0 = cx0; }
    if (y0 < cy0) { sy += (cy0 - y0); y0 = cy0; }
    if (x1 > cx1) x1 = cx1;
    if (y1 > cy1) y1 = cy1;
    int cw = x1 - x0;
    int ch = y1 - y0;
    if (cw <= 0 || ch <= 0)
        return true;

#if defined(RECOVERY_ARGB) || defined(RECOVERY_BGRA) || defined(RECOVERY_ABGR)
    const uint8_t c0 = gr_current_b, c1 = gr_current_g, c2 = gr_current_r;
#else
    const uint8_t c0 = gr_current_r, c1 = gr_current_g, c2 = gr_current_b;
#endif
    const uint32_t fg_px = gr_pack_current_rgba(255);

    for (int r = 0; r < ch; ++r) {
        const uint8_t* srow = src + (sy + r) * src_stride + sx;
        uint8_t* drow = gr_draw->data + (y0 + r) * gr_draw->row_bytes + x0 * 4;
        int xx = 0;
#if defined(__aarch64__)
        const uint8x8_t v255 = vdup_n_u8(255);
        const uint8x8_t vc0 = vdup_n_u8(c0);
        const uint8x8_t vc1 = vdup_n_u8(c1);
        const uint8x8_t vc2 = vdup_n_u8(c2);
        const uint16x8_t v128 = vdupq_n_u16(128);
        for (; xx + 8 <= cw; xx += 8) {
            uint8x8_t a = vld1_u8(srow + xx);
            if (vmaxv_u8(a) == 0)
                continue;
            if (vminv_u8(a) == 255) {
                uint32x4_t vf = vdupq_n_u32(fg_px);
                vst1q_u32((uint32_t*)(drow + xx * 4), vf);
                vst1q_u32((uint32_t*)(drow + xx * 4 + 16), vf);
                continue;
            }
            uint8x8x4_t d = vld4_u8(drow + xx * 4);
            uint8x8_t ia = vsub_u8(v255, a);
            uint16x8_t r0 = vaddq_u16(vmlal_u8(vmull_u8(d.val[0], ia), vc0, a), v128);
            uint16x8_t r1 = vaddq_u16(vmlal_u8(vmull_u8(d.val[1], ia), vc1, a), v128);
            uint16x8_t r2 = vaddq_u16(vmlal_u8(vmull_u8(d.val[2], ia), vc2, a), v128);
            d.val[0] = vshrn_n_u16(vaddq_u16(r0, vshrq_n_u16(r0, 8)), 8);
            d.val[1] = vshrn_n_u16(vaddq_u16(r1, vshrq_n_u16(r1, 8)), 8);
            d.val[2] = vshrn_n_u16(vaddq_u16(r2, vshrq_n_u16(r2, 8)), 8);
            d.val[3] = v255;
            vst4_u8(drow + xx * 4, d);
        }
#endif
        for (; xx < cw; ++xx) {
            uint8_t a = srow[xx];
            if (a == 0) continue;
            uint8_t* p = drow + xx * 4;
            if (a == 255) {
                *(uint32_t*)p = fg_px;
                continue;
            }
            uint32_t ia = 255 - a;
            p[0] = (uint8_t)((p[0] * ia + c0 * a + 127) / 255);
            p[1] = (uint8_t)((p[1] * ia + c1 * a + 127) / 255);
            p[2] = (uint8_t)((p[2] * ia + c2 * a + 127) / 255);
            p[3] = 255;
        }
    }
    return true;
}

void gr_blit(gr_surface source, int sx, int sy, int w, int h, int dx, int dy)
{
    if (gr_context == NULL || source == NULL) {
        return;
    }

    GGLSurface *surface = (GGLSurface*)source;
    if (gr_can_fast_rgba32() &&
        (surface->format == GGL_PIXEL_FORMAT_RGBA_8888 ||
         surface->format == GGL_PIXEL_FORMAT_RGBX_8888)) {
        int x0 = dx, y0 = dy, x1 = dx + w, y1 = dy + h;
        int cx0 = 0, cy0 = 0, cx1 = (int)gr_draw->width, cy1 = (int)gr_draw->height;
        if (gr_clip_enabled) {
            if (gr_clip_x0 > cx0) cx0 = gr_clip_x0;
            if (gr_clip_y0 > cy0) cy0 = gr_clip_y0;
            if (gr_clip_x1 < cx1) cx1 = gr_clip_x1;
            if (gr_clip_y1 < cy1) cy1 = gr_clip_y1;
        }
        if (x0 < cx0) { sx += (cx0 - x0); x0 = cx0; }
        if (y0 < cy0) { sy += (cy0 - y0); y0 = cy0; }
        if (x1 > cx1) x1 = cx1;
        if (y1 > cy1) y1 = cy1;
        if (sx < 0) { x0 -= sx; sx = 0; }
        if (sy < 0) { y0 -= sy; sy = 0; }
        int cw = std::min(x1 - x0, (int)surface->width - sx);
        int ch = std::min(y1 - y0, (int)surface->height - sy);
        if (cw <= 0 || ch <= 0)
            return;
        const int src_stride_bytes = surface->stride * 4;
        if (surface->format == GGL_PIXEL_FORMAT_RGBX_8888) {
            for (int r = 0; r < ch; ++r) {
                memcpy(gr_draw->data + (y0 + r) * gr_draw->row_bytes + x0 * 4,
                       surface->data + (sy + r) * src_stride_bytes + sx * 4,
                       (size_t)cw * 4);
            }
        } else {
            for (int r = 0; r < ch; ++r) {
                blend_rgba8888_row(gr_draw->data + (y0 + r) * gr_draw->row_bytes + x0 * 4,
                                   surface->data + (sy + r) * src_stride_bytes + sx * 4,
                                   cw);
            }
        }
        return;
    }

    GGLContext *gl = gr_context;""",
        "graphics.cpp fast NEON gr_blit and gr_fast_blit_a8",
    )

    replace_once(
        rec_dir / "minuitwrp" / "truetype.cpp",
        '#include "minuitwrp/truetype.hpp"',
        '#include "minuitwrp/truetype.hpp"\n#include "graphics.h"',
        "truetype.cpp include graphics.h",
    )

    replace_once(
        rec_dir / "minuitwrp" / "truetype.cpp",
        """\tif (gr_rotation != 0) {
\t\tgl->bindTexture(gl, &string_surface_rotated);
\t} else {
\t\tgl->bindTexture(gl, &e->surface);
\t}
\tgl->texEnvi(gl, GGL_TEXTURE_ENV, GGL_TEXTURE_ENV_MODE, GGL_REPLACE);""",
        """\tif (gr_rotation == 0 &&
\t    gr_fast_blit_a8(x, y, e->surface.width, y_bottom - y,
\t                    e->surface.stride, e->surface.data)) {
\t\tpthread_mutex_unlock(&font->mutex);
\t\treturn res;
\t}

\tif (gr_rotation != 0) {
\t\tgl->bindTexture(gl, &string_surface_rotated);
\t} else {
\t\tgl->bindTexture(gl, &e->surface);
\t}
\tgl->texEnvi(gl, GGL_TEXTURE_ENV, GGL_TEXTURE_ENV_MODE, GGL_REPLACE);""",
        "truetype.cpp use fast NEON A8 text blitter",
    )

    # 10. Force-unmount /data submounts + tear down dm-default-key /dev/block/mapper/userdata
    #     before Format Data (Wipe_Encryption / Wipe_F2FS) so wrappedkey userdata (sda19) is never busy,
    #     and guard Unmap_Super_Devices against already-unmapped dynamic partitions after super.img flash.
    replace_once(
        rec_dir / "partition.cpp",
        """#include <zlib.h>
#include <sstream>""",
        """#include <zlib.h>
#include <sstream>
#include <sys/ioctl.h>
#include <linux/dm-ioctl.h>

static void ofox_remove_dm_device(const char* name) {
\tint fd = open("/dev/device-mapper", O_RDWR | O_CLOEXEC);
\tif (fd < 0) fd = open("/dev/mapper/control", O_RDWR | O_CLOEXEC);
\tif (fd < 0) return;
\tstruct dm_ioctl dm = {};
\tdm.version[0] = DM_VERSION_MAJOR;
\tdm.version[1] = DM_VERSION_MINOR;
\tdm.version[2] = DM_VERSION_PATCHLEVEL;
\tdm.data_size = sizeof(dm);
\tsnprintf(dm.name, sizeof(dm.name), "%s", name);
\tioctl(fd, DM_DEV_REMOVE, &dm);
\tclose(fd);
}""",
        "partition.cpp add DM_DEV_REMOVE ioctl helper",
    )

    replace_once(
        rec_dir / "partition.cpp",
        """#ifdef TW_INCLUDE_CRYPTO
\tif (!UnMount(true))
\t\treturn false;
\tif (Is_Decrypted && !Decrypted_Block_Device.empty()) {
//\t\tif (delete_crypto_blk_dev((char*)("userdata")) != 0) {
//\t\t\tLOGERR("Error deleting crypto block device, continuing anyway.\\n");
//\t\t}
\t}
#endif""",
        """#ifdef TW_INCLUDE_CRYPTO
\tif (Mount_Point == "/data") {
\t\tTWFunc::Exec_Cmd("umount -f /sdcard /storage /data/user/0 /data/user_de/0 /data/media/0 /data/media >/dev/null 2>&1", false);
\t}
\tif (!UnMount(true))
\t\treturn false;
\tif (Mount_Point == "/data" && TWFunc::Path_Exists("/dev/block/mapper/userdata")) {
\t\tTWFunc::Exec_Cmd("umount -l /sdcard /storage /data/user/0 /data/user_de/0 /data/media/0 /data/media /data >/dev/null 2>&1", false);
\t\tofox_remove_dm_device("userdata");
\t\tusleep(32768);
\t}
#endif""",
        "partition.cpp teardown dm-userdata in Wipe_Encryption",
    )

    replace_once(
        rec_dir / "partition.cpp",
        """\t// try to unbind /sdcard if it is still bind-mounted
\t#ifdef OF_UNBIND_SDCARD_F2FS
\t\tif (Mount_Point == "/data") {
\t\t\tLOGINFO("OrangeFox: bind-unmounting /sdcard before f2fs data format...\\n");
\t\t\tusleep(32768);
\t\t\tstring nul;
\t\t\tTWFunc::Exec_Cmd("umount -f /sdcard /data", nul);
\t\t\tusleep(32768);
\t\t}
\t#endif""",
        """\t// Always unbind /sdcard, /data/user/0, /data/media and tear down dm-userdata before make_f2fs
\tif (Mount_Point == "/data") {
\t\tLOGINFO("OrangeFox: unbinding /data submounts and dm-userdata before f2fs format...\\n");
\t\tstring nul;
\t\tTWFunc::Exec_Cmd("umount -f /sdcard /storage /data/user/0 /data/user_de/0 /data/media/0 /data/media /data >/dev/null 2>&1", nul);
\t\tusleep(32768);
\t\tif (TWFunc::Path_Exists("/dev/block/mapper/userdata")) {
\t\t\tTWFunc::Exec_Cmd("umount -l /sdcard /storage /data/user/0 /data/media/0 /data /dev/block/mapper/userdata >/dev/null 2>&1", nul);
\t\t\tofox_remove_dm_device("userdata");
\t\t\tusleep(32768);
\t\t}
\t}""",
        "partition.cpp force teardown dm-userdata before make_f2fs",
    )

    replace_once(
        rec_dir / "partitionmanager.cpp",
        """\t\t\t(*iter)->UnMount(false);
\t\t\tLOGINFO("removing dynamic partition: %s\\n", blk_device_partition.c_str());
\t\t\tdestroyed = DestroyLogicalPartition(blk_device_partition);""",
        """\t\t\t(*iter)->UnMount(false);
\t\t\tstruct stat part_st;
\t\t\tstd::string part_mapper_path = "/dev/block/mapper/" + blk_device_partition;
\t\t\tif (lstat(part_mapper_path.c_str(), &part_st) == 0) {
\t\t\t\tLOGINFO("removing dynamic partition: %s\\n", blk_device_partition.c_str());
\t\t\t\tdestroyed = DestroyLogicalPartition(blk_device_partition);
\t\t\t} else {
\t\t\t\tdestroyed = true;
\t\t\t}""",
        "partitionmanager.cpp skip already-unmapped dynamic partitions in Unmap_Super_Devices",
    )

    print("All OrangeFox source patches applied cleanly.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
