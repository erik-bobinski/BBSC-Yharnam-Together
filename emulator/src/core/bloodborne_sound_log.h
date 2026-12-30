// SPDX-FileCopyrightText: Copyright 2026 shadPS4 Emulator Project
// SPDX-License-Identifier: GPL-2.0-or-later

#pragma once

#include <algorithm>
#include <cstdio>
#include <iterator>
#include <map>
#include <span>
#include <string>
#include <string_view>
#include <vector>

#include "common/types.h"

namespace Core::Bloodborne {

// A sound the game started: when (steady clock, ms), its FMOD event and that event's name.
struct StartedSound {
    s64 ms = 0;
    u64 event = 0;
    std::string name;
    bool silent = false; // the second of a menu sound (MenuSoundOnce, ContactSoundOnce)
    size_t again = 0;    // loops of this name that began once more with it (LoopsTogether)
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
                lines += sound.silent ? ", not heard" : "";
                lines += sound.again > 0 ? ", both begin here" : "";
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

// Two menus closing on frames next to each other start their sound twice, two items picked up at
// once start theirs twice in a frame. On the PS4 the two were 33 ms apart, or began together; at 60
// and 90 FPS they come 11 to 17 ms apart, or one mixer block (5 ms), where two copies of a recording
// cancel each other's tones: hollow, "as if played twice" (2026-12-27: f000001010 as an altar's menu
// closed, 17 ms; f000000300 with two Blood Vials, 5 ms). So of the same menu sound (their names start
// with an f) within one PS4 frame only the first is heard. Not the world's sounds: two of the same
// may come from two places.
class MenuSoundOnce {
public:
    // Whether the menu sound `name`, started at `now_us`, is to be silent.
    bool Silences(std::string_view name, s64 now_us) {
        if (!name.starts_with('f')) {
            return false;
        }
        const auto [heard, first] = last_heard.try_emplace(std::string{name}, now_us);
        if (!first && now_us >= heard->second && now_us - heard->second < SoundSteps::StepUs) {
            return true;
        }
        heard->second = now_us;
        return false;
    }

private:
    std::map<std::string, s64> last_heard;
};

// A weapon that drags over the ground or a wall makes its sound anew in every frame it touches
// something (z000000000 to z000000009, by what it touches). A swing that touches for 60 ms made it
// in two frames on the PS4; at 90 FPS in six, 11 ms apart, and two copies of a recording that close
// cancel each other's tones: hollow, "as if played twice" (2026-12-30: 11 swings at the ground, and
// each recording held a copy of itself 10.7 or 21.3 ms later). So of each such sound one PS4
// frame's are heard: those that start together, and the next ones only 33 ms later.
class ContactSoundOnce {
public:
    bool Silences(std::string_view name, s64 now_us) {
        constexpr std::string_view Contact = "z00000000";
        constexpr s64 SameFrameUs = 2'000; // less apart than this is one frame of the game
        if (!name.starts_with(Contact) || name.size() != Contact.size() + 1) {
            return false;
        }
        const auto [heard, first] = last_heard.try_emplace(std::string{name}, now_us);
        const s64 since = now_us - heard->second;
        if (first || since < 0 || since >= SoundSteps::StepUs) {
            heard->second = now_us;
            return false;
        }
        return since >= SameFrameUs;
    }

private:
    std::map<std::string, s64> last_heard;
};

// A chalice room's wind is a loop, played from two places, and each starts as the player comes near
// enough: half a metre of the way apart. Crossed in one frame of the PS4, both begin together; at 60
// and 90 FPS one comes a frame or two after the other, and as long as they play the two copies cancel
// each other's tones (2026-12-27: s929236002, 12 ms apart, the recording held a copy of itself
// 10.6 ms later the whole time). None may be dropped: one may end long before the other. So the
// loops that started within the last PS4 frame begin once more together with the new one: of their
// first 33 ms nobody hears that they start over.
class LoopsTogether {
public:
    // The loop `name` starts as `event`: the ones to begin again with it.
    std::vector<u64> With(std::string_view name, u64 event, s64 now_us) {
        Group& group = groups.try_emplace(std::string{name}).first->second;
        if (now_us < group.first_us || now_us - group.first_us >= SoundSteps::StepUs) {
            group = {.first_us = now_us, .last_us = now_us, .events = {event}};
            return {};
        }
        std::vector<u64> again;
        if (now_us - group.last_us >= SameFrameUs) {
            std::ranges::copy_if(group.events, std::back_inserter(again),
                                 [event](u64 other) { return other != event; });
        }
        if (std::ranges::find(group.events, event) == group.events.end()) {
            group.events.push_back(event);
        }
        group.last_us = now_us;
        return again;
    }

private:
    // Less apart than this is one frame of the game: as on the PS4, nothing to do.
    static constexpr s64 SameFrameUs = 2'000;
    struct Group {
        s64 first_us = -SoundSteps::StepUs;
        s64 last_us = -SoundSteps::StepUs;
        std::vector<u64> events;
    };
    std::map<std::string, Group> groups;
};

namespace Coop {
void InstallSoundLog(u64 base, u64 image_size);
void InstallSoundSteps(u64 base, u64 image_size);
// The newest sounds this game started, as DescribeStartedSounds tells them (any thread).
std::string StartedSounds(s64 now_ms);
} // namespace Coop

} // namespace Core::Bloodborne
