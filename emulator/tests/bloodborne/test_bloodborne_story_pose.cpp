// SPDX-FileCopyrightText: Copyright 2026 shadPS4 Emulator Project
// SPDX-License-Identifier: GPL-2.0-or-later

#include <gtest/gtest.h>

#include "core/bloodborne_story_pose.h"

using namespace Core::Bloodborne;

namespace {
constexpr s32 LiesDead = 103157;
constexpr float OneFrame = 0.033f;
} // namespace

TEST(BloodborneStoryPose, AsksAgainWhenAHeldPoseFallsBackToIdle) {
    StoryPose pose{LiesDead, 1'000};
    EXPECT_FALSE(pose.Tick(-1, 1.0f, 1'000)) << "nothing yet";
    EXPECT_FALSE(pose.Tick(LiesDead, OneFrame, 1'002));
    EXPECT_TRUE(pose.Tick(0, 4.0f, 1'027)) << "the other game's word from before";
    EXPECT_FALSE(pose.Tick(0, 4.0f, 1'038)) << "asked just now";
    EXPECT_FALSE(pose.Tick(LiesDead, OneFrame, 1'049));
    EXPECT_FALSE(pose.Tick(LiesDead, OneFrame, 1'900));
    EXPECT_TRUE(pose.Tick(0, 4.0f, 1'950)) << "once more";
}

TEST(BloodborneStoryPose, LeavesEverythingElseAlone) {
    StoryPose never{LiesDead, 0};
    EXPECT_FALSE(never.Tick(0, 4.0f, 500)) << "never seen in the pose: not known to be one";
    StoryPose moves{7012, 0};
    EXPECT_FALSE(moves.Tick(7012, 8.0f, 10));
    EXPECT_FALSE(moves.Tick(0, 4.0f, 500)) << "an animation that ends";
    StoryPose hit{LiesDead, 0};
    EXPECT_FALSE(hit.Tick(LiesDead, OneFrame, 10));
    EXPECT_FALSE(hit.Tick(7220, 1.0f, 500)) << "it was hit";
    StoryPose later{LiesDead, 0};
    EXPECT_FALSE(later.Tick(LiesDead, OneFrame, 10));
    EXPECT_FALSE(later.Tick(0, 4.0f, StoryPose::WatchedMs)) << "long after";
    EXPECT_FALSE(later.Watched(StoryPose::WatchedMs));
}

TEST(BloodborneStoryPose, KnowsIdle) {
    EXPECT_TRUE(StoryPose::Idle(0));
    EXPECT_TRUE(StoryPose::Idle(2'000'000)) << "an enemy's";
    EXPECT_FALSE(StoryPose::Idle(-1));
    EXPECT_FALSE(StoryPose::Idle(1'007'012));
}
