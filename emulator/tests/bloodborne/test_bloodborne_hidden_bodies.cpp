// SPDX-FileCopyrightText: Copyright 2026 shadPS4 Emulator Project
// SPDX-License-Identifier: GPL-2.0-or-later

#include <gtest/gtest.h>

#include "core/bloodborne_hidden_bodies.h"

using namespace Core::Bloodborne;

TEST(BloodborneHiddenBodies, OnlyAnotherMembersHiddenBodyIsNotWaitedFor) {
    EXPECT_FALSE(WaitsForBody(0x10044001, false, true));
    EXPECT_TRUE(WaitsForBody(0x10044001, false, false)) << "a member's body everyone sees";
    EXPECT_TRUE(WaitsForBody(0x10044000, true, false));
    EXPECT_TRUE(WaitsForBody(0x10044000, true, true)) << "this player's own";
    EXPECT_TRUE(WaitsForBody(0x10040000, false, true)) << "a hunter of the story (Simon)";
    EXPECT_TRUE(WaitsForBody(0x10048000, false, true)) << "a ghost";
}
