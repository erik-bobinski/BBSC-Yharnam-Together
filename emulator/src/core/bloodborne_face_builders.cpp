// SPDX-FileCopyrightText: Copyright 2026 shadPS4 Emulator Project
// SPDX-License-Identifier: GPL-2.0-or-later

#include <array>
#include <cstdlib>

#include "common/logging/log.h"
#include "core/bloodborne_face_builders.h"
#include "core/bloodborne_patch_sites.h"
#include "core/bloodborne_re_internal.h"
#include "core/cpu_patches.h"

namespace Core::Bloodborne {

namespace {

// In FaceGenMan's thread (0x0184BA80, r12 the manager), around each loop that moves the waiting
// builders into the list: after the waiting list's lock is taken, before it is let go.
constexpr u64 ShapesMoveOffset = 0x0184BB3E, ShapesMovedOffset = 0x0184BBCE;
constexpr u64 TexturesMoveOffset = 0x0184BC51, TexturesMovedOffset = 0x0184BCCB;
constexpr std::array<u8, 8> ShapesMoveSite{0x49, 0x8B, 0xB4, 0x24, 0x90, 0x00, 0x00, 0x00};
constexpr std::array<u8, 5> TexturesMoveSite{0x49, 0x8B, 0x74, 0x24, 0x70};
constexpr std::array<u8, 7> MovedSite{0x48, 0x8B, 0x7D, 0xD0, 0x48, 0x8B, 0x07};
// The locks of the lists the thread builds from (the game's mutex object, its pthread mutex at +8).
constexpr u64 ShapesLock = 0x120, TexturesLock = 0x108;
constexpr u64 LockOffset = 0x0207EE90;   // the object
constexpr u64 UnlockOffset = 0x02BBFF08; // scePthreadMutexUnlock's stub, the pthread mutex

using MutexCall = s32 PS4_SYSV_ABI (*)(u64);

template <u64 Lock>
void PS4_SYSV_ABI HoldListToo(u64, const GuestRegisterSnapshot* registers) {
    reinterpret_cast<MutexCall>(image_base + LockOffset)(registers->r12 + Lock);
}

template <u64 Lock>
void PS4_SYSV_ABI LetListGo(u64, const GuestRegisterSnapshot* registers) {
    reinterpret_cast<MutexCall>(image_base + UnlockOffset)(registers->r12 + Lock + 8);
}

} // namespace

namespace Coop {

void InstallFaceBuilders(u64 base, u64 image_size) {
    const char* setting = std::getenv("BB_FACE_BUILDERS"); // 0: as the game has it
    if (setting != nullptr && *setting == '0') {
        LOG_INFO(Debug, "Bloodborne face builders as the game has them (BB_FACE_BUILDERS=0)");
        return;
    }
    // All four or none: a lock taken must be let go.
    if (const CoopSite* site = FirstMismatchedCoopSite(
            {reinterpret_cast<const u8*>(base), static_cast<size_t>(image_size)},
            "face builders")) {
        LOG_ERROR(Debug, "Bloodborne face builder code differs at {:#x}; the character creator can "
                         "stop showing changes",
                  site->offset);
        coop_features.Skipped("face builders", SiteFailure(base, image_size, site->offset));
        return;
    }
    const auto hook = [base](u64 offset, auto& site, auto function) {
        return InstallCoopHook(reinterpret_cast<void*>(base + offset), site, 0, function);
    };
    if (!hook(ShapesMovedOffset, MovedSite, LetListGo<ShapesLock>) ||
        !hook(TexturesMovedOffset, MovedSite, LetListGo<TexturesLock>) ||
        !hook(ShapesMoveOffset, ShapesMoveSite, HoldListToo<ShapesLock>) ||
        !hook(TexturesMoveOffset, TexturesMoveSite, HoldListToo<TexturesLock>)) {
        LOG_ERROR(Debug, "Bloodborne face builder hooks unavailable; the character creator can "
                         "stop showing changes");
        coop_features.Skipped("face builders", "a hook did not go in");
        return;
    }
    coop_features.On("face builders");
}

} // namespace Coop

} // namespace Core::Bloodborne
