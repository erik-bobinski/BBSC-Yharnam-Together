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

// 2026-12-31: a chalice trap's two plates sink at once. At 90 FPS one copy began at once, the other,
// not ready yet, with the next sound step 11.6 ms later.
TEST(BloodborneSoundsOnTheStep, StartedTogetherHeardTogether) {
    using Events = std::vector<u64>;
    SoundsOnTheStep sounds;
    constexpr s64 Frame = 11'111;
    s64 now = 1'000'000;
    sounds.Stepped();
    EXPECT_EQ(sounds.LetGo(now), Events{});
    // The frame after the step: both start held, the ready one is let go by the game.
    now += Frame;
    sounds.Started(1);
    sounds.Started(2);
    EXPECT_FALSE(sounds.Waits(1, true, now));
    EXPECT_FALSE(sounds.Waits(2, true, now));
    EXPECT_TRUE(sounds.Waits(2, false, now)) << "not before the step";
    EXPECT_EQ(sounds.LetGo(now), Events{});
    now += Frame;
    EXPECT_EQ(sounds.LetGo(now), Events{}) << "still no step";
    // The step: the other begins too, and the game lets it go in the same round.
    now += Frame;
    sounds.Stepped();
    EXPECT_TRUE(sounds.Waits(1, false, now));
    EXPECT_EQ(sounds.LetGo(now), (Events{2, 1})) << "one after the other, at once";
    EXPECT_EQ(sounds.LetGo(now + Frame), Events{}) << "only once";
    // Later the game holds a sound that plays and lets it go again: no waiting.
    EXPECT_FALSE(sounds.Waits(1, true, now + 5 * Frame));
    EXPECT_FALSE(sounds.Waits(1, false, now + 6 * Frame));
}

// 2026-12-27: a chalice room's wind played from two places, started 12 ms apart, sounded doubled for
// as long as the players stood there. At any frame rate two are together, or a PS4 frame apart.
TEST(BloodborneSoundsOnTheStep, NeverAFewMillisecondsApart) {
    for (const s64 frame : {6'944, 8'333, 11'111, 16'667, 20'000, 33'333}) {
        for (s64 later = 0; later <= 6; ++later) {
            for (s64 begin = 0; begin < 8; ++begin) {
                SoundSteps steps;
                SoundsOnTheStep sounds;
                s64 heard[2]{};
                for (s64 round = 0; round < 40; ++round) {
                    const s64 now = 1'000'000 + round * frame;
                    if (steps.Runs(now)) {
                        sounds.Stepped();
                    }
                    for (const u64 event : {1, 2}) {
                        if (round == 10 + begin + (event == 2 ? later : 0)) {
                            sounds.Started(event);
                            sounds.Waits(event, true, now);
                            EXPECT_TRUE(sounds.Waits(event, false, now));
                        }
                    }
                    for (const u64 event : sounds.LetGo(now)) {
                        heard[event - 1] = now;
                    }
                }
                ASSERT_GT(heard[0], 0);
                ASSERT_GT(heard[1], 0) << "neither is lost";
                const s64 apart = heard[1] - heard[0];
                EXPECT_TRUE(apart == 0 || apart >= 25'000)
                    << apart << " us apart, frame " << frame << ", started " << later * frame;
            }
        }
    }
}

TEST(BloodborneSoundsOnTheStep, NothingWaitsAtThirtyFps) {
    SoundsOnTheStep sounds;
    for (u64 event = 1; event < 20; ++event) {
        const s64 now = 1'000'000 + static_cast<s64>(event) * 33'333;
        sounds.Stepped();
        sounds.Started(event);
        sounds.Waits(event, true, now);
        EXPECT_TRUE(sounds.Waits(event, false, now + 100));
        EXPECT_EQ(sounds.LetGo(now + 200), std::vector<u64>{event}) << "the same round";
    }
}

TEST(BloodborneSoundsOnTheStep, HeldAgainStartedAnewOrWithoutAStep) {
    using Events = std::vector<u64>;
    SoundsOnTheStep sounds;
    sounds.Started(1);
    EXPECT_TRUE(sounds.Waits(1, false, 1'000'000));
    EXPECT_TRUE(sounds.Waits(1, false, 1'011'000)) << "told twice, let go once";
    EXPECT_FALSE(sounds.Waits(1, true, 1'012'000)) << "held again before it was heard";
    sounds.Stepped();
    EXPECT_EQ(sounds.LetGo(1'022'000), Events{});
    EXPECT_TRUE(sounds.Waits(1, false, 1'030'000)) << "still new";
    sounds.Started(1); // the game uses the event for another sound
    sounds.Stepped();
    EXPECT_EQ(sounds.LetGo(1'033'000), Events{});
    EXPECT_TRUE(sounds.Waits(1, false, 1'044'000));
    EXPECT_EQ(sounds.LetGo(1'055'000), Events{});
    EXPECT_EQ(sounds.LetGo(1'044'000 + SoundsOnTheStep::LongestWaitUs), Events{1})
        << "no step comes: not silent for good";
}

TEST(BloodborneSoundLog, NoSoundsIsNoError) {
    EXPECT_EQ(DescribeStartedSounds({}, 5), "0 sounds started, 0 of them twice within 60 ms\n");
}
