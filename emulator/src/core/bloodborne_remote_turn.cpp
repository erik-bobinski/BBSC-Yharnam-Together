// SPDX-FileCopyrightText: Copyright 2026 shadPS4 Emulator Project
// SPDX-License-Identifier: GPL-2.0-or-later

#include <array>
#include <cmath>
#include <cstdlib>

#include "common/logging/log.h"
#include "core/bloodborne_re_internal.h"
#include "core/bloodborne_remote_turn.h"
#include "core/cpu_patches.h"

namespace Core::Bloodborne {

namespace {

// In the update of another hunter's network controller (0x015247F0, r12), before it takes its turn
// for this frame: lea rax, [r12 + 0x110]. r14 holds where its character is.
constexpr u64 RemoteTurnOffset = 0x01525552;
constexpr std::array<u8, 8> RemoteTurnSite{0x49, 0x8D, 0x84, 0x24, 0x10, 0x01, 0x00, 0x00};
constexpr size_t HeadingSent = 0xF0, TurnAFrame = 0x110; // the controller's: x, y, z
constexpr size_t Heading = 0x1D0;                        // the transform's

void PS4_SYSV_ABI KeepRemoteTurn(u64, const GuestRegisterSnapshot* registers) {
    const u64 controller = registers->r12;
    const u64 modules = ReadValue<u64>(ReadValue<u64>(registers->r14, 0), 0x3B0);
    const u64 transform = modules >= 0x10000 ? ReadValue<u64>(modules, 0x68) : 0;
    if (transform < 0x10000 || !HasMemoryAccess(transform, Heading + 12, MemoryProt::CpuRead) ||
        !HasMemoryAccess(controller, TurnAFrame + 12, MemoryProt::CpuWrite)) {
        return;
    }
    for (size_t axis = 0; axis < 12; axis += 4) {
        const float turn = ReadValue<float>(controller, TurnAFrame + axis);
        const float left = ReadValue<float>(controller, HeadingSent + axis) -
                           ReadValue<float>(transform, Heading + axis);
        if (turn == 0.0f || !std::isfinite(turn) || !std::isfinite(left)) {
            continue;
        }
        if (const float kept = RemoteTurn(turn, left); kept != turn) {
            WriteValue(controller, TurnAFrame + axis, kept);
        }
    }
}

} // namespace

namespace Coop {

void InstallRemoteTurn(u64 base, u64 image_size) {
    const char* setting = std::getenv("BB_REMOTE_TURN"); // 0: as the game turns them
    if (setting != nullptr && *setting == '0') {
        LOG_INFO(Debug, "Bloodborne other hunters turn as the game has it (BB_REMOTE_TURN=0)");
        return;
    }
    if (RemoteTurnOffset + RemoteTurnSite.size() > image_size ||
        !InstallCoopHook(reinterpret_cast<void*>(base + RemoteTurnOffset), RemoteTurnSite, 0,
                         KeepRemoteTurn)) {
        LOG_ERROR(Debug, "Bloodborne remote turn hook unavailable; other hunters spin on ladders "
                         "above 30 FPS");
        coop_features.Skipped("remote turn", SiteFailure(base, image_size, RemoteTurnOffset));
        return;
    }
    coop_features.On("remote turn");
}

} // namespace Coop

} // namespace Core::Bloodborne
