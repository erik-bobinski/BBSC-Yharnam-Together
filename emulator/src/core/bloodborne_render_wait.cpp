// SPDX-FileCopyrightText: Copyright 2026 shadPS4 Emulator Project
// SPDX-License-Identifier: GPL-2.0-or-later

#include <array>
#include <atomic>
#include <chrono>
#include <cstdlib>
#include <thread>

#include "common/logging/log.h"
#include "common/thread.h"
#include "core/bloodborne_re_internal.h"
#include "core/bloodborne_render_wait.h"
#include "core/cpu_patches.h"

namespace Core::Bloodborne {

namespace {

// Clearing a texture by a compute shader, at once: (context, its default state, texture, colour).
// push rbp; mov rbp, rsp; push rbx; push rax; mov rbx, rdi.
constexpr u64 ClearTextureOffset = 0x02168630;
constexpr std::array<u8, 9> ClearTexture{0x55, 0x48, 0x89, 0xE5, 0x53, 0x50, 0x48, 0x89, 0xFB};
constexpr u64 GraphicsOffset = 0x055406C8;    // the graphics manager
constexpr size_t RenderThreadOffset = 0x348;  // its render thread
constexpr size_t JobOffset = 0x18;            // that one's two jobs, next to each other
constexpr size_t OtherJobOffset = 0x20;

s64 NowUs() {
    return std::chrono::duration_cast<std::chrono::microseconds>(
               std::chrono::steady_clock::now().time_since_epoch())
        .count();
}

void PS4_SYSV_ABI WaitBeforeClear(u64, const GuestRegisterSnapshot*) {
    // The render thread clears textures too, in its own jobs.
    static thread_local const bool main_thread = Common::GetCurrentThreadName() == "GameMain";
    if (!main_thread) {
        return;
    }
    const u64 graphics = ReadValue<u64>(image_base + GraphicsOffset, 0);
    const u64 render = graphics >= 0x10000 ? ReadValue<u64>(graphics, RenderThreadOffset) : 0;
    if (render < 0x10000 || !HasMemoryAccess(render, OtherJobOffset + 8, MemoryProt::CpuRead)) {
        return;
    }
    const auto job = [render](size_t offset) {
        return std::atomic_ref<u64>{*reinterpret_cast<u64*>(render + offset)}.load(
            std::memory_order_acquire);
    };
    const s64 begin = NowUs();
    s64 waited = 0;
    while (WaitsForRenderThread(job(JobOffset), job(OtherJobOffset), waited / 1000)) {
        if (waited < 200) {
            std::this_thread::yield();
        } else {
            std::this_thread::sleep_for(std::chrono::microseconds{200});
        }
        waited = NowUs() - begin;
    }
    static u32 logged = 0;
    if (waited > 0 && ++logged <= 60) {
        LOG_INFO(Debug,
                 "Bloodborne: the main thread's texture clear waited {:.2f} ms for the render "
                 "thread{}",
                 waited / 1000.0,
                 waited / 1000 >= LongestRenderWaitMs ? ", which did not get done" : "");
    }
}

} // namespace

namespace Coop {

void InstallRenderWait(u64 base, u64 image_size) {
    const char* setting = std::getenv("BB_RENDER_WAIT"); // 0: as the game has it
    if (setting != nullptr && *setting == '0') {
        LOG_INFO(Debug, "Bloodborne texture clears do not wait (BB_RENDER_WAIT=0)");
        return;
    }
    if (ClearTextureOffset + ClearTexture.size() > image_size ||
        !InstallCoopHook(reinterpret_cast<void*>(base + ClearTextureOffset), ClearTexture, 0,
                         WaitBeforeClear)) {
        LOG_ERROR(Debug, "Bloodborne texture clear hook unavailable; a map load may scramble the "
                         "drawing commands");
        coop_features.Skipped("render wait", SiteFailure(base, image_size, ClearTextureOffset));
        return;
    }
    coop_features.On("render wait");
}

} // namespace Coop

} // namespace Core::Bloodborne
