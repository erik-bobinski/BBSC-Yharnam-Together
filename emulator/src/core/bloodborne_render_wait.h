// SPDX-FileCopyrightText: Copyright 2026 shadPS4 Emulator Project
// SPDX-License-Identifier: GPL-2.0-or-later

#pragma once

#include "common/types.h"

namespace Core::Bloodborne {

// The game's render thread holds up to two jobs (0x021B6910), and while it has one, the graphics
// context's command list is its own: before the main thread hands over a frame it waits for both to
// be done (0x021B6AF6). As a map loads, the main thread also clears the textures it has just made
// (0x00EBB960), at once and into that same list, without the wait. Now and then both wrote at one
// place: a list with pieces of two, which the graphics card cannot follow. In 10 of 122 test starts
// (2026-12-28): four of the ten ended the game, two of them with "device lost". It froze a loading
// screen on 2026-12-26.
// `job`, `other_job`: the render thread's, 0 when done. `waited_ms`: never for good.
constexpr s64 LongestRenderWaitMs = 200;
constexpr bool WaitsForRenderThread(u64 job, u64 other_job, s64 waited_ms) {
    return (job != 0 || other_job != 0) && waited_ms < LongestRenderWaitMs;
}

namespace Coop {
void InstallRenderWait(u64 base, u64 image_size);
} // namespace Coop

} // namespace Core::Bloodborne
