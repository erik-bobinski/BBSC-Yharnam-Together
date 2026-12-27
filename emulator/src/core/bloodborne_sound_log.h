// SPDX-FileCopyrightText: Copyright 2026 shadPS4 Emulator Project
// SPDX-License-Identifier: GPL-2.0-or-later

#pragma once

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

namespace Coop {
void InstallSoundLog(u64 base, u64 image_size);
// The newest sounds this game started, as DescribeStartedSounds tells them (any thread).
std::string StartedSounds(s64 now_ms);
} // namespace Coop

} // namespace Core::Bloodborne
