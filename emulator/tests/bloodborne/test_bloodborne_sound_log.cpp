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

TEST(BloodborneSoundLog, ASilencedSoundSaysSo) {
    const std::vector<StartedSound> sounds{{1000, 0x10, "f000001010"},
                                           {1017, 0x20, "f000001010", true}};
    EXPECT_EQ(DescribeStartedSounds(sounds, 2000),
              "2 sounds started, 1 of them twice within 60 ms\n"
              "-1.000 f000001010\n"
              "-0.983 f000001010  TWICE, 17 ms after the last, another event, not heard\n");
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

// 2026-12-27: the altar's menu closing (two starts a frame apart) and two Blood Vials picked up at
// once (two in one frame, the mixer's tick between them) sounded hollow.
TEST(BloodborneSoundLog, AMenuSoundIsHeardOnceWithinAPs4Frame) {
    MenuSoundOnce once;
    EXPECT_FALSE(once.Silences("f000001010", 1'000'000));
    EXPECT_TRUE(once.Silences("f000001010", 1'017'000)) << "the next frame at 60 FPS";
    EXPECT_FALSE(once.Silences("f000000300", 1'017'000)) << "another menu sound";
    EXPECT_TRUE(once.Silences("f000000300", 1'018'000)) << "the same frame";
    EXPECT_TRUE(once.Silences("f000001010", 1'033'000)) << "a third, still with the first";
    EXPECT_FALSE(once.Silences("f000001010", 1'034'000))
        << "a PS4 frame after the one heard: two sounds there too";
    EXPECT_FALSE(once.Silences("f000001010", 1'200'000));
    EXPECT_FALSE(once.Silences("s000000800", 2'000'000));
    EXPECT_FALSE(once.Silences("s000000800", 2'000'000)) << "the world's: from two places";
}

// 2026-12-30: a sword that drags over the ground, as a bug report lists its starts at 90 FPS.
TEST(BloodborneSoundLog, AScrapeSoundsAsOftenAsOnThePs4) {
    ContactSoundOnce once;
    EXPECT_FALSE(once.Silences("z000000001", 1'000'000));
    EXPECT_TRUE(once.Silences("z000000001", 1'010'000)) << "the next frame";
    EXPECT_FALSE(once.Silences("z000000003", 1'022'000)) << "another ground";
    EXPECT_TRUE(once.Silences("z000000001", 1'022'000));
    EXPECT_TRUE(once.Silences("z000000003", 1'031'000));
    EXPECT_FALSE(once.Silences("z000000001", 1'043'000)) << "the PS4's next frame";
    EXPECT_FALSE(once.Silences("z000000001", 1'043'500)) << "two at once, as on the PS4";
    EXPECT_TRUE(once.Silences("z000000001", 1'054'000));
    // At 30 FPS nothing changes.
    for (s64 frame = 0; frame < 5; ++frame) {
        EXPECT_FALSE(once.Silences("z000000005", 2'000'000 + frame * 33'400));
    }
    EXPECT_FALSE(once.Silences("z006000002", 3'000'000));
    EXPECT_FALSE(once.Silences("z006000002", 3'010'000)) << "sparks: each its own";
    EXPECT_FALSE(once.Silences("c000001036", 3'000'000));
    EXPECT_FALSE(once.Silences("c000001036", 3'010'000));
}

// 2026-12-27: the wind of two chalice rooms, 12 ms apart in one and 20 ms in the other, sounded
// doubled for as long as the players stood there.
TEST(BloodborneSoundLog, LoopsWithinAPs4FrameBeginTogether) {
    using Events = std::vector<u64>;
    LoopsTogether loops;
    EXPECT_EQ(loops.With("s929236002", 1, 1'000'000), Events{});
    EXPECT_EQ(loops.With("s929238002", 7, 1'012'000), Events{}) << "another wind";
    EXPECT_EQ(loops.With("s929236002", 2, 1'012'000), Events{1}) << "the next frame";
    EXPECT_EQ(loops.With("s929236002", 3, 1'024'000), (Events{1, 2})) << "a third room";
    EXPECT_EQ(loops.With("s929236002", 4, 1'034'000), Events{})
        << "a PS4 frame after the first: apart there too";
    EXPECT_EQ(loops.With("s929236002", 5, 1'034'200), Events{}) << "the same frame";
    EXPECT_EQ(loops.With("s929236002", 4, 1'050'000), Events{5}) << "never itself";
    EXPECT_EQ(loops.With("s929236002", 1, 9'000'000), Events{}) << "long after";
}

TEST(BloodborneSoundLog, AReportSaysThatLoopsBeganTogether) {
    const std::vector<StartedSound> sounds{
        {.ms = 1000, .event = 0x10, .name = "s929236002"},
        {.ms = 1012, .event = 0x20, .name = "s929236002", .again = 1}};
    EXPECT_EQ(DescribeStartedSounds(sounds, 2000),
              "2 sounds started, 1 of them twice within 60 ms\n"
              "-1.000 s929236002\n"
              "-0.988 s929236002  TWICE, 12 ms after the last, another event, both begin here\n");
}

TEST(BloodborneSoundLog, NoSoundsIsNoError) {
    EXPECT_EQ(DescribeStartedSounds({}, 5), "0 sounds started, 0 of them twice within 60 ms\n");
}
