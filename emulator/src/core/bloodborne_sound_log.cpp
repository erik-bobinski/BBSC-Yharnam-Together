// SPDX-FileCopyrightText: Copyright 2026 shadPS4 Emulator Project
// SPDX-License-Identifier: GPL-2.0-or-later

// The newest sounds the game started, kept for a bug report (F9): a sound bug is over before anyone
// can look, and the recording alone does not say whether the game started a sound twice or its
// mixer played one twice. Every sound of the game is an FMOD event, started by EventI::start.

#include <algorithm>
#include <array>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <deque>
#include <mutex>
#include <string>
#include <thread>
#include <unordered_set>
#include <vector>

#include "common/logging/log.h"
#include "core/bloodborne_re_internal.h"
#include "core/bloodborne_sound_log.h"
#include "core/cpu_patches.h"

namespace Core::Bloodborne {

namespace {

// EventI's vtable: what every event begins with.
constexpr u64 SoundTypeOffset = 0x052D9500;
// EventI::start (slot 2 of that table): push rbp; mov rbp, rsp; push r15; push r14;
// push rbx; sub rsp, 0x28. The event is in rdi.
constexpr u64 SoundStartOffset = 0x00DDCA00;
constexpr std::array<u8, 13> SoundStart{0x55, 0x48, 0x89, 0xE5, 0x41, 0x57, 0x41,
                                        0x56, 0x53, 0x48, 0x83, 0xEC, 0x28};
// EventI::getInfo (slot 4): (event, int* index, char** name, FMOD_EVENT_INFO* info), any of the
// last three null. For index and name it only reads the event.
constexpr u64 SoundInfoOffset = 0x00DDBA30;
constexpr std::array<u8, 13> SoundInfo{0x55, 0x48, 0x89, 0xE5, 0x41, 0x57, 0x41,
                                       0x56, 0x41, 0x55, 0x41, 0x54, 0x53};

// EventI::setMute (slot 25): (event, bool). On an event that has not started yet it only keeps the
// wish (+0x98, bit 14), which start follows.
constexpr u64 SoundMuteOffset = 0x00DE2460;
constexpr std::array<u8, 13> SoundMute{0x55, 0x48, 0x89, 0xE5, 0x41, 0x56, 0x53,
                                       0x41, 0x89, 0xF6, 0x48, 0x89, 0xFB};

// EventI::setPaused (slot 23): (event, bool), the bit SoundHeld of its state.
constexpr u64 SoundHoldOffset = 0x00DE22B0;
constexpr std::array<u8, 15> SoundHold{0x55, 0x48, 0x89, 0xE5, 0x41, 0x57, 0x41, 0x56,
                                       0x41, 0x54, 0x53, 0x48, 0x83, 0xEC, 0x20};
constexpr u32 SoundHeld = 0x2000;
// In the game's sound manager's round (0x02800E30, once a frame on the game's thread, after the sound
// update): every sound has had its turn. mov rdi, [rbx + 0x600].
constexpr u64 SoundRoundEndOffset = 0x02801248;
constexpr std::array<u8, 7> SoundRoundEnd{0x48, 0x8B, 0xBB, 0x00, 0x06, 0x00, 0x00};

// FMOD_EVENT_INFO, of which the length is asked: -1 is a sound without an end.
struct SoundInfoResult {
    s32 memory_used = 0;
    s32 position_ms = 0;
    s32 length_ms = 0;
    s32 other[13]{};
};
static_assert(sizeof(SoundInfoResult) == 0x40);
constexpr u64 SoundStateOffset = 0x98; // of an event
constexpr u32 SoundPlaying = 0x1000;
constexpr u64 SoundPlaceOffset = 0x12C; // three floats
constexpr u64 SoundDefinitionOffset = 0xF8;

constexpr size_t MostSounds = 4096; // a minute and more of a fight
constexpr size_t MostName = 64;

std::mutex sounds_mutex;
std::deque<StartedSound> sounds;
u64 sound_info = 0;
u64 sound_type = 0;
u64 sound_mute = 0; // 0: not this game's, every sound is heard
MenuSoundOnce menu_sounds;
ContactSoundOnce contact_sounds;
bool contact_sounds_once = true;
SoundsOnTheStep on_the_step;
u64 sound_hold = 0; // 0: a sound is heard as soon as the game lets it go
std::unordered_set<u64> muted; // the events silenced so: the game uses them again

using GetInfo = s32 PS4_SYSV_ABI (*)(u64, s32*, const char**, void*);

// Whether an event kept from a moment ago is one still. As an area loads the game frees events and
// uses their memory again: on 2026-12-30 a guest's game crashed in getInfo a second after a trip,
// at an address of 0xFF bytes that also passed for "plays".
bool IsSound(u64 event) {
    if (!HasMemoryAccess(event, 0x1A0, MemoryProt::CpuRead) ||
        ReadValue<u64>(event, 0) != sound_type) {
        return false;
    }
    const u64 definition = ReadValue<u64>(event, SoundDefinitionOffset);
    if (definition == 0) {
        return true; // getInfo and start look for that themselves
    }
    if (!HasMemoryAccess(definition, 0x30, MemoryProt::CpuRead)) {
        return false;
    }
    const u64 parent = ReadValue<u64>(definition, 0);
    return parent == 0 || HasMemoryAccess(parent, 0x100, MemoryProt::CpuRead);
}

bool Plays(u64 event) {
    u32 state = 0;
    if (!IsSound(event)) {
        return false;
    }
    std::memcpy(&state, reinterpret_cast<const void*>(event + SoundStateOffset), sizeof(state));
    return (state & SoundPlaying) != 0;
}

s32 SoundLength(u64 event) {
    SoundInfoResult info;
    return reinterpret_cast<GetInfo>(sound_info)(event, nullptr, nullptr, &info) == 0
               ? info.length_ms
               : 0;
}

void PS4_SYSV_ABI NoteSoundStart(u64, const GuestRegisterSnapshot* registers) {
    StartedSound sound{.ms = std::chrono::duration_cast<std::chrono::milliseconds>(
                                 std::chrono::steady_clock::now().time_since_epoch())
                                 .count(),
                       .event = registers->rdi};
    const char* name = nullptr;
    s32 index = -1;
    bool gone = true;
    // An event that is gone has no definition (+0xF8): start refuses it, so there is no name to
    // ask.
    if (IsSound(sound.event) &&
        reinterpret_cast<GetInfo>(sound_info)(sound.event, &index, &name, nullptr) == 0 &&
        name != nullptr && HasMemoryAccess(reinterpret_cast<u64>(name), 1, MemoryProt::CpuRead)) {
        sound.name.assign(name, strnlen(name, MostName));
        gone = false;
    } else {
        sound.name = "no name";
    }
    // The rig's: every start as it comes, for a test that also writes the sound (BB_AUDIO_DUMP).
    static std::FILE* const file = [] {
        const char* path = std::getenv("BB_SOUND_LOG");
        return path != nullptr && *path != '\0' ? std::fopen(path, "w") : nullptr;
    }();
    const s32 length = gone || file == nullptr ? 0 : SoundLength(sound.event);
    std::scoped_lock lock{sounds_mutex};
    if (sound_hold != 0 && !gone) {
        on_the_step.Started(sound.event);
    }
    if (sound_mute != 0 && !gone) {
        const auto set_mute = reinterpret_cast<s32 PS4_SYSV_ABI (*)(u64, bool)>(sound_mute);
        const s64 now_us = std::chrono::duration_cast<std::chrono::microseconds>(
                               std::chrono::steady_clock::now().time_since_epoch())
                               .count();
        if (menu_sounds.Silences(sound.name, now_us) ||
            (contact_sounds_once && contact_sounds.Silences(sound.name, now_us))) {
            sound.silent = set_mute(sound.event, true) == 0;
            muted.insert(sound.event);
        } else if (muted.erase(sound.event) > 0) {
            set_mute(sound.event, false);
        }
    }
    if (file != nullptr) {
        std::array<float, 3> at{};
        if (!gone) {
            std::memcpy(at.data(), reinterpret_cast<const void*>(sound.event + SoundPlaceOffset),
                        sizeof(at));
        }
        std::fprintf(file, "%lld %#llx %s%s length %d at %.2f %.2f %.2f\n",
                     static_cast<long long>(sound.ms),
                     static_cast<unsigned long long>(sound.event), sound.name.c_str(),
                     sound.silent ? " silent" : "", length, at[0], at[1], at[2]);
        std::fflush(file);
    }
    sounds.push_back(std::move(sound));
    if (sounds.size() > MostSounds) {
        sounds.pop_front();
    }
}

// EventSystemI::update (slot 17 of its vtable, 0x052CEAD0): push rbp; mov rbp, rsp; push r15; push
// r14; push r13; push r12; push rbx; sub rsp, 0x18. The game's one call a frame, on its own thread.
constexpr u64 SoundUpdateOffset = 0x00D1E250;
constexpr std::array<u8, 17> SoundUpdate{0x55, 0x48, 0x89, 0xE5, 0x41, 0x57, 0x41, 0x56, 0x41,
                                         0x55, 0x41, 0x54, 0x53, 0x48, 0x83, 0xEC, 0x18};
SoundSteps sound_steps;

s64 NowUs() {
    return std::chrono::duration_cast<std::chrono::microseconds>(
               std::chrono::steady_clock::now().time_since_epoch())
        .count();
}

// True: no update this frame, and the game hears that it went well (0).
bool PS4_SYSV_ABI SkipSoundUpdate(u64, const GuestRegisterSnapshot*) {
    if (!sound_steps.Runs(NowUs())) {
        return true;
    }
    std::scoped_lock lock{sounds_mutex};
    on_the_step.Stepped();
    return false;
}

thread_local bool letting_go = false;

// True: the sound stays held for now, and the game hears that it went well (0).
bool PS4_SYSV_ABI HoldToTheStep(u64, const GuestRegisterSnapshot* registers) {
    if (letting_go) {
        return false;
    }
    std::scoped_lock lock{sounds_mutex};
    return on_the_step.Waits(registers->rdi, (registers->rsi & 0xFF) != 0, NowUs());
}

void PS4_SYSV_ABI LetSoundsGo(u64, const GuestRegisterSnapshot*) {
    std::vector<u64> events;
    {
        std::scoped_lock lock{sounds_mutex};
        events = on_the_step.LetGo(NowUs());
    }
    letting_go = true;
    for (const u64 event : events) {
        // Not one that the game stopped meanwhile, or whose memory it uses for something else.
        if (Plays(event) && (ReadValue<u32>(event, SoundStateOffset) & SoundHeld) != 0) {
            reinterpret_cast<s32 PS4_SYSV_ABI (*)(u64, bool)>(sound_hold)(event, false);
        }
    }
    letting_go = false;
}

} // namespace

namespace Coop {

void InstallSoundSteps(u64 base, u64 image_size) {
    const char* setting = std::getenv("BB_SOUND_STEPS"); // 0: an update a frame, as the game asks
    if (setting != nullptr && *setting == '0') {
        LOG_INFO(Debug, "Bloodborne sounds step once a frame (BB_SOUND_STEPS=0)");
        return;
    }
    if (SoundUpdateOffset + SoundUpdate.size() > image_size ||
        !InstallCoopHook(reinterpret_cast<void*>(base + SoundUpdateOffset), SoundUpdate, 0,
                         SkipSoundUpdate)) {
        LOG_ERROR(Debug, "Bloodborne sound update hook unavailable; layered sounds are hollow "
                         "above 30 FPS");
        coop_features.Skipped("sound steps", SiteFailure(base, image_size, SoundUpdateOffset));
        return;
    }
    coop_features.On("sound steps");
    InstallSoundsOnTheStep(base, image_size);
}

void InstallSoundsOnTheStep(u64 base, u64 image_size) {
    const char* setting = std::getenv("BB_SOUNDS_ON_STEP"); // 0: heard as soon as the game says so
    if (setting != nullptr && *setting == '0') {
        LOG_INFO(Debug, "Bloodborne sounds are heard at once (BB_SOUNDS_ON_STEP=0)");
        return;
    }
    // The round's end first: without it nothing would let a waiting sound go.
    const auto hook = [&]<size_t Size>(u64 offset, const std::array<u8, Size>& bytes, auto to) {
        const bool done = offset + bytes.size() <= image_size &&
                          InstallCoopHook(reinterpret_cast<void*>(base + offset), bytes, 0, to);
        if (!done) {
            LOG_ERROR(Debug, "Bloodborne sound hook at {:#x} unavailable; sounds started together "
                             "may be hollow above 30 FPS", offset);
            coop_features.Skipped("sounds on the step", SiteFailure(base, image_size, offset));
        }
        return done;
    };
    if (hook(SoundRoundEndOffset, SoundRoundEnd, GuestCodeHook{LetSoundsGo}) &&
        hook(SoundHoldOffset, SoundHold, GuestFunctionOverride{HoldToTheStep})) {
        sound_hold = base + SoundHoldOffset;
        coop_features.On("sounds on the step");
    }
}

void InstallSoundLog(u64 base, u64 image_size) {
    if (SoundStartOffset + SoundStart.size() > image_size ||
        !std::ranges::equal(
            SoundInfo,
            std::span{reinterpret_cast<const u8*>(base + SoundInfoOffset), SoundInfo.size()})) {
        coop_features.Skipped("sound log", SiteFailure(base, image_size, SoundInfoOffset));
        return;
    }
    sound_info = base + SoundInfoOffset;
    sound_type = base + SoundTypeOffset;
    if (const char* setting = std::getenv("BB_MENU_SOUND_ONCE"); // 0: as the game starts them
        (setting == nullptr || *setting != '0') &&
        SoundMuteOffset + SoundMute.size() <= image_size &&
        std::ranges::equal(SoundMute, std::span{reinterpret_cast<const u8*>(base + SoundMuteOffset),
                                                SoundMute.size()})) {
        sound_mute = base + SoundMuteOffset;
    }
    if (const char* setting = std::getenv("BB_CONTACT_SOUND_ONCE"); // 0: as the game starts them
        setting != nullptr && *setting == '0') {
        contact_sounds_once = false;
    }
    if (!InstallCoopHook(reinterpret_cast<void*>(base + SoundStartOffset), SoundStart, 0,
                         NoteSoundStart)) {
        LOG_ERROR(Debug, "Bloodborne sound hook unavailable; a bug report lists no sounds");
        coop_features.Skipped("sound log", SiteFailure(base, image_size, SoundStartOffset));
        return;
    }
    coop_features.On("sound log");
}

std::string StartedSounds(s64 now_ms) {
    std::vector<StartedSound> newest;
    {
        std::unique_lock lock{sounds_mutex, std::defer_lock};
        for (int tries = 0; !lock.try_lock(); ++tries) {
            if (tries == 50) {
                return "no answer\n"; // a stuck thread holds it
            }
            std::this_thread::sleep_for(std::chrono::milliseconds{10});
        }
        newest.assign(sounds.begin(), sounds.end());
    }
    return DescribeStartedSounds(newest, now_ms);
}

} // namespace Coop

} // namespace Core::Bloodborne
