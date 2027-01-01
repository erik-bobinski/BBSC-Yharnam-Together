// SPDX-FileCopyrightText: Copyright 2026 shadPS4 Emulator Project
// SPDX-License-Identifier: GPL-2.0-or-later

#pragma once

#include "common/types.h"

namespace Core::Bloodborne {

// The ground under a teammate's steps (2026-12-30; two test games 2026-12-31). Each frame the game
// notes what a character stands on for its step sounds (0x018BF1C2): the ladder it is on, nothing
// while it is in the air, else what its feet touch; touching nothing it knows keeps the last. Of
// another game's hunter it knows neither the ladder (0 of 226,853 readings on one) nor the air (it
// always says "on the ground"), so the last ground stayed: out of water, a teammate climbed a
// whole ladder splashing. A copy with nothing under its feet now goes the way one's own hunter
// goes: the game looks for the ladder it is at, and without one it is in the air.
// `nothing_ms`: for how long there was nothing under its feet, -1 when there is something.
constexpr bool CopyOffTheGround(s64 nothing_ms) {
    constexpr s64 SureMs = 50; // a step on stairs or a jolt of the connection
    return nothing_ms >= SureMs;
}

namespace Coop {
void InstallCopySteps(u64 base, u64 image_size);
} // namespace Coop

} // namespace Core::Bloodborne
