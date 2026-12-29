// SPDX-License-Identifier: GPL-2.0-or-later
// The destinations of the game's copy shader in runs (buffer_cache/copy_runs.h):
//   ninja -C out/gpu copy-runs-test && out/gpu/copy-runs-test.exe
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <vector>
#include "video_core/buffer_cache/copy_runs.h"

namespace {

struct Piece {
    std::uint64_t start, size;
    bool operator==(const Piece&) const = default;
};
using Pieces = std::vector<Piece>;

Pieces Runs(const Pieces& pieces) {
    Pieces runs;
    VideoCore::ForEachCopyRun(
        pieces.size(), [&](std::size_t i) { return pieces[i].start; },
        [&](std::size_t i) { return pieces[i].size; },
        [&](std::uint64_t first, std::uint64_t size) { runs.push_back({first, size}); });
    return runs;
}

// A model's vertices: 90 pieces of up to 256 bytes, one run.
void TestOneModel() {
    Pieces pieces;
    for (std::uint64_t at = 0; at < 22980; at += 256) {
        pieces.push_back({0x1000 + at, at + 256 <= 22980 ? 256 : 22980 - at});
    }
    assert(pieces.size() == 90);
    assert((Runs(pieces) == Pieces{{0x1000, 22980}}));
}

// Gaps, overlaps and pieces in another order start a new run, and every byte stays covered.
void TestSeparate() {
    assert((Runs({{0, 256}, {512, 256}}) == Pieces{{0, 256}, {512, 256}}));
    assert((Runs({{256, 256}, {0, 256}}) == Pieces{{256, 256}, {0, 256}}));
    assert((Runs({{0, 256}, {128, 256}}) == Pieces{{0, 256}, {128, 256}}));
    assert((Runs({{0, 16}, {16, 16}, {48, 16}, {64, 16}}) == Pieces{{0, 32}, {48, 32}}));
}

void TestEmpty() {
    assert(Runs({}).empty());
    assert(Runs({{64, 0}}).empty());
    assert((Runs({{64, 0}, {64, 16}}) == Pieces{{64, 16}}));
}

} // namespace

int main() {
    TestOneModel();
    TestSeparate();
    TestEmpty();
    std::puts("copy-runs-test: ok");
}
