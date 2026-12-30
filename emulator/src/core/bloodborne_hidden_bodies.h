// SPDX-FileCopyrightText: Copyright 2026 shadPS4 Emulator Project
// SPDX-License-Identifier: GPL-2.0-or-later

#pragma once

#include "common/types.h"

namespace Core::Bloodborne {

// A cutscene stays black, and a loading screen stays up, until every character around is ready: for
// a hunter, until its gear is loaded (+0x4B5). Its own update finds that out, and that does not run
// for a body this game hides (ReconcileMemberPresence): one hidden while its gear loads is never
// ready again. On 2026-12-29 a member quit to the title and came back twice; the host kept the
// first body, hidden, and got nothing but black as Orphan of Kos came, while the member watched.
// Recreated on 2026-12-30: all the cutscene's files there, nothing left to load, black for good.
// So nobody waits for another player's hidden body. Shown again, it loads as any other. The story's
// hunters and the ghosts are the same kind of body: those stay as the game has them.
constexpr bool WaitsForBody(u32 handle, bool own, bool hidden) {
    const bool player = (handle & 0xFFFFF000u) == 0x10044000u;
    return !player || own || !hidden;
}

namespace Coop {
void InstallHiddenBodies(u64 base, u64 image_size);
} // namespace Coop

} // namespace Core::Bloodborne
