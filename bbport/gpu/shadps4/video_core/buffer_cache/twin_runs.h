// SPDX-License-Identifier: GPL-2.0-or-later
// bbport (BB_GPU_WRITE_TWINS, buffer_cache.cpp): which bytes the guest wrote since their twin was
// made. No game, Vulkan or port headers: bbport/tests/test_twin_runs.cpp checks it alone.
#pragma once

#include <algorithm>
#include <cstdint>
#include <cstring>

namespace VideoCore {

/// Calls func(first, last, changed) over the offsets [0, size) in order, in runs as long as
/// possible. `guest` and `twin` are the bytes at guest address `address`, now and when the twin was
/// made. A word (4 bytes, the least a shader writes) with one changed byte is changed as a whole.
/// Byte by byte, a new byte that happened to equal the old one counted as "the guest did not write
/// it" and kept what the GPU had there before the game reused the memory: a 0 in an index's high
/// byte became 0x5b, and a corner of the model flew away (2026-12-26, streaks and a long line).
template <typename Func>
void ForEachTwinDifference(std::uint64_t address, const std::uint8_t* guest,
                           const std::uint8_t* twin, std::uint64_t size, Func&& func) {
    constexpr std::uint64_t Word = 4;
    std::uint64_t run = 0;
    bool run_changed = false;
    for (std::uint64_t at = 0; at < size;) {
        const std::uint64_t next = std::min(size, at + Word - (address + at) % Word);
        const bool changed = std::memcmp(guest + at, twin + at, next - at) != 0;
        if (at != 0 && changed != run_changed) {
            func(run, at, run_changed);
            run = at;
        }
        run_changed = changed;
        at = next;
    }
    if (size != 0) {
        func(run, size, run_changed);
    }
}

} // namespace VideoCore
