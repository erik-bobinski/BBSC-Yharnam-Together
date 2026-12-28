// SPDX-FileCopyrightText: Copyright 2026 shadPS4 Emulator Project
// SPDX-License-Identifier: GPL-2.0-or-later

#include <cmath>
#include <numbers>
#include <gtest/gtest.h>

#include "core/bloodborne_remote_turn.h"
#include "core/bloodborne_render_wait.h"

using namespace Core::Bloodborne;

namespace {

constexpr float Pi = std::numbers::pi_v<float>;

float Wrapped(float angle) {
    return angle - 2.0f * Pi * std::nearbyint(angle / (2.0f * Pi));
}

// The game's own steps for one copy: a packet every `packet` frames sends `sent`, the turn is a
// fifth of what is left then, taken each frame until 0.001 before it; `animation` turns it too for
// its first `turning` frames. How far it turned in all.
float TurnedInAll(float from, float sent, float animation, int turning, int packet, bool kept) {
    float heading = from, turn = 0.0f, all = 0.0f;
    for (int frame = 0; frame < 90; ++frame) {
        if (frame % packet == 0) {
            turn = Wrapped(sent - heading) * 0.2f;
        }
        if (std::abs(Wrapped(sent - heading)) < 0.001f) {
            turn = 0.0f;
        }
        const float now = kept ? RemoteTurn(turn, sent - heading) : turn;
        const float moved = now + (frame < turning ? animation : 0.0f);
        heading += moved;
        all += std::abs(moved);
    }
    return all;
}

} // namespace

// 2026-12-28: the main thread cleared new textures into the list the render thread was writing.
TEST(BloodborneRenderWait, OnlyWhileTheRenderThreadHasAJobAndNeverForGood) {
    EXPECT_FALSE(WaitsForRenderThread(0, 0, 0)) << "done: at once";
    EXPECT_TRUE(WaitsForRenderThread(0x1000, 0, 0));
    EXPECT_TRUE(WaitsForRenderThread(0, 0x1000, 30)) << "either of its two";
    EXPECT_FALSE(WaitsForRenderThread(0x1000, 0x1000, LongestRenderWaitMs));
}

TEST(BloodborneRemoteTurn, AnOrdinaryTurnIsTheGamesOwn) {
    float heading = 0.0f;
    const float turn = 1.5f * 0.2f;
    for (int frame = 0; frame < 5; ++frame) {
        EXPECT_NEAR(RemoteTurn(turn, 1.5f - heading), turn, 1e-5f) << frame;
        heading += RemoteTurn(turn, 1.5f - heading);
    }
    EXPECT_NEAR(heading, 1.5f, 1e-5f);
    EXPECT_NEAR(TurnedInAll(0.0f, 1.5f, 0.0f, 0, 15, true),
                TurnedInAll(0.0f, 1.5f, 0.0f, 0, 15, false), 0.01f);
}

// 2026-12-27: a hunter getting on a ladder from the top turns half round; at 90 FPS, a packet every
// 15 frames, its copy went round and round.
TEST(BloodborneRemoteTurn, AnAnimationsOwnTurnDoesNotSendItRound) {
    const float sent = -165.0f * Pi / 180.0f, animation = 0.013f;
    EXPECT_GT(TurnedInAll(0.0f, sent, animation, 60, 15, false), 4.0f * Pi) << "as it was";
    EXPECT_LT(TurnedInAll(0.0f, sent, animation, 60, 15, true), 1.5f * Pi);
}

TEST(BloodborneRemoteTurn, NeverPastTheHeadingSentAndBackAtTheSamePace) {
    EXPECT_FLOAT_EQ(RemoteTurn(0.6f, 0.2f), 0.2f) << "the rest of the way";
    EXPECT_FLOAT_EQ(RemoteTurn(0.6f, -0.1f), -0.1f) << "a little past it: back";
    EXPECT_FLOAT_EQ(RemoteTurn(-0.3f, 2.0f), 0.3f) << "far past it: back at its pace";
    EXPECT_FLOAT_EQ(RemoteTurn(0.0f, 1.0f), 0.0f) << "no turn: none";
    // The short way round: from 170 to -170 degrees is 20, not -340.
    EXPECT_NEAR(RemoteTurn(0.5f, (-170.0f - 170.0f) * Pi / 180.0f), 20.0f * Pi / 180.0f, 1e-5f);
}
