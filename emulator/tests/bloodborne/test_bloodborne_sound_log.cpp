// SPDX-FileCopyrightText: Copyright 2026 shadPS4 Emulator Project
// SPDX-License-Identifier: GPL-2.0-or-later

#include <algorithm>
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

// The steps taken in ten seconds of frames of this length, and the longest and shortest between
// them.
struct Steps {
    int count = 0;
    s64 shortest = 1'000'000, longest = 0;
};
static Steps StepsAt(double frame_us) {
    SoundSteps steps;
    Steps out;
    s64 last = -1;
    for (double at = 5e6; at < 15e6; at += frame_us) {
        const s64 now = static_cast<s64>(at);
        if (steps.Runs(now)) {
            ++out.count;
            if (last >= 0) {
                out.shortest = std::min(out.shortest, now - last);
                out.longest = std::max(out.longest, now - last);
            }
            last = now;
        }
    }
    return out;
}

TEST(BloodborneSoundSteps, ThirtyASecondAtAnyFrameRate) {
    for (const double fps : {30.0, 60.0, 90.0, 120.0, 150.0, 240.0, 1000.0}) {
        const Steps steps = StepsAt(1e6 / fps);
        EXPECT_NEAR(steps.count, 300, 6) << fps;
        EXPECT_GE(steps.shortest, 29'000) << fps;
        EXPECT_LE(steps.longest, 38'000) << fps;
    }
}

TEST(BloodborneSoundSteps, NoFrameIsLeftOutAtThirtyFps) {
    SoundSteps steps;
    s64 now = 1'000'000;
    for (const s64 frame : {33'333, 28'000, 41'000, 25'000, 36'000, 33'000, 90'000, 20'000}) {
        EXPECT_TRUE(steps.Runs(now)) << now;
        now += frame;
    }
}

TEST(BloodborneSoundLog, NoSoundsIsNoError) {
    EXPECT_EQ(DescribeStartedSounds({}, 5), "0 sounds started, 0 of them twice within 60 ms\n");
}
