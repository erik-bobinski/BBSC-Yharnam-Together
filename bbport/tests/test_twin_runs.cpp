// SPDX-License-Identifier: GPL-2.0-or-later
// The guest's writes next to the GPU's (BB_GPU_WRITE_TWINS, buffer_cache/twin_runs.h):
//   ninja -C out/gpu twin-runs-test && out/gpu/twin-runs-test.exe
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <vector>
#include "video_core/buffer_cache/twin_runs.h"

namespace {

using Bytes = std::vector<std::uint8_t>;

struct Run {
    std::uint64_t first, last;
    bool changed;
    bool operator==(const Run&) const = default;
};

std::vector<Run> Runs(std::uint64_t address, const Bytes& guest, const Bytes& twin) {
    std::vector<Run> runs;
    VideoCore::ForEachTwinDifference(address, guest.data(), twin.data(), guest.size(),
                                     [&](std::uint64_t first, std::uint64_t last, bool changed) {
                                         runs.push_back({first, last, changed});
                                     });
    return runs;
}

/// The GPU's copy after an upload: the guest's bytes where it wrote, else the GPU's own.
Bytes Upload(const Bytes& guest, const Bytes& twin, Bytes gpu) {
    for (const Run& run : Runs(0x1143947b00, guest, twin)) {
        for (auto at = run.first; run.changed && at < run.last; ++at) {
            gpu[at] = guest[at];
        }
    }
    return gpu;
}

// The game loads a model's indices over an old GPU output. The memory held zeros in places where
// the new indices have their zero high bytes, and the GPU's copy held something else there.
void NewModelOverAnOldGpuOutput() {
    const Bytes twin{0x10, 0x00, 0x3f, 0x41, 0x22, 0x18, 0x07, 0x00};
    const Bytes indices{0x07, 0x00, 0x0a, 0x00, 0x04, 0x00, 0x06, 0x00}; // 7 10 4 6
    const Bytes gpu{0x9a, 0x5b, 0x11, 0x3e, 0x71, 0x5d, 0x3d, 0x3c};
    assert(Upload(indices, twin, gpu) == indices);
}

// What twins are for: the game writes beside a counter the GPU is still writing.
void GpuCounterStays() {
    const Bytes twin{1, 0, 0, 0, 5, 0, 0, 0, 9, 0, 0, 0};
    const Bytes guest{2, 0, 0, 0, 5, 0, 0, 0, 8, 0, 0, 0};
    const Bytes gpu{1, 0, 0, 0, 77, 1, 0, 0, 9, 0, 0, 0};
    assert((Upload(guest, twin, gpu) == Bytes{2, 0, 0, 0, 77, 1, 0, 0, 8, 0, 0, 0}));
}

void RunsCoverEverythingOnce() {
    assert(Runs(0x1000, {}, {}).empty());
    const Bytes same(16, 3);
    assert((Runs(0x1000, same, same) == std::vector<Run>{{0, 16, false}}));
    Bytes written = same;
    written[5] = 4;
    assert((Runs(0x1000, written, same) ==
            std::vector<Run>{{0, 4, false}, {4, 8, true}, {8, 16, false}}));
    // Words count from the guest address, not from where the twin starts.
    assert((Runs(0x1002, written, same) ==
            std::vector<Run>{{0, 2, false}, {2, 6, true}, {6, 16, false}}));
    written[15] = 4;
    assert((Runs(0x1002, written, same) ==
            std::vector<Run>{{0, 2, false}, {2, 6, true}, {6, 14, false}, {14, 16, true}}));
}

} // namespace

int main() {
    NewModelOverAnOldGpuOutput();
    GpuCounterStays();
    RunsCoverEverythingOnce();
    std::puts("twin runs: ok");
}
