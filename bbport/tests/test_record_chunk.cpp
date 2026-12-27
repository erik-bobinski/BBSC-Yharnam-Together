// SPDX-License-Identifier: GPL-2.0-or-later
// A recorded command's data that is larger than a chunk (RecordChunk::Reserve, Store): a guest's
// game stopped itself on it, seconds after a wipe's reload (2026-12-25).
#include <algorithm>
#include <cstdio>
#include <cstring>
#include <memory>
#include <numeric>
#include <span>
#include <vector>

#include "video_core/renderer_vulkan/vk_scheduler.h"

using Vulkan::RecordChunk;

static int failures = 0;
#define CHECK(expression)                                                                          \
    do {                                                                                           \
        if (!(expression)) {                                                                       \
            std::printf("line %d: %s\n", __LINE__, #expression);                                   \
            ++failures;                                                                            \
        }                                                                                          \
    } while (false)

static std::span<const unsigned> StoreNumbers(RecordChunk& chunk, const std::vector<unsigned>& numbers) {
    const std::size_t bytes = numbers.size() * sizeof(unsigned);
    auto* stored = static_cast<unsigned*>(chunk.Store(bytes, alignof(unsigned)));
    CHECK(stored != nullptr);
    std::memcpy(stored, numbers.data(), bytes);
    return {stored, numbers.size()};
}

int main() {
    const auto chunk = std::make_unique<RecordChunk>();
    std::vector<unsigned> large(100'000), other(70'000), small(8);
    std::iota(large.begin(), large.end(), 1u);
    std::iota(other.begin(), other.end(), 5u);
    std::iota(small.begin(), small.end(), 9u);
    const std::size_t large_bytes = large.size() * sizeof(unsigned);
    const std::size_t other_bytes = other.size() * sizeof(unsigned);
    CHECK(!RecordChunk::Fits(large_bytes));
    CHECK(RecordChunk::Fits(RecordChunk::Capacity - RecordChunk::CommandRoom));
    CHECK(!RecordChunk::Fits(RecordChunk::Capacity - RecordChunk::CommandRoom + 1));

    for (int round = 0; round < 3; ++round) { // chunks are used again
        std::vector<int> ran;
        // Both spans of one command beside the chunk, reserved together.
        CHECK(chunk->Reserve(large_bytes + other_bytes));
        CHECK(chunk->Spilling());
        const auto first = StoreNumbers(*chunk, large);
        const auto second = StoreNumbers(*chunk, other);
        CHECK(chunk->Size() == 0);
        CHECK(chunk->Push([&, first, second](vk::CommandBuffer) {
            CHECK(std::ranges::equal(first, large));
            CHECK(std::ranges::equal(second, other));
            ran.push_back(1);
        }));
        // The next command's data is in the chunk again.
        CHECK(!chunk->Spilling());
        CHECK(chunk->Reserve(small.size() * sizeof(unsigned)));
        const auto third = StoreNumbers(*chunk, small);
        CHECK(chunk->Size() > 0);
        CHECK(chunk->Push([&, third](vk::CommandBuffer) {
            CHECK(std::ranges::equal(third, small));
            ran.push_back(2);
        }));
        // A full chunk is left for the next one, for large data too: the command must fit.
        CHECK(!chunk->Reserve(RecordChunk::Capacity - RecordChunk::CommandRoom));
        CHECK(chunk->Allocate(RecordChunk::Capacity - chunk->Size() - 100, 1) != nullptr);
        CHECK(!chunk->Reserve(large_bytes));
        CHECK(!chunk->Spilling());
        chunk->Execute({});
        CHECK((ran == std::vector<int>{1, 2}));
        CHECK(chunk->Empty() && chunk->Size() == 0);
    }
    std::printf(failures == 0 ? "record chunk: ok\n" : "record chunk: %d failures\n", failures);
    return failures != 0;
}
