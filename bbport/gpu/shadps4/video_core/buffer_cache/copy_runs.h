// SPDX-License-Identifier: GPL-2.0-or-later
// bbport: the destinations of the game's copy shader (vk_shader_hle.cpp) in runs. No game, Vulkan or
// port headers: bbport/tests/test_copy_runs.cpp checks it alone.
#pragma once

#include <cstddef>
#include <cstdint>

namespace VideoCore {

/// Calls func(first, size) for the runs of `count` pieces, in their order: pieces that follow each
/// other without a gap are one run (the game copies a model's vertices in pieces of 256 bytes).
/// `start(i)` and `size(i)`: where piece i goes and how long it is.
template <typename Start, typename Size, typename Func>
void ForEachCopyRun(std::size_t count, Start&& start, Size&& size, Func&& func) {
    for (std::size_t i = 0; i < count;) {
        const std::uint64_t first = start(i);
        std::uint64_t end = first + size(i);
        for (++i; i < count && start(i) == end; ++i) {
            end += size(i);
        }
        if (end != first) {
            func(first, end - first);
        }
    }
}

} // namespace VideoCore
