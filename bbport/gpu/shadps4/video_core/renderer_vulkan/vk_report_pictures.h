// SPDX-License-Identifier: GPL-2.0-or-later
// bbport: the bug report's small pictures of the game (shim/bbport_glitch_report.h): two a second
// for the last half minute, kept as pixels in memory, and every frame for a moment once a report
// starts: a picture that flickers looks fine in a single one. The game without the overlay.
#pragma once

#include <cstdint>
#include <string>

#include "common/types.h"
#include "video_core/renderer_vulkan/vk_common.h"

namespace Vulkan {

class Instance;
class Scheduler;

class ReportPictures {
public:
    static constexpr int HistoryWidth = 480, HistoryHeight = 270, HistoryCount = 60, HistoryEveryMs = 500;
    static constexpr int BurstWidth = 960, BurstHeight = 540, BurstCount = 16;

    /// Present thread, each frame: `image` is in TransferSrcOptimal. Copies it when one is due.
    static void Record(const Instance& instance, Scheduler& scheduler, vk::CommandBuffer cmdbuf, vk::Image image,
                       u32 width, u32 height, vk::Format format);
    /// Any thread, as a report starts: the history stands still and the next frames are all kept.
    static void Start();
    /// The report's thread, once the frames after Start() are there or `wait_ms` is over: writes them as
    /// <folder>before/ and <folder>after/ JPEGs named by the seconds from `pressed_ms` (steady clock);
    /// the history goes on. The number written.
    static int Save(const std::string& folder, std::int64_t pressed_ms, int wait_ms);
};

} // namespace Vulkan
