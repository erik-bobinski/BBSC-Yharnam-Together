// SPDX-FileCopyrightText: Copyright 2026 shadPS4 Emulator Project
// SPDX-License-Identifier: GPL-2.0-or-later

#include <gtest/gtest.h>

#include "core/bloodborne_step_up.h"

namespace Core::Bloodborne {

namespace {

// How high a body stuck in a wall gets: what it keeps of each frame's lift against its fall.
float Highest(float frames, bool fixed) {
    float height = 0.0f, highest = 0.0f, fall = 0.0f;
    for (int frame = 0; frame < static_cast<int>(frames * 2.0f); ++frame) {
        const float seconds = 1.0f / frames;
        fall += 30.0f * seconds;
        height += (fixed ? StepKept(0.256f, seconds) : 0.256f) - fall * seconds;
        highest = std::max(highest, height);
    }
    return highest;
}

} // namespace

TEST(BloodborneStepUp, AStuckBodyRisesAsOnAPs4) {
    EXPECT_NEAR(Highest(30.0f, false), 0.9f, 0.2f);
    EXPECT_GT(Highest(90.0f, false), 6.0f) << "through a ceiling 4 m up";
    EXPECT_NEAR(Highest(30.0f, true), Highest(30.0f, false), 1e-5f);
    for (const float frames : {45.0f, 60.0f, 90.0f, 120.0f, 240.0f}) {
        EXPECT_NEAR(Highest(frames, true), Highest(30.0f, false), 0.25f) << frames;
    }
}

TEST(BloodborneStepUp, StairsAreTheGamesOwn) {
    for (const float step : {-0.1f, 0.0f, 0.05f, 0.15f, 0.2f}) {
        EXPECT_FLOAT_EQ(StepKept(step, 1.0f / 90.0f), step);
    }
    EXPECT_FLOAT_EQ(StepKept(0.3f, 1.0f / 30.0f), 0.3f) << "at 30 FPS everything is";
    EXPECT_FLOAT_EQ(StepKept(0.3f, 1.0f / 20.0f), 0.3f);
    EXPECT_FLOAT_EQ(StepKept(0.3f, 0.0f), 0.3f);
}

// A step of nearly 0.3 m is still climbed within a PS4 frame's time.
TEST(BloodborneStepUp, AHighStepTakesNoLonger) {
    float left = 0.29f;
    int frames = 0;
    while (left > 0.001f) {
        left -= StepKept(left, 1.0f / 90.0f);
        ++frames;
    }
    EXPECT_LE(frames, 3);
}

TEST(BloodborneStepUp, ACopyRisesOnlyToWhereItsOwnGameHasIt) {
    for (const float frames : {30.0f, 60.0f, 90.0f}) {
        EXPECT_FLOAT_EQ(CopyStepKept(0.3f, 0.0f, 1.0f / frames), 0.0f) << "it stands there";
        EXPECT_FLOAT_EQ(CopyStepKept(0.3f, -1.5f, 1.0f / frames), 0.0f) << "already too high";
        EXPECT_FLOAT_EQ(CopyStepKept(0.3f, 0.05f, 1.0f / frames), 0.05f);
        EXPECT_FLOAT_EQ(CopyStepKept(0.3f, 4.0f, 1.0f / frames), StepKept(0.3f, 1.0f / frames));
        EXPECT_FLOAT_EQ(CopyStepKept(0.15f, 0.0f, 1.0f / frames), 0.15f) << "stairs";
    }
}

} // namespace Core::Bloodborne
