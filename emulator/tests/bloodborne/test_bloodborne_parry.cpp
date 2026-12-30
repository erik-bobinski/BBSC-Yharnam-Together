// SPDX-FileCopyrightText: Copyright 2026 shadPS4 Emulator Project
// SPDX-License-Identifier: GPL-2.0-or-later

#include <gtest/gtest.h>

#include "core/bloodborne_parry.h"

namespace Core::Bloodborne {

TEST(BloodborneParry, TheBriefMarksArriveWhole) {
    for (const s32 effect : {ParryWindowEffect, GunHitEffect, ChargedHitEffect}) {
        EXPECT_EQ(EffectSentAt(effect, 1'000, 1'025), 1'025U) << effect;
        EXPECT_EQ(EffectSentAt(effect, 1'000, 1'000), 1'000U) << effect;
        EXPECT_EQ(EffectSentAt(effect, 1'030, 1'000), 1'030U) << "the clocks differ a little";
        EXPECT_EQ(EffectSentAt(effect, 1'000, 3'000), 1'000U) << "a stall";
    }
    EXPECT_EQ(EffectSentAt(52, 1'000, 1'025), 1'000U) << "every other effect as the game has it";
    EXPECT_EQ(EffectSentAt(GunHitEffect, 0xFFFFFFF0U, 0x10U), 0x10U) << "the clock goes round";
}

TEST(BloodborneParry, TheShooterTellsOfTheWindowTheySaw) {
    EXPECT_TRUE(TellsWindow(GunHitEffect, false, true));
    EXPECT_FALSE(TellsWindow(GunHitEffect, false, false));
    EXPECT_FALSE(TellsWindow(GunHitEffect, true, true)) << "this game decides itself";
    EXPECT_FALSE(TellsWindow(ParryWindowEffect, false, true));
}

TEST(BloodborneParry, OnlyTheGameThatRunsTheEnemyDecides) {
    EXPECT_TRUE(MakesParry(GunHitEffect, true, true, false));
    EXPECT_TRUE(MakesParry(ParryWindowEffect, true, false, true)) << "the other way round";
    EXPECT_FALSE(MakesParry(GunHitEffect, true, false, false)) << "a shot out of the window";
    EXPECT_FALSE(MakesParry(ParryWindowEffect, true, true, false)) << "a window without a shot";
    EXPECT_FALSE(MakesParry(GunHitEffect, false, true, true));
    EXPECT_FALSE(MakesParry(ChargedHitEffect, true, true, true));
}

} // namespace Core::Bloodborne
