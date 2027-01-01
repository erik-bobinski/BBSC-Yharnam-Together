// SPDX-FileCopyrightText: Copyright 2026 shadPS4 Emulator Project
// SPDX-License-Identifier: GPL-2.0-or-later

#include <array>
#include <cstdlib>
#include <mutex>

#include "common/logging/log.h"
#include "core/bloodborne_copy_steps.h"
#include "core/bloodborne_party.h"
#include "core/bloodborne_patch_sites.h"
#include "core/bloodborne_re_internal.h"
#include "core/cpu_patches.h"

namespace Core::Bloodborne {

namespace {

// In the function that notes a character's ground (0x018BECF0; r15 the character). A player: is it
// on a ladder? mov rax, [rax + 0x58]; mov rax, [rax + 0x28] (rax: its modules), then whether what
// that points to is there and 1.
constexpr u64 OnLadderOffset = 0x018BEF83;
constexpr std::array<u8, 8> OnLadderSite{0x48, 0x8B, 0x40, 0x58, 0x48, 0x8B, 0x40, 0x28};
// No ladder: is it on the ground? cmp byte [rcx + 0x212], 0 (rcx: its physics, not used after).
constexpr u64 OnGroundOffset = 0x018BF236;
constexpr std::array<u8, 7> OnGroundSite{0x80, 0xB9, 0x12, 0x02, 0x00, 0x00, 0x00};
constexpr u64 Physics = 0x68;            // of the modules
constexpr size_t SomethingBelow = 0x321; // of the physics: this frame it found ground

// What the two checks read of one that is on a ladder, and of one in the air.
alignas(16) constinit u32 on_ladder = 1;
alignas(16) constinit std::array<u64, 0x60 / 8> ladder_action{};
alignas(16) constinit std::array<u64, 0x60 / 8> ladder_modules{};
alignas(16) constinit std::array<u8, 0x220> in_the_air{};

struct Copy {
    u64 character = 0;
    s64 nothing_since = 0;
    s64 seen = 0;
};
std::mutex copies_mutex;
std::array<Copy, 16> copies{};
// The character the first check found off the ground, for the second one in the same call.
thread_local u64 off_the_ground = 0;

// For how long a copy has had nothing under its feet, -1 when it stands on something.
s64 NothingBelowFor(u64 character, bool something) {
    const s64 now = SteadyMilliseconds();
    std::scoped_lock lock{copies_mutex};
    Copy* copy = &copies.front();
    for (Copy& entry : copies) {
        if (entry.character == character) {
            copy = &entry;
            break;
        }
        if (entry.seen < copy->seen) {
            copy = &entry; // the one not seen for the longest makes room
        }
    }
    if (something) {
        if (copy->character == character) {
            *copy = {};
        }
        return -1;
    }
    if (copy->character != character) {
        *copy = {character, now, now};
    }
    copy->seen = now;
    return now - copy->nothing_since;
}

void PS4_SYSV_ABI LookForLadder(u64, GuestRegisterSnapshot* registers) {
    off_the_ground = 0;
    const u64 character = registers->r15;
    if (character == GetLocalPlayer()) {
        return;
    }
    const u64 physics = ReadValue<u64>(registers->rax, Physics);
    if (physics < 0x10000 ||
        !CopyOffTheGround(
            NothingBelowFor(character, ReadValue<u8>(physics, SomethingBelow) != 0))) {
        return;
    }
    off_the_ground = character;
    registers->rax = reinterpret_cast<u64>(ladder_modules.data());
}

void PS4_SYSV_ABI LetItBeInTheAir(u64, GuestRegisterSnapshot* registers) {
    if (off_the_ground != 0 && off_the_ground == registers->r15) {
        registers->rcx = reinterpret_cast<u64>(in_the_air.data());
    }
}

} // namespace

namespace Coop {

void InstallCopySteps(u64 base, u64 image_size) {
    const char* setting = std::getenv("BB_COPY_STEPS"); // 0: as the game has it
    if (!party_controller || (setting != nullptr && *setting == '0')) {
        return;
    }
    ladder_modules[0x58 / 8] = reinterpret_cast<u64>(ladder_action.data());
    ladder_action[0x28 / 8] = reinterpret_cast<u64>(&on_ladder);
    const CoopSite* site = FirstMismatchedCoopSite(
        {reinterpret_cast<const u8*>(base), static_cast<size_t>(image_size)}, "copy steps");
    // The second only acts on what the first found, so it goes in first.
    if (site != nullptr ||
        !InstallCoopHook(reinterpret_cast<void*>(base + OnGroundOffset), OnGroundSite, 0,
                         LetItBeInTheAir) ||
        !InstallCoopHook(reinterpret_cast<void*>(base + OnLadderOffset), OnLadderSite, 0,
                         LookForLadder)) {
        LOG_ERROR(Debug, "Bloodborne copy step hooks unavailable; a teammate's steps keep the "
                         "sound of the last ground on a ladder and in a fall");
        coop_features.Skipped(
            "copy steps",
            SiteFailure(base, image_size, site != nullptr ? site->offset : OnLadderOffset));
        return;
    }
    coop_features.On("copy steps");
}

} // namespace Coop

} // namespace Core::Bloodborne
