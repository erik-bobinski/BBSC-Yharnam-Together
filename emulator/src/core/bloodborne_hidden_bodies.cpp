// SPDX-FileCopyrightText: Copyright 2026 shadPS4 Emulator Project
// SPDX-License-Identifier: GPL-2.0-or-later

#include <algorithm>
#include <array>
#include <atomic>
#include <cstdlib>
#include <cstring>

#include "common/logging/log.h"
#include "core/bloodborne_hidden_bodies.h"
#include "core/bloodborne_re_internal.h"
#include "core/cpu_patches.h"

namespace Core::Bloodborne {

namespace {

// A hunter's "is it ready" (its vtable's +0x78, and +0x80 for one farther off; rdi: the hunter):
// mov rax, [rdi + 0x30]; cmp dword [rax + 0x18], 6, its model; then its gear at +0x4B5.
constexpr std::array<u64, 2> IsReadyOffsets{0x018F4D70, 0x018F4D90};
constexpr std::array<u8, 8> IsReadySite{0x48, 0x8B, 0x47, 0x30, 0x83, 0x78, 0x18, 0x06};
// Asked by the pass that finds whether all characters are ready (the mark at +0x5F78 of the
// characters' manager): behind its three calls, for one near by, one far off, one in line.
constexpr std::array<u64, 3> PassReturns{0x01919684, 0x01919777, 0x0191985D};
constexpr size_t Model = 0x30, ModelState = 0x18, GearLoaded = 0x4B5;
constexpr u8 ModelReady = 6;

// What the check reads of a hunter that is ready.
alignas(16) constinit std::array<u8, 0x20> ready_model = [] {
    std::array<u8, 0x20> model{};
    model[ModelState] = ModelReady;
    return model;
}();
alignas(16) std::array<u8, 0x4C0> ready_hunter = [] {
    std::array<u8, 0x4C0> hunter{};
    const u64 model = reinterpret_cast<u64>(ready_model.data());
    std::memcpy(hunter.data() + Model, &model, sizeof(model));
    hunter[GearLoaded] = 1;
    return hunter;
}();

void PS4_SYSV_ABI AnswerForHiddenBody(u64, GuestRegisterSnapshot* registers) {
    const u64 caller = ReadValue<u64>(registers->rsp, 0) - image_base;
    if (std::ranges::find(PassReturns, caller) == PassReturns.end()) {
        return;
    }
    const u64 hunter = registers->rdi;
    const u32 handle = ReadValue<u32>(hunter, 0x08);
    if (WaitsForBody(handle, hunter == GetLocalPlayer(), IsCharacterDisabled(hunter))) {
        return;
    }
    static std::atomic<u32> logged{};
    if (ReadValue<u8>(hunter, GearLoaded) == 0 &&
        logged.fetch_add(1, std::memory_order_relaxed) < 20) {
        LOG_INFO(Debug, "Bloodborne presence: nobody waits for {:#x}: hidden as its gear loaded",
                 handle);
    }
    registers->rdi = reinterpret_cast<u64>(ready_hunter.data());
}

} // namespace

namespace Coop {

void InstallHiddenBodies(u64 base, u64 image_size) {
    const char* setting = std::getenv("BB_COOP_HIDDEN_BODIES"); // 0: as the game has it
    if (!party_controller || (setting != nullptr && *setting == '0')) {
        return;
    }
    for (const u64 offset : IsReadyOffsets) {
        if (offset + IsReadySite.size() > image_size ||
            !InstallCoopHook(reinterpret_cast<void*>(base + offset), IsReadySite, 0,
                             AnswerForHiddenBody)) {
            LOG_ERROR(Debug, "Bloodborne hidden body hooks unavailable; a cutscene may stay black "
                             "after a member came back");
            coop_features.Skipped("hidden bodies", SiteFailure(base, image_size, offset));
            return;
        }
    }
    coop_features.On("hidden bodies");
}

} // namespace Coop

} // namespace Core::Bloodborne
