// SPDX-FileCopyrightText: Copyright 2026 shadPS4 Emulator Project
// SPDX-License-Identifier: GPL-2.0-or-later

#include <gtest/gtest.h>

#include "core/bloodborne_steady_wind.h"

namespace Core::Bloodborne {
namespace {

// The game multiplies the wind's speed by the frame's length: with the factor in the speed the
// product is a PS4 frame's, however long this one took.
TEST(BloodborneSteadyWind, AnyFrameHasAPs4FramesWind) {
    constexpr float speed = 36.67f;
    for (const float seconds : {1.0f / 30.0f, 1.0f / 60.0f, 0.0109f, 0.0133f, 0.002f, 0.05f}) {
        EXPECT_NEAR(speed * SteadyWind(seconds) * seconds, speed / 30.0f, 1e-4f) << seconds;
    }
    EXPECT_FLOAT_EQ(SteadyWind(1.0f / 30.0f), 1.0f) << "nothing changes at 30 FPS";
}

TEST(BloodborneSteadyWind, AWorldThatStandsStillHasNone) {
    EXPECT_EQ(SteadyWind(0.0f), 1.0f);
    EXPECT_EQ(SteadyWind(-0.01f), 1.0f);
}

} // namespace
} // namespace Core::Bloodborne
