// SPDX-FileCopyrightText: Copyright 2026 shadPS4 Emulator Project
// SPDX-License-Identifier: GPL-2.0-or-later

#pragma once

#include "common/types.h"

namespace Core::Bloodborne::Coop {

// The character creator that stops showing changes (2026-12-30; rig 2026-12-31). Faces and hair are
// built on a thread of their own (FaceGenMan, [0x0553D730]) from two lists, the shapes' and the
// textures'. A new builder waits in a second list, and the thread moves it over holding only that
// second list's lock (0x0184BB35, 0x0184BC48), while the game's thread takes an old builder out of
// the first list holding only the first one's (0x0184B740, 0x0184B3D0). When both happen at once,
// and the old builder is the last in the list as in the creator, the new one is lost: it is never
// built, the creator's hidden copy of the character is never ready, and the two copies are never
// swapped again. Stuck after 1 to 5 rounds of 120 quick changes at 90 FPS.
//
// The thread now also holds the first list's lock while it moves the new builders over. No
// deadlock: the game's thread never takes one lock while it holds the other, and only tries the
// first list's, with a way out when it is taken.
void InstallFaceBuilders(u64 base, u64 image_size);

} // namespace Core::Bloodborne::Coop
