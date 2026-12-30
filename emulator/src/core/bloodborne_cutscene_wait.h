// SPDX-FileCopyrightText: Copyright 2026 shadPS4 Emulator Project
// SPDX-License-Identifier: GPL-2.0-or-later

#pragma once

#include <optional>
#include "common/types.h"

namespace Core::Bloodborne {

// A cutscene fades to black first and loads after that: its file, its sounds, effects and
// characters, the textures of its place. The game waits for all of them without a limit, under the
// black screen, and takes no skip before the first picture (SprjRemoMan +0x168 bit 1 is off). On
// 2026-12-29 a host's game stayed there for good as Orphan of Kos came: 90 black frames a second,
// no sound of the cutscene, the fight behind it, and its teammate's skip waited for its vote too.
// So the wait has an end: Options after AskableMs, by itself after LongestMs. The cutscene is then
// ended the game's own way, as a skipped one, and the map's script goes on.
class CutsceneLoadWait {
public:
    static constexpr s64 AskableMs = 5'000;
    // A slow disk's longest load is far below it (0.4 s on the test PC).
    static constexpr s64 LongestMs = 30'000;
    enum class Step { Go, Report, End };
    // Each frame of the cutscene player's playing step. `shows`: the cutscene has a picture.
    // Report comes once, at AskableMs: what is missing goes to the log. End comes once, too.
    Step Tick(bool shows, bool options, s64 now_ms) {
        if (shows) {
            Reset();
            return Step::Go;
        }
        if (!since_ms) {
            since_ms = now_ms;
        }
        const s64 waited = now_ms - *since_ms;
        if (ended || waited < AskableMs) {
            return Step::Go;
        }
        if (options || waited >= LongestMs) {
            ended = true;
            return Step::End;
        }
        if (!reported) {
            reported = true;
            return Step::Report;
        }
        return Step::Go;
    }
    // Out of the playing step.
    void Reset() {
        since_ms.reset();
        reported = false;
        ended = false;
    }
    s64 WaitedMs(s64 now_ms) const {
        return since_ms ? now_ms - *since_ms : 0;
    }

private:
    std::optional<s64> since_ms;
    bool reported = false;
    bool ended = false;
};

namespace Coop {
// The playing step's frame: `manager` is SprjRemoMan.
void WatchCutsceneLoad(u64 manager);
void ForgetCutsceneLoad();
// Options as the pad has it (the pad's thread).
void NoteCutsceneOptions(bool options);
} // namespace Coop

} // namespace Core::Bloodborne
