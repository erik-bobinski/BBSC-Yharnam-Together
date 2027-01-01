// SPDX-FileCopyrightText: Copyright 2026 shadPS4 Emulator Project
// SPDX-License-Identifier: GPL-2.0-or-later

#pragma once

#include <algorithm>
#include <cstdio>
#include <map>
#include <span>
#include <string>
#include <string_view>
#include <unordered_set>
#include <utility>
#include <vector>

#include "common/types.h"

namespace Core::Bloodborne {

// A sound the game started: when (steady clock, ms), its FMOD event and that event's name.
struct StartedSound {
    s64 ms = 0;
    u64 event = 0;
    std::string name;
    bool silent = false; // the second of a menu sound (MenuSoundOnce, ContactSoundOnce)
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

// When a new sound is let go. The game starts nearly every sound held (paused) and lets it go in the
// same or a later round of its sound manager, one round a frame. If a sound's recording is not ready
// as it starts, it begins with the next sound step, and the game lets it go right after. On the PS4
// two of the same sound come together or a frame, 33 ms, apart. At 90 FPS the rounds are 11 ms apart
// and a step comes at any time after the start: two copies of one recording lay 5 to 28 ms apart and
// cancelled each other's tones, hollow, "as if played twice" (2026-12-31: a chalice trap's two floor
// plates sink at once, o293800000 started twice within 0.03 ms; one began at once, the other with
// the next step, 11.6 ms later, and the recording held a copy of itself 512 samples later).
// The same goes for any two that start in rounds next to each other: the steps of two enemies of a
// kind, the wind of a chalice room that is played from two places (2026-12-27: s929236002, 12 ms
// apart for as long as the players stood there).
// So a new sound is let go only at the end of a round that followed a step, all of them at once: as
// on the PS4, together or 33 ms apart. At 30 FPS every round follows a step: nothing waits.
class SoundsOnTheStep {
public:
    // No step for this long (a load, say): the waiting sounds are let go without one.
    static constexpr s64 LongestWaitUs = 2 * SoundSteps::StepUs;

    void Started(u64 event) {
        std::erase(waiting, event); // the event begins anew
        fresh.insert(event);
    }
    // The game holds `event`, or lets it go. True: not now, LetGo tells when.
    bool Waits(u64 event, bool held, s64 now_us) {
        if (held) {
            if (std::erase(waiting, event) > 0) {
                fresh.insert(event); // still not heard
            }
            return false;
        }
        if (fresh.erase(event) == 0) {
            return std::ranges::find(waiting, event) != waiting.end();
        }
        if (waiting.empty()) {
            waiting_since = now_us;
        }
        waiting.push_back(event);
        return true;
    }
    void Stepped() {
        stepped = true;
    }
    // The end of the game's round: the sounds to let go now.
    std::vector<u64> LetGo(s64 now_us) {
        const bool due = stepped || now_us - waiting_since >= LongestWaitUs;
        stepped = false;
        return due ? std::exchange(waiting, {}) : std::vector<u64>{};
    }

private:
    std::unordered_set<u64> fresh; // started, not let go yet
    std::vector<u64> waiting;      // let go by the game, waiting for the step
    s64 waiting_since = 0;
    bool stepped = false;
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

namespace Coop {
void InstallSoundLog(u64 base, u64 image_size);
void InstallSoundSteps(u64 base, u64 image_size);
void InstallSoundsOnTheStep(u64 base, u64 image_size);
// The newest sounds this game started, as DescribeStartedSounds tells them (any thread).
std::string StartedSounds(s64 now_ms);
} // namespace Coop

} // namespace Core::Bloodborne
