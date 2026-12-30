// SPDX-FileCopyrightText: Copyright 2026 shadPS4 Emulator Project
// SPDX-License-Identifier: GPL-2.0-or-later

#include <array>
#include <atomic>
#include <cstdlib>
#include <unordered_map>

#include "common/logging/log.h"
#include "core/bloodborne_re_internal.h"
#include "core/bloodborne_story_pose.h"
#include "core/cpu_patches.h"

namespace Core::Bloodborne {

namespace {

// AnimationPlayOffset(entity, animation, -, flag): its start. It only notes the request down.
constexpr std::array<u8, 10> AnimationPlayStart{0x55, 0x48, 0x89, 0xE5, 0x41,
                                                0x57, 0x41, 0x56, 0x41, 0x55};
// (entity, -, where to put its index or null): the character of that entity, or null.
constexpr u64 CharacterOfEntityOffset = 0x013C97A0;
constexpr s32 PlayerEntity = 10000; // and up: the players
constexpr u32 MostLines = 400;
// What a body plays (its modules' +0x18): ten entries of {animation, -, time, length}, the newest
// one's number at +0xC4.
constexpr u64 Modules = 0x3B0, Played = 0x18, PlayedEntries = 0x20, NewestEntry = 0xC4;
constexpr s32 PlayedCount = 10;

struct Watch {
    StoryPose pose;
    s32 animation = 0;
    u64 flag = 0;
};
// The game's thread only.
std::unordered_map<s32, Watch> watched; // by entity
bool asking_again = false;

u64 ReadGuest(u64 address, size_t size) {
    if (address < 0x10000 || !HasMemoryAccess(address, size, MemoryProt::CpuRead)) {
        return 0;
    }
    return size == 1 ? ReadValue<u8>(address, 0) : ReadValue<u64>(address, 0);
}

u64 CharacterOfEntity(s32 entity) {
    return reinterpret_cast<u64 PS4_SYSV_ABI (*)(s32, u64, s32*)>(
        image_base + CharacterOfEntityOffset)(entity, 0, nullptr);
}

void PS4_SYSV_ABI NoteStoryAnimation(u64, const GuestRegisterSnapshot* registers) {
    static std::atomic<u32> lines{};
    const s32 entity = static_cast<s32>(registers->rdi);
    if (asking_again || entity <= 0 || (entity >= PlayerEntity && entity < PlayerEntity + 100)) {
        return;
    }
    const u64 character = CharacterOfEntity(entity);
    if (character < 0x10000) {
        return; // an object's
    }
    const s32 animation = static_cast<s32>(registers->rsi);
    watched[entity] = Watch{StoryPose{animation, SteadyMilliseconds()}, animation, registers->rcx};
    if (lines.fetch_add(1, std::memory_order_relaxed) < MostLines) {
        LOG_INFO(Debug, "Bloodborne story: {} ({:#x}) is to play {}{}", entity,
                 ReadValue<u32>(character, 0x08), animation,
                 TakesAnimationRequest(character, ReadGuest) ? ""
                                                             : ", LOST: its body is not built yet");
    }
}

} // namespace

namespace Coop {

void KeepStoryPoses() {
    if (watched.empty()) {
        return;
    }
    const s64 now_ms = SteadyMilliseconds();
    std::erase_if(watched, [&](const auto& entry) { return !entry.second.pose.Watched(now_ms); });
    if (!InPartySession()) {
        return;
    }
    for (auto& [entity, watch] : watched) {
        const u64 character = CharacterOfEntity(entity);
        const u64 modules = character >= 0x10000 ? ReadValue<u64>(character, Modules) : 0;
        const u64 played = modules >= 0x10000 ? ReadValue<u64>(modules, Played) : 0;
        if (played < 0x10000 || !HasMemoryAccess(played, NewestEntry + 4, MemoryProt::CpuRead)) {
            continue;
        }
        const s32 newest = ReadValue<s32>(played, NewestEntry);
        if (newest < 0 || newest >= PlayedCount) {
            continue;
        }
        const u64 entry = PlayedEntries + static_cast<u64>(newest) * 0x10;
        if (!watch.pose.Tick(ReadValue<s32>(played, entry), ReadValue<float>(played, entry + 0x0C),
                             now_ms)) {
            continue;
        }
        asking_again = true;
        reinterpret_cast<void PS4_SYSV_ABI (*)(s32, s32, u64, u64)>(
            image_base + AnimationPlayOffset)(entity, watch.animation, 0, watch.flag);
        asking_again = false;
        LOG_INFO(Debug, "Bloodborne story: {} ({:#x}) stood up again from {}: asked once more",
                 entity, ReadValue<u32>(character, 0x08), watch.animation);
    }
}

void InstallStoryPoses(u64 base, u64 image_size) {
    const char* setting = std::getenv("BB_COOP_STORY_POSES"); // 0: as the game has it
    if (!party_controller || (setting != nullptr && *setting == '0')) {
        return;
    }
    if (AnimationPlayOffset + AnimationPlayStart.size() > image_size ||
        !InstallCoopHook(reinterpret_cast<void*>(base + AnimationPlayOffset), AnimationPlayStart, 0,
                         NoteStoryAnimation)) {
        LOG_ERROR(Debug,
                  "Bloodborne story pose hook unavailable; a dead character may stand in one "
                  "member's game");
        coop_features.Skipped("story poses", SiteFailure(base, image_size, AnimationPlayOffset));
        return;
    }
    coop_features.On("story poses");
}

} // namespace Coop

} // namespace Core::Bloodborne
