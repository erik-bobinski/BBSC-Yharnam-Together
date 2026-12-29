// SPDX-License-Identifier: GPL-2.0-or-later
// The guest's writes next to the GPU's (BB_GPU_WRITE_TWINS, buffer_cache/twin_runs.h):
//   ninja -C out/gpu twin-runs-test && out/gpu/twin-runs-test.exe
#include <algorithm>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <initializer_list>
#include <vector>
#include "video_core/buffer_cache/twin_runs.h"

namespace {

using Bytes = std::vector<std::uint8_t>;

struct Run {
    std::uint64_t first, last;
    bool changed;
    bool operator==(const Run&) const = default;
};

std::vector<Run> Runs(std::uint64_t address, const Bytes& guest, const Bytes& twin,
                      std::uint64_t before = 0, std::uint64_t after = 0) {
    std::vector<Run> runs;
    VideoCore::ForEachTwinDifference(address, guest.data(), twin.data(), guest.size(), before, after,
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

/// `size` bytes over a twin of zeros, all written but the words at `kept`.
Bytes Written(std::size_t size, std::initializer_list<std::size_t> kept) {
    Bytes guest(size, 7);
    for (const std::size_t word : kept) {
        std::fill_n(guest.begin() + word, 4, std::uint8_t{0});
    }
    return guest;
}

// A texture loaded over an old GPU output, every other word as the memory had it.
void WordsInsideNewData() {
    const Bytes twin(256, 0);
    assert((Runs(0x1000, Written(256, {128, 136, 200}), twin) == std::vector<Run>{{0, 256, true}}));
    Bytes every_other(256, 7);
    for (std::size_t at = 4; at < 252; at += 8) {
        std::fill_n(every_other.begin() + at, 4, std::uint8_t{0});
    }
    assert((Runs(0x1000, every_other, twin) == std::vector<Run>{{0, 256, true}}));
    const Bytes gpu(256, 0x55);
    assert(Upload(every_other, twin, gpu) == every_other);
}

// At the ends of the new data nobody knows: what is there stays the GPU's.
void EndsStayTheGpus() {
    const Bytes twin(256, 0);
    assert((Runs(0x1000, Written(256, {0, 252}), twin) ==
            std::vector<Run>{{0, 4, false}, {4, 252, true}, {252, 256, false}}));
    // Unless the guest is known to have written next to it (the page before, the upload before).
    assert((Runs(0x1000, Written(256, {0, 252}), twin, 64, 0) ==
            std::vector<Run>{{0, 252, true}, {252, 256, false}}));
    assert((Runs(0x1000, Written(256, {0, 252}), twin, 64, 64) == std::vector<Run>{{0, 256, true}}));
    const Bytes word(4, 0); // one word left over from an earlier upload
    assert((Runs(0x1000, word, word, 128, 128) == std::vector<Run>{{0, 4, true}}));
    assert((Runs(0x1000, word, word, 128, 0) == std::vector<Run>{{0, 4, false}}));
    assert((Runs(0x1000, word, word, 0, 128) == std::vector<Run>{{0, 4, false}}));
}

// Longer pieces and thinly written memory are not one block of new data.
void OtherDataStaysTheGpus() {
    const Bytes twin(1024, 0);
    Bytes two_blocks(1024, 7);
    std::fill_n(two_blocks.begin() + 400, 68, std::uint8_t{0});
    assert((Runs(0x1000, two_blocks, twin) ==
            std::vector<Run>{{0, 400, true}, {400, 468, false}, {468, 1024, true}}));
    Bytes thin(1024, 0); // 4 of every 32 bytes
    for (std::size_t at = 0; at < 1024; at += 32) {
        std::fill_n(thin.begin() + at, 4, std::uint8_t{7});
    }
    const auto runs = Runs(0x1000, thin, twin);
    assert(runs.size() == 64 && !runs[1].changed);
}

// With marks in the guest's memory first, every word the game writes shows, whatever was there.
void MarksShowEveryWord() {
    constexpr std::uint64_t Address = 0x11376e6000;
    Bytes marks(4096);
    for (std::size_t at = 0; at < marks.size(); at += 4) {
        const std::uint32_t mark = VideoCore::TwinMark(Address + at);
        for (const std::uint32_t usual : {0u, 0x3f800000u, 0xbf800000u, 0xffffffffu, 0x01010101u}) {
            assert(mark != usual);
        }
        assert(at == 0 || mark != VideoCore::TwinMark(Address + at - 4));
        for (int byte = 0; byte < 4; ++byte) {
            marks[at + byte] = static_cast<std::uint8_t>(mark >> (8 * byte));
        }
    }
    Bytes guest = marks;
    std::fill(guest.begin() + 512, guest.begin() + 1024, std::uint8_t{0}); // zeros, over old zeros
    std::vector<Run> runs;
    VideoCore::ForEachWordDifference(Address, guest.data(), marks.data(), guest.size(),
                                     [&](std::uint64_t first, std::uint64_t last, bool changed) {
                                         runs.push_back({first, last, changed});
                                     });
    assert((runs == std::vector<Run>{{0, 512, false}, {512, 1024, true}, {1024, 4096, false}}));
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
    WordsInsideNewData();
    EndsStayTheGpus();
    OtherDataStaysTheGpus();
    MarksShowEveryWord();
    RunsCoverEverythingOnce();
    std::puts("twin runs: ok");
}
