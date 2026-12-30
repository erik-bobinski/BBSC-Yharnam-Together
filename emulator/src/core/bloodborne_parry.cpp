// SPDX-FileCopyrightText: Copyright 2026 shadPS4 Emulator Project
// SPDX-License-Identifier: GPL-2.0-or-later

#include <array>
#include <atomic>
#include <cstdlib>

#include "common/logging/log.h"
#include "core/bloodborne_parry.h"
#include "core/bloodborne_re_internal.h"
#include "core/cpu_patches.h"

namespace Core::Bloodborne {

namespace {

// An effect from another member put on a character: rdi = it, esi = the effect, edx = when it was
// sent (the session's milliseconds).
constexpr u64 EffectArrivedOffset = 0x018C68B0;
constexpr std::array<u8, 10> EffectArrivedPrologue{0x55, 0x48, 0x89, 0xE5, 0x41,
                                                   0x57, 0x41, 0x56, 0x53, 0x50};
// The add-effect virtual (0x018C6DB0), the effect given here, before it goes to the others:
// mov rdi, r15 (the character); mov esi, r14d (the effect).
constexpr u64 EffectSentOffset = 0x018C6FCC;
constexpr std::array<u8, 6> EffectSentSite{0x4C, 0x89, 0xFF, 0x44, 0x89, 0xF6};
constexpr u64 SendEffectOffset = 0x018C7080; // (character, effect), to every member

constexpr u64 ClockStart = 0x318, ClockSince = 0x31C; // of a character: the session's time now
constexpr u64 EnemyIndex = 0x90;                      // -1: a player
constexpr u64 Control = 0x60, OwnControl = 0x3B8;     // the controller in use, the AI's
constexpr u64 Modules = 0x3B0, ActionModule = 0x08;
constexpr u64 HitThisFrame = 0x1AC; // of the action module: what the script asks for
constexpr u8 TookDamage = 1 << 2;

bool IsEnemy(u64 character) {
    return character >= 0x10000 && ReadValue<s32>(character, EnemyIndex) != -1;
}

// Whether this game runs the enemy: its own AI has it, not the network.
bool RunsEnemy(u64 enemy) {
    const u64 own = ReadValue<u64>(enemy, OwnControl);
    return own >= 0x10000 && ReadValue<u64>(enemy, Control) == own;
}

void PS4_SYSV_ABI NoteEffectArrived(u64, GuestRegisterSnapshot* registers) {
    const u64 character = registers->rdi;
    const s32 effect = static_cast<s32>(registers->rsi);
    if (character < 0x10000 ||
        (effect != ParryWindowEffect && effect != GunHitEffect && effect != ChargedHitEffect)) {
        return;
    }
    const u32 sent = static_cast<u32>(registers->rdx);
    const u32 now = ReadValue<u32>(character, ClockStart) + ReadValue<u32>(character, ClockSince);
    registers->rdx = EffectSentAt(effect, sent, now);
    if (!IsEnemy(character)) {
        return;
    }
    const bool parry =
        MakesParry(effect, RunsEnemy(character), HasPlayerEffect(character, ParryWindowEffect),
                   HasPlayerEffect(character, GunHitEffect));
    if (parry) {
        const u64 modules = ReadValue<u64>(character, Modules);
        const u64 action = modules >= 0x10000 ? ReadValue<u64>(modules, ActionModule) : 0;
        if (action >= 0x10000) {
            WriteValue(action, HitThisFrame,
                       static_cast<u8>(ReadValue<u8>(action, HitThisFrame) | TookDamage));
        }
    }
    static std::atomic<u32> logged{};
    if (effect != ParryWindowEffect && logged.fetch_add(1) < 500) {
        LOG_INFO(Debug,
                 "Bloodborne party: effect {} from another member on {:#x}, {} ms on its way{}",
                 effect, ReadValue<u32>(character, 0x08), static_cast<s32>(now - sent),
                 parry ? ": parried" : "");
    }
}

void PS4_SYSV_ABI NoteEffectSent(u64, const GuestRegisterSnapshot* registers) {
    const u64 character = registers->r15;
    const s32 effect = static_cast<s32>(registers->r14);
    if (effect != GunHitEffect || !IsEnemy(character) ||
        !TellsWindow(effect, RunsEnemy(character), HasPlayerEffect(character, ParryWindowEffect))) {
        return;
    }
    using SendEffect = void PS4_SYSV_ABI (*)(u64 character, s32 effect);
    reinterpret_cast<SendEffect>(image_base + SendEffectOffset)(character, ParryWindowEffect);
}

} // namespace

namespace Coop {

void InstallParry(u64 base, u64 image_size) {
    const char* setting = std::getenv("BB_COOP_PARRY"); // 0: as the game has it
    if (!party_controller || (setting != nullptr && *setting == '0')) {
        return;
    }
    if (SendEffectOffset + 0x100 > image_size ||
        !InstallCoopHook(reinterpret_cast<void*>(base + EffectArrivedOffset), EffectArrivedPrologue,
                         0, NoteEffectArrived) ||
        !InstallCoopHook(reinterpret_cast<void*>(base + EffectSentOffset), EffectSentSite, 0,
                         NoteEffectSent)) {
        LOG_ERROR(Debug, "Bloodborne parry hooks unavailable; a gun parry on an enemy that another "
                         "member's game runs may do nothing");
        coop_features.Skipped("parry", SiteFailure(base, image_size, EffectArrivedOffset));
        return;
    }
    coop_features.On("parry");
}

} // namespace Coop

} // namespace Core::Bloodborne
