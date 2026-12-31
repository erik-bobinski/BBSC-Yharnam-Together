// SPDX-FileCopyrightText: Copyright 2026 shadPS4 Emulator Project
// SPDX-License-Identifier: GPL-2.0-or-later

#pragma once

#include <algorithm>
#include <array>

#include "common/types.h"

namespace Core::Bloodborne {

// The game's bosses, by their NpcParam rows: every enemy with a boss health bar (2003:11) or a
// boss kill (2003:12) in the event files of the maps a player can enter, 1.09 with the DLC (22
// bosses) and all 2600 chalice maps. The table's own npcType 1 is no such list: it has the
// Amygdalas hanging on Yahar'gul's walls and misses the Celestial Emissary, Mergo's Wet Nurse,
// Micolash and the Living Failures. No row here belongs to another enemy too, but one: CommonRow.
constexpr std::array<s32, 33> StoryBossRows{
    209000, 210020, 212700, 212710, 212720, 232000, 250080,
    251000, 257010, 271000, 272000, 403000, 403010, 403020,
    403030, 403050, 450000, 451000, 451001, 452000, 454000,
    454100, 500241, 502000, 507000, 507100, 507200, 508000,
    510000, 512000, 540000, 551000, 805000,
};
// A chalice boss has a row for each layer it may stand on (10..., 110..., 210..., 310...).
constexpr std::array<s32, 79> ChaliceBossRows{
    10106090, 10127090, 10209090, 10216090, 10218090, 10257000, 10304090,
    10304096, 10304098, 10305000, 10305006, 10305010, 10313070, 10313080,
    10313090, 10501000, 10504000, 10509000, 10509010, 10750090, 110106090,
    110127090, 110209090, 110216090, 110218090, 110257000, 110304090, 110304096,
    110304098, 110305000, 110305006, 110305010, 110313070, 110313080, 110313090,
    110501000, 110504000, 110509000, 110509010, 110750090, 210106090, 210209096,
    210216090, 210251096, 210257000, 210305006, 210305016, 210306016, 210313070,
    210313080, 210313090, 210501006, 210504000, 210504006, 210508006, 210509006,
    210509016, 210510096, 210512096, 210750090, 310106090, 310209096, 310216090,
    310251096, 310257000, 310305006, 310305016, 310313070, 310313080, 310313090,
    310501006, 310504000, 310504006, 310508006, 310509006, 310509016, 310510096,
    310512096, 310750090,
};
// Human bosses (c0000): Micolash and the chalice hunters. Their rows have no HP: the game makes it
// from their level, so the table's scaling never reaches them (ScaleHumanBosses).
constexpr std::array<s32, 3> HumanBossRows{6380, 100007070, 100007075};
// The Celestial Emissary before it grows; in the chalices the same row is an ordinary enemy.
constexpr s32 CommonRow = 250080;
constexpr u32 ChaliceArea = 0x1D; // m29, a packed map's first byte

constexpr bool InChalice(u32 map) {
    return map >> 24 == ChaliceArea;
}

constexpr bool IsBossRow(s32 row, bool chalice) {
    if (row == CommonRow && chalice) {
        return false;
    }
    const auto in = [row](const auto& rows) { return std::ranges::binary_search(rows, row); };
    return in(StoryBossRows) || in(ChaliceBossRows) || in(HumanBossRows);
}

// Where the human bosses are: the Nightmare of Mensis (m26) and the chalices.
constexpr bool HasHumanBosses(u32 map) {
    return map >> 24 == 0x1A || InChalice(map);
}

constexpr bool IsHumanBossRow(s32 row) {
    return std::ranges::binary_search(HumanBossRows, row);
}

} // namespace Core::Bloodborne
