// SPDX-FileCopyrightText: Copyright 2026 shadPS4 Emulator Project
// SPDX-License-Identifier: GPL-2.0-or-later

#pragma once

#include <algorithm>
#include <cmath>
#include <numbers>

#include "common/types.h"

namespace Core::Bloodborne {

// What another hunter's copy turns this frame. With each packet of that hunter the game sets a turn
// a frame, a fifth of what is left to the heading it sent (0x01525072), and takes that turn every
// frame until it stands within 0.001 of it (0x0152555A): after five frames, exactly. Its place has a
// check not to go past the one sent, its heading has none. Getting on a ladder, the animation turns
// the copy too: it missed the heading and went on turning, five times round at 90 FPS, where a
// packet comes every 13 to 24 frames (2026-12-27; at 30 FPS every five, so the next one stopped it).
// `turn`: the game's, `left`: to the heading sent. Never past it, and back at the same pace.
inline float RemoteTurn(float turn, float left) {
    constexpr float Round = 2.0f * std::numbers::pi_v<float>;
    left -= Round * std::nearbyint(left / Round);
    const float pace = std::abs(turn);
    return std::clamp(left, -pace, pace);
}

namespace Coop {
void InstallRemoteTurn(u64 base, u64 image_size);
} // namespace Coop

} // namespace Core::Bloodborne
