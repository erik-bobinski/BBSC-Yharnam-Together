// SPDX-FileCopyrightText: Copyright 2026 shadPS4 Emulator Project
// SPDX-License-Identifier: GPL-2.0-or-later

#pragma once

#include "common/types.h"

namespace Core::Bloodborne {

// The wind that bends plants (2026-12-31, the flowers of Gehrman's garden in the ending): the game
// makes it for each frame as the wind's speed times the frame's length (0x02314A60), always 1/30 s
// on the PS4. The shader takes it as it is and bends the plant by it, so at 90 FPS they swayed a
// third as far, and since no two frames are of the same length every plant jumped a little on every
// frame (measured: the strength is the frame's length times 36.67, +-0.4 %, over 3382 frames; the
// flowers of the cutscene moved back and forth by a pixel at 720p, with every upscaler and without).
constexpr float Ps4FrameSeconds = 1.0f / 30.0f;

// What the wind's speed is multiplied by in a frame of `seconds`, so that the game's product is a
// PS4 frame's. A frame of no length (the world stands still) keeps no wind, as in the game.
constexpr float SteadyWind(float seconds) {
    return seconds > 0.0f ? Ps4FrameSeconds / seconds : 1.0f;
}

namespace Coop {
void InstallSteadyWind(u64 base, u64 image_size);
}

} // namespace Core::Bloodborne
