// SPDX-FileCopyrightText: Copyright 2026 shadPS4 Emulator Project
// SPDX-License-Identifier: GPL-2.0-or-later

#pragma once

#include <algorithm>

#include "common/types.h"

namespace Core::Bloodborne {

// Metres a frame's lift may leave a character higher: more than any stairs' step only a stuck one
// keeps.
inline constexpr float HighestStep = 0.2f;

// What a character keeps of this frame's lift. To get up stairs, the game (0x01A4A730) lifts every
// character by 0.3 m each frame, moves it and sets it down on the ground it then finds below. A
// body that got into a wall or into another body finds "ground" at once and keeps the whole lift,
// every frame until it is out: 9 m/s at 30 FPS, where its fall soon wins, and three times that at
// 90 FPS. The bosses of a chalice were thrown through their arena's ceiling, 4 m in 0.2 s, and one
// stood on top of it for the whole fight (2026-12-28: 15 of 22 bodies put into a wall or another
// body at 90 FPS, none of 22 at 30). So what only a stuck body keeps, more than the steps of any
// stairs, is kept by the time the frame took and not by the frame.
// `kept`: metres, `seconds`: the frame's.
inline float StepKept(float kept, float seconds) {
    constexpr float Ps4Frames = 30.0f; // a second
    if (kept <= HighestStep || seconds <= 0.0f || seconds * Ps4Frames >= 1.0f) {
        return kept;
    }
    return kept * seconds * Ps4Frames;
}

// The same for a character that another member's game moves: it knows how high the character
// stands (`missing`: metres from here up to there), so a stuck one is lifted that far and no
// further. A hunter who opened a gate rose 1.5 m into it on the other's screen, and fell back
// (2026-12-29; as on a PS4, 9 m/s for 0.2 s). A copy put into that gate by hand rose 1.42 to 1.47 m
// without this, 0.03 m with it.
inline float CopyStepKept(float kept, float missing, float seconds) {
    return kept <= HighestStep ? kept : std::clamp(missing, 0.0f, StepKept(kept, seconds));
}

namespace Coop {
void InstallStepUp(u64 base, u64 image_size);
} // namespace Coop

} // namespace Core::Bloodborne
