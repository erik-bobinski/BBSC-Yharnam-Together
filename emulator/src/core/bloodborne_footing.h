// SPDX-FileCopyrightText: Copyright 2026 shadPS4 Emulator Project
// SPDX-License-Identifier: GPL-2.0-or-later

#pragma once

#include "common/types.h"

namespace Core::Bloodborne {

// An enemy falls (c9999.hks, Act_Fall) when its game answers "is it falling" with yes for one
// frame: it stands on nothing. For a copy of another member's enemy the game waits until that took
// a second, as a copy goes where it is sent. When the enemy comes to this game (the nearest
// player's game runs each enemy) that patience ends at once, while it still stands where it was
// sent, a little above the ground this game finds: it fell in place, landed and hit who stood there
// (2026-12-29, a big fishman of the Hamlet). Two games on one PC: after 10 of 150 hand-overs it
// hung in the air for 11 to 112 ms, always in the game it came to; without this it landed 30 to 60
// ms later. So for a moment after it came, a gap that is only as long as a short drop is no fall.
// `since_ms`: since the enemy came to this game; `in_air`: seconds, the game's own count.
constexpr bool KeepsFooting(s64 since_ms, float in_air) {
    constexpr s64 SettlesMs = 1'000;
    constexpr float ShortDrop = 0.3f; // 0.44 m
    return since_ms >= 0 && since_ms < SettlesMs && in_air < ShortDrop;
}

namespace Coop {
void InstallFooting(u64 base, u64 image_size);
} // namespace Coop

} // namespace Core::Bloodborne
