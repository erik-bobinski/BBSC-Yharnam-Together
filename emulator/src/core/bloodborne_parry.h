// SPDX-FileCopyrightText: Copyright 2026 shadPS4 Emulator Project
// SPDX-License-Identifier: GPL-2.0-or-later

#pragma once

#include "common/types.h"

namespace Core::Bloodborne {

// Parries in co-op. An enemy reels (c9999.hks, Act_Damaged) when, in one frame of the game that
// runs it, it was hit and has two effects: 50, its attack can be parried now, and 51, hit by a gun.
// Each lasts 0.03 s and is given again while it holds. For a member whose game does not run the
// enemy three things went wrong (2026-12-29, two games on one PC: 11 of 18 shots in the window
// worked, all of the other player's; fewer over the internet, where nobody saw one work on a boss):
// - The game takes an effect's way through the network off its time (0x018C68B0), so of these two
//   little or nothing was left when they arrived: they now arrive whole.
// - The shooter saw the window open late, and it had closed by the time the shot was known: now the
//   shooter's game says with the shot that the window was open where it was fired.
// - The game that runs the enemy only counts a hit it saw itself, its own copy of the bullet: the
//   word that a gun hit now counts as one.
// With all three, over a connection of 40 or 80 ms each way and at 30 or 90 FPS: 41 of 47 shots in
// the window parried, 3 of 34 outside it.
constexpr s32 ParryWindowEffect = 50;
constexpr s32 GunHitEffect = 51;
constexpr s32 ChargedHitEffect = 56; // a charged blow from behind, 0.03 s too

// When an effect counts as sent: `sent`, and `now` as the game tells it, in milliseconds. One that
// was long on its way (a stall) stays as old as it is.
constexpr u32 EffectSentAt(s32 effect, u32 sent, u32 now) {
    constexpr s32 LongestWay = 500;
    const bool brief =
        effect == ParryWindowEffect || effect == GunHitEffect || effect == ChargedHitEffect;
    const s32 age = static_cast<s32>(now - sent);
    return brief && age > 0 && age <= LongestWay ? now : sent;
}

// Whether the shooter's game says too that the enemy's window was open: the effect just given to an
// enemy that another game runs, and whether it has the window here.
constexpr bool TellsWindow(s32 effect, bool runs_here, bool window) {
    return effect == GunHitEffect && !runs_here && window;
}

// Whether the effect that arrived makes a parry, for the game that runs the enemy: the other of the
// two is on it. They come in packets of their own, in any order.
constexpr bool MakesParry(s32 effect, bool runs_here, bool window, bool gun_hit) {
    return runs_here &&
           ((effect == GunHitEffect && window) || (effect == ParryWindowEffect && gun_hit));
}

namespace Coop {
void InstallParry(u64 base, u64 image_size);
} // namespace Coop

} // namespace Core::Bloodborne
