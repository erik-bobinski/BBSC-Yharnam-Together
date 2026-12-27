// SPDX-FileCopyrightText: Copyright 2026 shadPS4 Emulator Project
// SPDX-License-Identifier: GPL-2.0-or-later

#pragma once

#include <algorithm>
#include <cstdio>
#include <span>
#include <string>
#include <vector>

#include "common/types.h"

namespace Core::Bloodborne {

// A sound the game started: when (steady clock, ms), its FMOD event and that event's name.
struct StartedSound {
    s64 ms = 0;
    u64 event = 0;
    std::string name;
};

// The same sound started again this soon is heard as one that sounds wrong, not as two.
// (2026-12-26: some of a boss's roars held a second copy of themselves 10.7 ms later.)
constexpr s64 SoundTwiceMs = 60;

// The sounds of a bug report (F9), oldest first, the time before `now_ms` in seconds first. A sound
// started again within SoundTwiceMs says so, and the first line counts them.
inline std::string DescribeStartedSounds(std::span<const StartedSound> sounds, s64 now_ms) {
    std::string lines;
    size_t twice = 0;
    for (size_t i = 0; i < sounds.size(); ++i) {
        const StartedSound& sound = sounds[i];
        char text[64];
        std::snprintf(text, sizeof(text), "%.3f ", static_cast<double>(sound.ms - now_ms) / 1000.0);
        lines += text + sound.name;
        for (size_t before = i; before-- > 0 && sound.ms - sounds[before].ms <= SoundTwiceMs;) {
            if (sounds[before].name == sound.name) {
                ++twice;
                std::snprintf(text, sizeof(text), "  TWICE, %lld ms after the last, %s event",
                              static_cast<long long>(sound.ms - sounds[before].ms),
                              sounds[before].event == sound.event ? "the same" : "another");
                lines += text;
                break;
            }
        }
        lines += '\n';
    }
    return std::to_string(sounds.size()) + " sounds started, " + std::to_string(twice) +
           " of them twice within " + std::to_string(SoundTwiceMs) + " ms\n" + lines;
}

// When the game's sounds take a step (FMOD's EventSystem::update, which the game calls once a
// frame). A third of its sounds have several layers, and an event starts one layer a step: on the
// PS4 they come 33 ms apart, a full, thick sound. At 90 FPS they came 11 ms apart, and where two
// layers play the same recording they cancel each other's tones: hollow, "as if played twice"
// (2026-12-26, the Loran Darkbeast's roar c508008008; measured: one frame apart at 30 FPS and at
// 90). So the sounds step 30 times a second at any frame rate. The update reads the clock itself: a
// step left out is made up for by the next.
class SoundSteps {
public:
    static constexpr s64 StepUs = 33'333;

    // Whether the update at `now_us` runs: the frame nearest to a 30th of a second after the last.
    bool Runs(s64 now_us) {
        const s64 frame = std::clamp<s64>(now_us - last_call, 0, StepUs);
        last_call = now_us;
        if (now_us >= last_step && now_us - last_step < StepUs - frame / 2) {
            return false;
        }
        last_step = now_us;
        return true;
    }

private:
    s64 last_call = -StepUs;
    s64 last_step = -StepUs;
};

namespace Coop {
void InstallSoundLog(u64 base, u64 image_size);
void InstallSoundSteps(u64 base, u64 image_size);
// The newest sounds this game started, as DescribeStartedSounds tells them (any thread).
std::string StartedSounds(s64 now_ms);
} // namespace Coop

} // namespace Core::Bloodborne
