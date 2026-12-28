// SPDX-FileCopyrightText: Copyright 2026 shadPS4 Emulator Project
// SPDX-License-Identifier: GPL-2.0-or-later

#pragma once

#include <cstdint>
#include <cstdlib>

// Two rooms of a chalice dungeon each bring their own copy of the wall round the door between them:
// the same 5,500 triangles in the same place, with other moss on them. Which copy is seen is up to
// the rounding of their depths, brick by brick, and that changes with every few millimetres the
// camera moves: the bricks flicker (2026-12-27, both players: 46 of 168 frames). The game's own rule
// for equal depths is that what is drawn later is in front. This makes it hold for depths that are
// only nearly equal: the earlier a piece is drawn, the deeper it goes, by a hair. The order of the
// pieces is the same in every frame.
namespace Vulkan::OverlapBias {

constexpr uint32_t ChaliceDungeons = 0x1D000000; // the packed map, area 29
constexpr uint32_t Steps = 64;                   // a view of three rooms has about 45

struct Bias {
    float constant{}; // units of the depth buffer's last place
    float slope{};    // pixels along the surface
};

inline Bias& Unit() {
    // BB_OVERLAP_BIAS=<constant>,<slope>: the size of one step; 0 is off.
    static Bias unit = [] {
        Bias value{1.0f, 1.0f / 64.0f};
        if (const char* env = std::getenv("BB_OVERLAP_BIAS"); env && *env) {
            char* end = nullptr;
            value.constant = std::strtof(env, &end);
            value.slope = *end == ',' ? std::strtof(end + 1, nullptr) : 0.0f;
        }
        return value;
    }();
    return unit;
}

// The pieces of one pass in the order they are drawn. A piece is known by where its matrix lies:
// all parts of it share that, and draws of one piece in a row share a step, so they keep their depths
// to each other.
class Order {
public:
    void Restart() {
        piece = 0;
        drawn = 0;
    }

    [[nodiscard]] bool Fresh() const {
        return drawn == 0;
    }

    uint32_t StepOf(uint64_t matrix_address) {
        if (matrix_address != piece || drawn == 0) {
            piece = matrix_address;
            ++drawn;
        }
        return drawn < Steps ? Steps - drawn : 0;
    }

private:
    uint64_t piece = 0;
    uint32_t drawn = 0;
};

// Away from the camera: with a depth that grows with the distance, or one that falls. Never towards
// it: what a later pass draws onto the same surface has no step and must not end up behind it.
inline Bias Of(uint32_t step, bool deeper_is_greater) {
    const float amount = float(step) * (deeper_is_greater ? 1.0f : -1.0f);
    return {Unit().constant * amount, Unit().slope * amount};
}

} // namespace Vulkan::OverlapBias
