// SPDX-FileCopyrightText: Copyright 2026 shadPS4 Emulator Project
// SPDX-License-Identifier: GPL-2.0-or-later

#include <gtest/gtest.h>

#include "core/bloodborne_footing.h"

namespace Core::Bloodborne {

TEST(BloodborneFooting, AnEnemyThatJustCameDoesNotFallForAFrameInTheAir) {
    EXPECT_TRUE(KeepsFooting(1, 0.012f)) << "as measured";
    EXPECT_TRUE(KeepsFooting(700, 0.2f));
}

TEST(BloodborneFooting, ARealDropIsAFall) {
    EXPECT_FALSE(KeepsFooting(400, 0.3f));
    EXPECT_FALSE(KeepsFooting(900, 0.9f));
}

TEST(BloodborneFooting, OnlyRightAfterItCame) {
    EXPECT_FALSE(KeepsFooting(1'000, 0.012f));
    EXPECT_FALSE(KeepsFooting(60'000, 0.0f));
    EXPECT_FALSE(KeepsFooting(-1, 0.0f)) << "always this game's";
}

} // namespace Core::Bloodborne
