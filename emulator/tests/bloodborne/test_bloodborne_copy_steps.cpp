// SPDX-FileCopyrightText: Copyright 2026 shadPS4 Emulator Project
// SPDX-License-Identifier: GPL-2.0-or-later

#include <gtest/gtest.h>

#include "core/bloodborne_copy_steps.h"

namespace Core::Bloodborne {

TEST(BloodborneCopySteps, OnlyACopyThatStandsOnNothingForAMomentIsOffTheGround) {
    EXPECT_FALSE(CopyOffTheGround(-1)) << "something under its feet";
    EXPECT_FALSE(CopyOffTheGround(0));
    EXPECT_FALSE(CopyOffTheGround(33)) << "a step on stairs, as measured";
    EXPECT_TRUE(CopyOffTheGround(50));
    EXPECT_TRUE(CopyOffTheGround(11'367)) << "a climb, as measured";
}

} // namespace Core::Bloodborne
