// SPDX-FileCopyrightText: Copyright 2026 shadPS4 Emulator Project
// SPDX-License-Identifier: GPL-2.0-or-later

#include <gtest/gtest.h>

#include "core/bloodborne_cutscene_wait.h"

namespace Core::Bloodborne {

using Step = CutsceneLoadWait::Step;

TEST(BloodborneCutsceneWait, ACutsceneThatShowsIsLeftAlone) {
    CutsceneLoadWait wait;
    EXPECT_EQ(wait.Tick(false, false, 1'000), Step::Go);
    EXPECT_EQ(wait.Tick(false, false, 1'400), Step::Go);
    for (s64 now = 1'500; now < 200'000; now += 1'000) {
        EXPECT_EQ(wait.Tick(true, now > 90'000, now), Step::Go) << now;
    }
}

TEST(BloodborneCutsceneWait, ABlackOneIsReportedOnceAndEndsByItself) {
    CutsceneLoadWait wait;
    int reports = 0;
    int ends = 0;
    s64 ended_at = 0;
    for (s64 now = 10'000; now < 60'000; now += 11) {
        const Step step = wait.Tick(false, false, now);
        reports += step == Step::Report ? 1 : 0;
        if (step == Step::End) {
            ++ends;
            ended_at = now;
        }
    }
    EXPECT_EQ(reports, 1);
    EXPECT_EQ(ends, 1) << "one order is enough";
    EXPECT_NEAR(static_cast<double>(ended_at - 10'000), CutsceneLoadWait::LongestMs, 11.0);
}

TEST(BloodborneCutsceneWait, OptionsEndsItOnceItHasTakenTooLong) {
    CutsceneLoadWait wait;
    EXPECT_EQ(wait.Tick(false, true, 0), Step::Go);
    EXPECT_EQ(wait.Tick(false, true, 1'000), Step::Go) << "an ordinary load";
    EXPECT_EQ(wait.Tick(false, false, CutsceneLoadWait::AskableMs), Step::Report);
    EXPECT_EQ(wait.Tick(false, true, CutsceneLoadWait::AskableMs + 100), Step::End);
    EXPECT_EQ(wait.Tick(false, true, CutsceneLoadWait::AskableMs + 111), Step::Go);
}

TEST(BloodborneCutsceneWait, TheNextCutsceneStartsAnew) {
    CutsceneLoadWait wait;
    EXPECT_EQ(wait.Tick(false, false, 0), Step::Go);
    EXPECT_EQ(wait.Tick(false, false, CutsceneLoadWait::LongestMs), Step::End);
    wait.Reset();
    EXPECT_EQ(wait.WaitedMs(90'000), 0);
    EXPECT_EQ(wait.Tick(false, false, 90'000), Step::Go);
    EXPECT_EQ(wait.WaitedMs(91'000), 1'000);
}

} // namespace Core::Bloodborne
