// SPDX-License-Identifier: GPL-2.0-or-later
// bbport (BB_GPU_WRITE_TWINS, buffer_cache.cpp): which bytes the guest wrote since their twin was
// made. No game, Vulkan or port headers: bbport/tests/test_twin_runs.cpp checks it alone.
#pragma once

#include <algorithm>
#include <cstdint>
#include <cstring>
#include <vector>

namespace VideoCore {

/// Calls func(first, last, changed) over the offsets [0, size) in order, in runs as long as
/// possible. `guest` and `twin` are the bytes at guest address `address`, now and when the twin was
/// made. A word (4 bytes, the least a shader writes) with one changed byte is changed as a whole.
/// Byte by byte, a new byte that happened to equal the old one counted as "the guest did not write
/// it" and kept what the GPU had there before the game reused the memory: a 0 in an index's high
/// byte became 0x5b, and a corner of the model flew away (2026-12-26, streaks and a long line).
template <typename Func>
void ForEachWordDifference(std::uint64_t address, const std::uint8_t* guest,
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

/// As ForEachWordDifference, but a short piece that looks unchanged in the middle of densely
/// written memory is changed too. The game loads a model or a texture into memory it reuses, and a
/// new word happens to equal the old one: it kept what the GPU had there before (2026-12-28: 744
/// words in a minute of travelling, nearly all single ones). A counter of the GPU's with a few
/// bytes the game writes around it stays the GPU's.
/// `before` and `after`: how many bytes right before and after the twin the guest is known to have
/// written (0: none, or unknown).
template <typename Func>
void ForEachTwinDifference(std::uint64_t address, const std::uint8_t* guest,
                           const std::uint8_t* twin, std::uint64_t size, std::uint64_t before,
                           std::uint64_t after, Func&& func) {
    constexpr std::uint64_t ShortPiece = 64, Dense = 128;
    struct Run {
        std::uint64_t first, last;
        bool changed;
    };
    thread_local std::vector<Run> runs;
    runs.clear();
    ForEachWordDifference(address, guest, twin, size,
                          [](std::uint64_t first, std::uint64_t last, bool changed) {
                              runs.push_back({first, last, changed});
                          });
    // A stretch: changed runs with only short pieces between them; what the guest wrote next to
    // the twin counts as a changed run at that end.
    std::size_t open = 0;             // the first run after the stretch's last changed one
    std::uint64_t written = before;   // changed bytes of the stretch
    std::uint64_t doubtful = 0;       // bytes of the short pieces in it
    std::size_t begin = 0;            // the stretch's first run
    bool in_stretch = before != 0;
    const auto close = [&](std::size_t end) {
        if (in_stretch && written >= Dense && written >= doubtful) {
            for (std::size_t i = begin; i < end; ++i) {
                runs[i].changed = true;
            }
        }
    };
    for (std::size_t i = 0; i < runs.size(); ++i) {
        const std::uint64_t length = runs[i].last - runs[i].first;
        if (!runs[i].changed) {
            if (length > ShortPiece) {
                close(open);
                in_stretch = false;
            }
            continue;
        }
        if (!in_stretch) {
            begin = i;
            written = doubtful = 0;
            in_stretch = true;
        } else if (i > open) {
            doubtful += runs[i - 1].last - runs[i - 1].first;
        }
        written += length;
        open = i + 1;
    }
    if (in_stretch && after != 0) {
        for (std::size_t i = open; i < runs.size(); ++i) {
            doubtful += runs[i].last - runs[i].first;
        }
        written += after;
        open = runs.size();
    }
    close(open);
    for (std::size_t i = 0; i < runs.size();) {
        const Run first = runs[i];
        std::uint64_t last = first.last;
        for (++i; i < runs.size() && runs[i].changed == first.changed; ++i) {
            last = runs[i].last;
        }
        func(first.first, last, first.changed);
    }
}

/// What the port puts into guest memory that only the GPU has written (the game's copy shader's
/// targets: what the guest has there is left over) before the guest may write there: a word that
/// still holds its mark was not written, whatever was there before. `address` of the word.
inline std::uint32_t TwinMark(std::uint64_t address) {
    std::uint64_t mixed = (address >> 2) * 0x9e3779b97f4a7c15ull;
    mixed ^= mixed >> 29;
    return static_cast<std::uint32_t>((mixed * 0xbf58476d1ce4e5b9ull) >> 32);
}

} // namespace VideoCore
