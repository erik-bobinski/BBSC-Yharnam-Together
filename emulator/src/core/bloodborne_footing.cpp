// SPDX-FileCopyrightText: Copyright 2026 shadPS4 Emulator Project
// SPDX-License-Identifier: GPL-2.0-or-later

#include <array>
#include <atomic>
#include <cstdlib>
#include <mutex>

#include "common/logging/log.h"
#include "core/bloodborne_footing.h"
#include "core/bloodborne_re_internal.h"
#include "core/cpu_patches.h"

namespace Core::Bloodborne {

namespace {

// A character's control changes from the network to this game's AI (rbx: it; rdi: the AI's
// controller, just put in): mov rax, [rdi]; mov rax, [rax + 0x38].
constexpr u64 CameToThisGameOffset = 0x018E6608;
constexpr std::array<u8, 7> CameToThisGameSite{0x48, 0x8B, 0x07, 0x48, 0x8B, 0x40, 0x38};
// The script's "is it falling" (environment 19), asked of one that is not on the ground (rcx: its
// physics): cmp byte [rcx + 0x238], 0, whether it goes where it is sent. Then: no fall while the
// time in the air (+0x2F4) is under a second. rcx is not used after that.
constexpr u64 IsFallingOffset = 0x01A156C4;
constexpr std::array<u8, 7> IsFallingSite{0x80, 0xB9, 0x38, 0x02, 0x00, 0x00, 0x00};
constexpr u64 Modules = 0x3B0, Physics = 0x68;
constexpr u64 Owner = 0x08; // of the physics: its character
constexpr size_t GoesWhereSent = 0x238, SecondsInAir = 0x2F4;

// What the check reads of one that has its footing.
alignas(16) constinit std::array<u8, 0x300> on_its_feet = [] {
    std::array<u8, 0x300> physics{};
    physics[GoesWhereSent] = 1;
    return physics;
}();

struct Came {
    u64 physics = 0;
    s64 at_ms = 0;
};
std::mutex came_mutex;
std::array<Came, 64> came{}; // the last ones, the oldest replaced
size_t came_next = 0;

void PS4_SYSV_ABI NoteCameToThisGame(u64, const GuestRegisterSnapshot* registers) {
    const u64 modules = ReadValue<u64>(registers->rbx, Modules);
    const u64 physics = modules >= 0x10000 ? ReadValue<u64>(modules, Physics) : 0;
    if (physics < 0x10000) {
        return;
    }
    std::scoped_lock lock{came_mutex};
    came[came_next++ % came.size()] = Came{physics, SteadyMilliseconds()};
}

void PS4_SYSV_ABI KeepFooting(u64, GuestRegisterSnapshot* registers) {
    const u64 physics = registers->rcx;
    if (ReadValue<u8>(physics, GoesWhereSent) != 0) {
        return;
    }
    s64 at_ms = -1;
    {
        std::scoped_lock lock{came_mutex};
        for (const Came& entry : came) {
            if (entry.physics == physics) {
                at_ms = std::max(at_ms, entry.at_ms);
            }
        }
    }
    const s64 since = at_ms < 0 ? -1 : SteadyMilliseconds() - at_ms;
    const float in_air = ReadValue<float>(physics, SecondsInAir);
    if (!KeepsFooting(since, in_air)) {
        return;
    }
    registers->rcx = reinterpret_cast<u64>(on_its_feet.data());
    static std::atomic<u32> logged{};
    if (logged.fetch_add(1, std::memory_order_relaxed) < 200) {
        const u64 character = ReadValue<u64>(physics, Owner);
        LOG_INFO(Debug,
                 "Bloodborne enemy {:#x} keeps its footing {} ms after it came to this game "
                 "({:.3f} s in the air)",
                 character >= 0x10000 ? ReadValue<u32>(character, 0x08) : 0, since, in_air);
    }
}

} // namespace

namespace Coop {

void InstallFooting(u64 base, u64 image_size) {
    const char* setting = std::getenv("BB_COOP_FOOTING"); // 0: as the game has it
    if (!party_controller || (setting != nullptr && *setting == '0')) {
        return;
    }
    if (IsFallingOffset + IsFallingSite.size() > image_size ||
        !InstallCoopHook(reinterpret_cast<void*>(base + CameToThisGameOffset), CameToThisGameSite,
                         0, NoteCameToThisGame) ||
        !InstallCoopHook(reinterpret_cast<void*>(base + IsFallingOffset), IsFallingSite, 0,
                         KeepFooting)) {
        LOG_ERROR(Debug, "Bloodborne footing hooks unavailable; an enemy may fall in place when it "
                         "changes from one member's game to another's");
        coop_features.Skipped("footing", SiteFailure(base, image_size, IsFallingOffset));
        return;
    }
    coop_features.On("footing");
}

} // namespace Coop

} // namespace Core::Bloodborne
