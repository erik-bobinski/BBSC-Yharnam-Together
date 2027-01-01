// SPDX-FileCopyrightText: Copyright 2026 shadPS4 Emulator Project
// SPDX-License-Identifier: GPL-2.0-or-later

#include <array>
#include <cstdlib>

#include "common/logging/log.h"
#include "core/bloodborne_re_internal.h"
#include "core/bloodborne_steady_wind.h"
#include "core/cpu_patches.h"

namespace Core::Bloodborne {

namespace {

// In the function that makes an object's lights and wind for the frame (0x02313870), before it
// multiplies the wind's two parts by the frame's length: vmovdqa xmm9, [rbp - 0x190]. Nothing after
// it reads either part again.
constexpr u64 WindOffset = 0x02314A3E;
constexpr std::array<u8, 8> WindSite{0xC5, 0x79, 0x6F, 0x8D, 0x70, 0xFE, 0xFF, 0xFF};
constexpr u64 FrameSeconds = 0x170, Speed = 0x1B0, Gust = 0x190; // under rbp

void PS4_SYSV_ABI KeepWindSteady(u64, const GuestRegisterSnapshot* registers) {
    const u64 frame = registers->rbp;
    const float factor = SteadyWind(ReadValue<float>(frame - FrameSeconds, 0));
    if (factor == 1.0f) {
        return;
    }
    for (const u64 part : {Speed, Speed - 4, Speed - 8, Gust}) {
        WriteValue(frame - part, 0, ReadValue<float>(frame - part, 0) * factor);
    }
}

} // namespace

namespace Coop {

void InstallSteadyWind(u64 base, u64 image_size) {
    const char* setting = std::getenv("BB_STEADY_WIND"); // 0: as the game has it
    if (setting != nullptr && *setting == '0') {
        LOG_INFO(Debug, "Bloodborne wind as the game has it (BB_STEADY_WIND=0)");
        return;
    }
    if (WindOffset + WindSite.size() > image_size ||
        !InstallCoopHook(reinterpret_cast<void*>(base + WindOffset), WindSite, 0,
                         KeepWindSteady)) {
        LOG_ERROR(Debug, "Bloodborne wind hook unavailable; plants tremble above 30 FPS");
        coop_features.Skipped("steady wind", SiteFailure(base, image_size, WindOffset));
        return;
    }
    coop_features.On("steady wind");
}

} // namespace Coop

} // namespace Core::Bloodborne
