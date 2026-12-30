// SPDX-FileCopyrightText: Copyright 2026 shadPS4 Emulator Project
// SPDX-License-Identifier: GPL-2.0-or-later

#include <array>
#include <atomic>
#include <mutex>
#include <string_view>
#include <fmt/format.h>

#include "common/logging/log.h"
#include "core/bloodborne_cutscene_wait.h"
#include "core/bloodborne_re_internal.h"

namespace Core::Bloodborne {

namespace {

// SprjRemoMan: the list of what plays (a node's +0x10 the cutscene, SprjRemoIns).
constexpr u64 PlayingList = 0xD0;
constexpr u64 PlayingCount = 0xD8;
// SprjRemoIns: its id, its orders (bit 0: end it, as the skip does), what it shows (bit 1: a
// picture), its data; in that, its files (SprjRemoRes).
constexpr u64 CutsceneId = 0xD8;
constexpr u64 CutsceneOrders = 0xDC;
constexpr u8 EndOrder = 1;
constexpr u64 CutsceneShows = 0x13C;
constexpr u8 HasPicture = 2;
constexpr u64 CutsceneData = 0xD0;
constexpr u64 CutsceneFiles = 0x238;
// SprjRemoRes: its step and what it holds. A file's state is at +0x78, 4 once it is loaded.
constexpr u64 FilesStep = 0x50;
constexpr u64 MainFile = 0xF0;
constexpr u64 MotionFile = 0xF8;
constexpr u64 EffectFile = 0x100; // its file at +0x58
constexpr u64 OutfitFile = 0x110;
constexpr u64 CharacterList = 0x120;
constexpr u64 PartList = 0x140;
constexpr u64 HasSounds = 0x178;
constexpr u64 FileState = 0x78;
constexpr u8 FileLoaded = 4;
constexpr int MostListed = 64;

std::mutex load_wait_mutex;
CutsceneLoadWait load_wait;
std::atomic<bool> options_down{false};

int StateOf(u64 file) {
    return file >= 0x10000 && HasMemoryAccess(file, FileState + 1, MemoryProt::CpuRead)
               ? ReadValue<u8>(file, FileState)
               : -1;
}

// "2 of 7 missing (states 2 2)" for the files of a list, the head's next first.
std::string ListState(u64 files, u64 offset) {
    const u64 head = ReadValue<u64>(files, offset);
    if (head < 0x10000) {
        return "none";
    }
    int all = 0;
    int missing = 0;
    std::string states;
    for (u64 node = ReadValue<u64>(head, 0); node != head && node >= 0x10000 && all < MostListed;
         node = ReadValue<u64>(node, 0)) {
        ++all;
        if (const int state = StateOf(ReadValue<u64>(node, 0x10)); state != FileLoaded) {
            ++missing;
            states += fmt::format(" {}", state);
        }
    }
    return fmt::format("{} of {} missing{}", missing, all,
                       missing > 0 ? fmt::format(" (states{})", states) : "");
}

// What a cutscene that has no picture still waits for.
std::string FilesState(u64 cutscene) {
    static constexpr std::array<std::string_view, 9> Steps{"start",
                                                           "load",
                                                           "file asked for",
                                                           "file",
                                                           "characters asked for",
                                                           "sounds, effects, characters, textures",
                                                           "textures asked for",
                                                           "textures",
                                                           "all there"};
    const u64 data = ReadValue<u64>(cutscene, CutsceneData);
    if (data < 0x10000) {
        return "no data";
    }
    const u64 files = data + CutsceneFiles;
    if (!HasMemoryAccess(files, HasSounds + 1, MemoryProt::CpuRead)) {
        return "its data does not read";
    }
    const s32 step = ReadValue<s32>(files, FilesStep);
    const u64 effects = ReadValue<u64>(files, EffectFile);
    return fmt::format(
        "step {} ({}), file {}, motion {}, sounds {}, effects {}, outfit {}, parts {}, "
        "characters {}",
        step,
        step >= 0 && static_cast<size_t>(step) < Steps.size() ? Steps[static_cast<size_t>(step)]
                                                              : "?",
        StateOf(ReadValue<u64>(files, MainFile)), StateOf(ReadValue<u64>(files, MotionFile)),
        ReadValue<u8>(files, HasSounds) != 0 ? "asked for" : "none",
        effects >= 0x10000 ? StateOf(ReadValue<u64>(effects, 0x58)) : -1,
        ReadValue<u64>(files, OutfitFile) != 0 ? "asked for" : "none", ListState(files, PartList),
        ListState(files, CharacterList));
}

} // namespace

namespace Coop {

void NoteCutsceneOptions(bool options) {
    options_down.store(options, std::memory_order_relaxed);
}

void ForgetCutsceneLoad() {
    std::scoped_lock lock{load_wait_mutex};
    load_wait.Reset();
}

void WatchCutsceneLoad(u64 manager) {
    if (manager < 0x10000 || !HasMemoryAccess(manager, PlayingCount + 8, MemoryProt::CpuRead) ||
        ReadValue<u64>(manager, PlayingCount) == 0) {
        return;
    }
    const u64 list = ReadValue<u64>(manager, PlayingList);
    const u64 node = list >= 0x10000 ? ReadValue<u64>(list, 0) : 0;
    const u64 cutscene = node >= 0x10000 && node != list ? ReadValue<u64>(node, 0x10) : 0;
    if (cutscene < 0x10000 || !HasMemoryAccess(cutscene, CutsceneShows + 1, MemoryProt::CpuWrite)) {
        return;
    }
    const s64 now_ms = SteadyMilliseconds();
    const bool shows = (ReadValue<u8>(cutscene, CutsceneShows) & HasPicture) != 0;
    CutsceneLoadWait::Step step{};
    s64 waited = 0;
    {
        std::scoped_lock lock{load_wait_mutex};
        waited = load_wait.WaitedMs(now_ms);
        step = load_wait.Tick(shows, options_down.load(std::memory_order_relaxed), now_ms);
    }
    if (step == CutsceneLoadWait::Step::Go) {
        if (shows && waited > 2'000) {
            LOG_INFO(Debug, "Co-op cutscene: {} shows after {:.1f} s of loading",
                     ReadValue<s32>(cutscene, CutsceneId), waited / 1000.0);
        }
        return;
    }
    const std::string files = FilesState(cutscene);
    if (step == CutsceneLoadWait::Step::Report) {
        LOG_WARNING(Debug, "Co-op cutscene: {} is still black after {:.1f} s: {}",
                    ReadValue<s32>(cutscene, CutsceneId), waited / 1000.0, files);
        return;
    }
    WriteValue(cutscene, CutsceneOrders,
               static_cast<u8>(ReadValue<u8>(cutscene, CutsceneOrders) | EndOrder));
    LOG_ERROR(Debug, "Co-op cutscene: {} never loaded, ended after {:.1f} s of black: {}",
              ReadValue<s32>(cutscene, CutsceneId), waited / 1000.0, files);
}

} // namespace Coop

} // namespace Core::Bloodborne
