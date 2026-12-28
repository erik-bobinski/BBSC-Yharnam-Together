// SPDX-FileCopyrightText: Copyright 2026 shadPS4 Emulator Project
// SPDX-License-Identifier: GPL-2.0-or-later
// overlap_bias.h: which of two walls in the same place is in front.
#include <cassert>
#include <cstdio>
#include "gpu/shadps4/video_core/renderer_vulkan/overlap_bias.h"

using namespace Vulkan::OverlapBias;

int main() {
    // The door both players saw flicker (2026-12-27): the room, a piece between, the corridor. What
    // is drawn later has the smaller step, so it is in front.
    constexpr uint64_t Room = 0x112ab83e80, Between = 0x112ab6a4a0, Corridor = 0x112ab7aee0;
    Order order;
    assert(order.Fresh());
    const uint32_t room = order.StepOf(Room);
    assert(!order.Fresh());
    assert(order.StepOf(Room) == room); // its other parts
    const uint32_t between = order.StepOf(Between);
    const uint32_t corridor = order.StepOf(Corridor);
    assert(room > between && between > corridor && corridor > 0);
    // More of the room after that: drawn later, so in front again, as the game means it.
    assert(order.StepOf(Room) < corridor);
    // The next frame is the same.
    order.Restart();
    assert(order.Fresh());
    assert(order.StepOf(Room) == room && order.StepOf(Between) == between);
    // More pieces than steps: the last ones share none.
    order.Restart();
    uint32_t last = Steps;
    for (uint64_t i = 1; i <= Steps + 20; ++i) {
        const uint32_t step = order.StepOf(i * 96);
        assert(i < Steps ? step == last - 1 : step == 0);
        last = step;
    }
    // Deeper is away from the camera, whichever way the depth runs.
    assert(Of(3, true).constant > 0.0f && Of(3, true).slope > 0.0f);
    assert(Of(3, false).constant == -Of(3, true).constant);
    assert(Of(0, true).constant == 0.0f && Of(0, true).slope == 0.0f);
    std::puts("overlap bias: ok");
}
