// SPDX-FileCopyrightText: Copyright 2026 shadPS4 Emulator Project
// SPDX-License-Identifier: GPL-2.0-or-later

#pragma once

#include "common/types.h"

namespace Core::Bloodborne {

// The story lays a character down by one request as the loading screen ends, in each game by
// itself: a pose, an animation of a single frame that is held for good. A copy also takes what the
// game that runs the character says it plays. When both load at once (a wipe) that can be the
// moment before the character lay down there: the copy stands up again, and as nothing changes over
// there any more, for good. 2026-12-29, Simon in the Hamlet, dead for the host and on his feet for
// the guest; recreated with both hunters' recorded steps in 2 of 9 wipes: he lay for 25 ms, then
// stood. So for a moment after the request a held pose that falls back to idle is asked for again.
class StoryPose {
public:
    static constexpr s64 WatchedMs = 2'000;
    static constexpr s64 AskEveryMs = 200;
    static constexpr float HeldSeconds = 0.11f; // one frame at 30 a second, or three
    static constexpr bool Idle(s32 animation) {
        return animation >= 0 && animation % 1'000'000 == 0;
    }

    StoryPose() = default;
    StoryPose(s32 animation, s64 now_ms) : asked(animation), at_ms(now_ms) {}
    bool Watched(s64 now_ms) const {
        return now_ms - at_ms < WatchedMs;
    }
    // Each frame: `plays`, what the body plays, and how long that is. True: ask again.
    bool Tick(s32 plays, float seconds, s64 now_ms) {
        if (plays == asked) {
            held = seconds > 0.0f && seconds <= HeldSeconds;
            return false;
        }
        if (!held || !Idle(plays) || !Watched(now_ms) || now_ms - asked_again_ms < AskEveryMs) {
            return false;
        }
        asked_again_ms = now_ms;
        return true;
    }

private:
    s32 asked = -1;
    s64 at_ms = 0;
    s64 asked_again_ms = -AskEveryMs;
    bool held = false; // seen playing, and a pose
};

namespace Coop {
void InstallStoryPoses(u64 base, u64 image_size);
// Each frame, the game's thread.
void KeepStoryPoses();
} // namespace Coop

} // namespace Core::Bloodborne
