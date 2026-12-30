// SPDX-FileCopyrightText: Copyright 2026 shadPS4 Emulator Project
// SPDX-License-Identifier: GPL-2.0-or-later

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdlib>
#include <optional>

#include "common/logging/log.h"
#include "core/bloodborne_re_internal.h"
#include "core/bloodborne_step_up.h"
#include "core/cpu_patches.h"

namespace Core::Bloodborne {

namespace {

// In a character's move for the frame (r13: its physics), the ground below found, before it is set
// down there: mov rax, [r13 + 0x218]; mov rax, [rax + 0x38].
constexpr u64 StepUpOffset = 0x01A4C4ED;
constexpr std::array<u8, 11> StepUpSite{0x49, 0x8B, 0x85, 0x18, 0x02, 0x00,
                                        0x00, 0x48, 0x8B, 0x40, 0x38};
constexpr u64 MovedTo = 0x9E0, FrameSeconds = 0x988;  // below rbp
constexpr size_t Height = 0x1E4;                      // at the frame's start
constexpr size_t SetDown = 0x274, SetDownToo = 0x2E4; // added to the height, 0 or less
constexpr size_t Lift = 0x294, Body = 0x218, BodyProxy = 0x38;
constexpr size_t ProxyMoved = 0xB4; // up or down, by its own speed

// The controllers of characters another member's game moves, and where each keeps the height that
// game sent last.
constexpr size_t Owner = 0x08, Control = 0x60; // of the physics, of its character
constexpr u64 EnemyCopyControl = 0x05370070, HunterCopyControl = 0x05370250; // vtables
constexpr size_t EnemyHeightSent = 0xC4, HunterHeightSent = 0xE4;

std::optional<float> HeightSent(u64 physics) {
    const u64 character = ReadValue<u64>(physics, Owner);
    const u64 control = character >= 0x10000 ? ReadValue<u64>(character, Control) : 0;
    const u64 kind = control >= 0x10000 ? ReadValue<u64>(control, 0) - image_base : 0;
    if (kind == EnemyCopyControl) {
        return ReadValue<float>(control, EnemyHeightSent);
    }
    if (kind == HunterCopyControl) {
        return ReadValue<float>(control, HunterHeightSent);
    }
    return std::nullopt;
}

void PS4_SYSV_ABI KeepStep(u64, const GuestRegisterSnapshot* registers) {
    const u64 physics = registers->r13;
    const u64 body = ReadValue<u64>(physics, Body);
    const u64 proxy = body >= 0x10000 ? ReadValue<u64>(body, BodyProxy) : 0;
    if (proxy < 0x10000) {
        return;
    }
    const float seconds = ReadValue<float>(registers->rbp - FrameSeconds, 0);
    const float moved_to = ReadValue<float>(registers->rbp - MovedTo, sizeof(float));
    const float set_down = ReadValue<float>(physics, SetDown);
    // A ceiling may have left less of the lift.
    const float lifted = std::clamp(moved_to - ReadValue<float>(physics, Height) -
                                        ReadValue<float>(proxy, ProxyMoved),
                                    0.0f, ReadValue<float>(physics, Lift));
    const float kept = lifted + set_down + ReadValue<float>(physics, SetDownToo);
    if (!std::isfinite(kept)) {
        return;
    }
    if (kept <= HighestStep) {
        return;
    }
    static const bool copies_too = [] {
        const char* setting = std::getenv("BB_COPY_STEP_UP"); // 0: lifted like any other
        return setting == nullptr || *setting != '0';
    }();
    const auto sent = copies_too ? HeightSent(physics) : std::nullopt;
    const float now = sent && std::isfinite(*sent)
                          ? CopyStepKept(kept, *sent - ReadValue<float>(physics, Height), seconds)
                          : StepKept(kept, seconds);
    if (now != kept) {
        WriteValue(physics, SetDown, set_down + now - kept);
    }
}

} // namespace

namespace Coop {

void InstallStepUp(u64 base, u64 image_size) {
    const char* setting = std::getenv("BB_STEP_UP"); // 0: as the game lifts them
    if (setting != nullptr && *setting == '0') {
        LOG_INFO(Debug, "Bloodborne characters are lifted as the game has it (BB_STEP_UP=0)");
        return;
    }
    if (StepUpOffset + StepUpSite.size() > image_size ||
        !InstallCoopHook(reinterpret_cast<void*>(base + StepUpOffset), StepUpSite, 0, KeepStep)) {
        LOG_ERROR(Debug, "Bloodborne step up hook unavailable; a body stuck in a wall is thrown up "
                         "above 30 FPS");
        coop_features.Skipped("step up", SiteFailure(base, image_size, StepUpOffset));
        return;
    }
    coop_features.On("step up");
}

} // namespace Coop

} // namespace Core::Bloodborne
