// SPDX-FileCopyrightText: Copyright 2026 shadPS4 Emulator Project
// SPDX-License-Identifier: GPL-2.0-or-later

#include <vector>
#include <gtest/gtest.h>

#include "core/bloodborne_sound_log.h"

using namespace Core::Bloodborne;

// 2026-12-26: some of a boss's roars held a second copy of themselves 10.7 ms later. The report has
// to tell a sound the game started twice from one its mixer played twice.
TEST(BloodborneSoundLog, ASoundStartedTwiceSaysSo) {
    const std::vector<StartedSound> sounds{{1000, 0x10, "roar"},
                                           {1005, 0x20, "step"},
                                           {1011, 0x30, "roar"},
                                           {1300, 0x10, "roar"},
                                           {1311, 0x10, "roar"}};
    EXPECT_EQ(DescribeStartedSounds(sounds, 2000),
              "5 sounds started, 2 of them twice within 60 ms\n"
              "-1.000 roar\n"
              "-0.995 step\n"
              "-0.989 roar  TWICE, 11 ms after the last, another event\n"
              "-0.700 roar\n"
              "-0.689 roar  TWICE, 11 ms after the last, the same event\n");
}

TEST(BloodborneSoundLog, NoSoundsIsNoError) {
    EXPECT_EQ(DescribeStartedSounds({}, 5), "0 sounds started, 0 of them twice within 60 ms\n");
}
