// SPDX-License-Identifier: GPL-2.0-or-later
#include "bbport_glitch_report.h"

#include <algorithm>
#include <array>
#include <atomic>
#include <chrono>
#include <cstdarg>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <deque>
#include <filesystem>
#include <mutex>
#include <thread>
#include <vector>
#include <miniz.h>
#include <sys/uio.h>
#include <unistd.h>
#include "../bbcoop.h"
#include "bbport_guest_hooks.h"
#include "bbport_null_tables.h"

extern "C" int runtime_memory_vma_info(uintptr_t address, int* prot, int* type, uintptr_t* end);

namespace BbGlitch {
namespace {
namespace fs = std::filesystem;
using Clock = std::chrono::steady_clock;

std::atomic<uint32_t> frames{0}, worst_us{0};
std::atomic<int64_t> message_until{0};
std::atomic<const char*> message{nullptr};
std::atomic<bool> busy{false};
std::mutex wanted_mutex;
std::string wanted_capture, wanted_picture;
std::mutex flight_mutex;
std::deque<std::string> flight; ///< the last ten minutes, a line a second
constexpr size_t FlightSeconds = 600;
constexpr char FlightHeader[] = "time,map,fps,worst_ms,gx_gpu_free_kib,gx_gpu_blocks,gx_cpu_free_kib,texture_"
                                "free_mib,model_free_mib,null_walks,draws_skipped,null_pointers,party\n";

bool Enabled() {
    static const bool on = [] {
        const char* env = std::getenv("BB_GLITCH_REPORT");
        return !(env && env[0] == '0');
    }();
    return on;
}

int64_t Ms() {
    return std::chrono::duration_cast<std::chrono::milliseconds>(Clock::now().time_since_epoch()).count();
}

void Say(const char* text, int seconds) {
    message.store(text);
    message_until.store(Ms() + seconds * 1000);
}

/// A copy of the process's own memory that does not fault on what is not there.
bool Copy(uint64_t address, void* to, size_t size) {
    iovec local{to, size}, remote{reinterpret_cast<void*>(address), size};
    return process_vm_readv(getpid(), &local, 1, &remote, 1, 0) == ssize_t(size);
}
uint64_t Read(uint64_t address) {
    uint64_t value = 0;
    return address >= 0x10000 && Copy(address, &value, sizeof(value)) ? value : 0;
}

constexpr uint64_t Image = 0x800000000;
struct Heaps {
    uint64_t gpu_free, gpu_blocks, cpu_free, textures_free, models_free;
};
/// The 1.09 eboot's heap objects (docs/BBPORT.md): the GX device's two, then textures and models.
Heaps ReadHeaps() {
    const uint64_t device = Read(Read(Image + 0x55406c8));
    const uint64_t gpu = device ? Read(device + 0xdc18) : 0, cpu = device ? Read(device + 0xdc10) : 0;
    return {gpu ? Read(gpu + 0x28) : 0, gpu ? Read(gpu + 0x30) : 0, cpu ? Read(cpu + 0x28) : 0,
            device ? Read(Image + 0x569cdd0 + 0xe0) : 0, device ? Read(Image + 0x569cf28 + 0x10) : 0};
}

std::string Format(const char* format, ...) {
    char line[512];
    va_list args;
    va_start(args, format);
    std::vsnprintf(line, sizeof(line), format, args);
    va_end(args);
    return line;
}

std::string Stamp(const char* format) {
    const std::time_t now = std::time(nullptr);
    std::tm parts{};
#ifdef _WIN32
    localtime_s(&parts, &now);
#else
    localtime_r(&now, &parts);
#endif
    char text[64];
    std::strftime(text, sizeof(text), format, &parts);
    return text;
}

std::string Party() {
    bbcoop_panel panel{};
    std::string out;
    if (bbcoop_party_panel(&panel)) {
        static constexpr const char* vitals[] = {"off", "up", "down", "dead", "spectating"};
        out = Format("me %s", vitals[std::clamp(panel.vital, 0, 4)]);
        for (int i = 0; i < std::min<int>(panel.member_count, BBCOOP_PANEL_MEMBERS); ++i) {
            const auto& m = panel.members[i];
            out += Format("; member %d %s %s hp %d/%d", i + 1, vitals[std::clamp(m.vital, 0, 4)],
                          m.here ? "here" : "elsewhere", m.hp, m.hp_max);
        }
    }
    return out;
}

void Recorder() {
    Alarm alarm;
    auto last = Clock::now();
    const char* trigger = std::getenv("BB_GLITCH_TRIGGER"); // the rig: a report once this file is there
    for (;;) {
        std::this_thread::sleep_for(std::chrono::seconds(1));
        const auto now = Clock::now();
        const double seconds = std::chrono::duration<double>(now - last).count();
        last = now;
        const Heaps h = ReadHeaps();
        const auto null = BbNullTables::Total();
        std::string line = Format("%s,%#x,%.1f,%.1f,%llu,%llu,%llu,%llu,%llu,%llu,%llu,%llu,",
                                  Stamp("%H:%M:%S").c_str(),
                                  bbcoop_current_map(), frames.exchange(0) / seconds, worst_us.exchange(0) / 1000.0,
                                  (unsigned long long)(h.gpu_free >> 10), (unsigned long long)h.gpu_blocks,
                                  (unsigned long long)(h.cpu_free >> 10), (unsigned long long)(h.textures_free >> 20),
                                  (unsigned long long)(h.models_free >> 20), (unsigned long long)null.null_root_walks,
                                  (unsigned long long)null.vertex_skips, (unsigned long long)null.game_pointers) +
                           Party() + "\n";
        {
            std::scoped_lock lock{flight_mutex};
            flight.push_back(std::move(line));
            if (flight.size() > FlightSeconds) {
                flight.pop_front();
            }
        }
        if (alarm.Take(null.vertex_skips, h.gpu_free, h.gpu_blocks != 0)) {
            Press("the game: draws without their tables, or no room left in the GX heap");
        }
        std::error_code ec;
        if (trigger && fs::remove(trigger, ec)) {
            Press("the rig");
        }
    }
}

fs::path LogFolder() {
    if (const char* log = std::getenv("BB_LOG_FILE"); log && log[0]) {
        return fs::path(log).parent_path();
    }
    const char* user = std::getenv("BB_USER_DIR");
    return fs::path(user && user[0] ? user : "user") / "log";
}

void Save(const fs::path& path, const std::string& text) {
    if (FILE* f = std::fopen(path.string().c_str(), "wb")) {
        std::fwrite(text.data(), 1, text.size(), f);
        std::fclose(f);
    }
}

/// The game's memory without its texture and model heaps: records of address, size and bytes, blocks
/// of zeros left out. Threads run on meanwhile: objects may be seen half changed.
uint64_t SaveMemory(const fs::path& path) {
    FILE* f = std::fopen(path.string().c_str(), "wb");
    if (!f) {
        return 0;
    }
    constexpr uint64_t Block = 1 << 16;
    std::vector<uint8_t> bytes(Block);
    static const std::vector<uint8_t> zeros(Block);
    uint64_t written = 0;
    const auto save = [&](uint64_t from, uint64_t to) {
        for (uint64_t at = from; at < to; at += Block) {
            const uint64_t size = std::min(Block, to - at);
            if (Copy(at, bytes.data(), size) && std::memcmp(bytes.data(), zeros.data(), size) != 0) {
                const uint64_t head[2] = {at, size};
                std::fwrite(head, 1, sizeof(head), f);
                written += std::fwrite(bytes.data(), 1, size, f);
            }
        }
    };
    save(Image + 0x5290000, Image + 0x5e20000); // the eboot's data
    for (uint64_t at = 0x1000000000; at < 0x1300000000;) {
        int prot = 0, type = -1;
        uintptr_t end = 0;
        if (!runtime_memory_vma_info(at, &prot, &type, &end) || end <= at) {
            at += 1 << 20;
            continue;
        }
        if (end - at < (700ull << 20)) { // textures and models: more
            save(at, end);
        }
        at = end;
    }
    std::fclose(f);
    return written;
}

void Pack(const fs::path& folder) {
    mz_zip_archive zip{};
    if (!mz_zip_writer_init_heap(&zip, 0, 1 << 20)) {
        return;
    }
    for (const char* name : {"picture.png", "state.txt", "flight.csv", "frame.txt", "draws.txt", "console.txt",
                             "shad_log.txt"}) {
        std::string text;
        if (FILE* f = std::fopen((folder / name).string().c_str(), "rb")) {
            std::array<char, 1 << 16> part;
            while (const size_t n = std::fread(part.data(), 1, part.size(), f)) {
                text.append(part.data(), n);
            }
            std::fclose(f);
            mz_zip_writer_add_mem(&zip, name, text.data(), text.size(), 6);
        }
    }
    void* data = nullptr;
    size_t size = 0;
    if (mz_zip_writer_finalize_heap_archive(&zip, &data, &size)) {
        Save(folder / "small.zip", {static_cast<const char*>(data), size});
        mz_free(data);
    }
    mz_zip_writer_end(&zip);
}

void Write(std::string why) {
    const fs::path logs = LogFolder(), folder = logs / ("glitch-" + Stamp("%Y%m%d-%H%M%S"));
    std::error_code ec;
    fs::create_directories(folder, ec);
    {
        std::scoped_lock lock{wanted_mutex};
        wanted_capture = wanted_picture = (folder / "").string();
        wanted_picture += "picture.png";
    }
    const Heaps h = ReadHeaps();
    const auto null = BbNullTables::Total();
    Save(folder / "state.txt",
         Format("Glitch report %s\nasked for by %s\nmap %#010x\nparty: %s\n", Stamp("%Y-%m-%d %H:%M:%S").c_str(),
                why.c_str(), bbcoop_current_map(), Party().c_str()) +
             Format("GX heap GPU-visible %llu bytes free, %llu blocks; CPU %llu bytes free\ntexture heap %llu "
                    "bytes free, model heap %llu bytes free\n",
                    (unsigned long long)h.gpu_free, (unsigned long long)h.gpu_blocks, (unsigned long long)h.cpu_free,
                    (unsigned long long)h.textures_free, (unsigned long long)h.models_free) +
             Format("table walks with a null root %llu, draws skipped %llu, null pointers from the game %llu\n",
                    (unsigned long long)null.null_root_walks, (unsigned long long)null.vertex_skips,
                    (unsigned long long)null.game_pointers));
    // The newest two keep their memory: it is most of a report's size.
    std::vector<fs::path> old;
    for (const auto& entry : fs::directory_iterator(logs, ec)) {
        if (entry.path().filename().string().starts_with("glitch-") && fs::exists(entry.path() / "memory.bin", ec)) {
            old.push_back(entry.path() / "memory.bin");
        }
    }
    std::ranges::sort(old);
    for (size_t i = 0; i + 1 < old.size(); ++i) {
        fs::remove(old[i], ec);
    }
    const auto begin = Clock::now();
    const auto space = fs::space(logs, ec);
    const uint64_t memory = !ec && space.available > (8ull << 30) ? SaveMemory(folder / "memory.bin") : 0;
    std::string recorded = FlightHeader;
    {
        std::scoped_lock lock{flight_mutex};
        for (const auto& line : flight) {
            recorded += line;
        }
    }
    Save(folder / "flight.csv", recorded);
    std::printf("Glitch report (%s): %llu MiB of memory in %.1f s, in %s\n", why.c_str(),
                (unsigned long long)(memory >> 20), std::chrono::duration<double>(Clock::now() - begin).count(),
                folder.string().c_str());
    std::fflush(stdout);
    // The picture and the draws come from the next frames, on their own threads.
    const auto there = [&](const char* name) { return fs::exists(folder / name, ec); };
    for (int i = 0; i < 80 && !(there("picture.png") && there("draws.txt") && there("gpu.bin")); ++i) {
        std::this_thread::sleep_for(std::chrono::milliseconds(100));
    }
    std::this_thread::sleep_for(std::chrono::milliseconds(300));
    for (const char* name : {"console.txt", "shad_log.txt"}) {
        fs::copy_file(logs / name, folder / name, fs::copy_options::overwrite_existing, ec);
    }
    Pack(folder);
    Say("Glitch report saved (user/log)", 5);
    busy.store(false);
}
} // namespace

void OnFlip() {
    if (!Enabled()) {
        return;
    }
    static Clock::time_point last = Clock::now();
    const auto now = Clock::now();
    const auto us = uint32_t(std::chrono::duration_cast<std::chrono::microseconds>(now - last).count());
    last = now;
    frames.fetch_add(1, std::memory_order_relaxed);
    if (us > worst_us.load(std::memory_order_relaxed)) {
        worst_us.store(us, std::memory_order_relaxed);
    }
    static const bool started = [] {
        std::thread(Recorder).detach();
        return true;
    }();
    (void)started;
}

void Press(const char* why) {
    if (!Enabled() || busy.exchange(true)) {
        return;
    }
    Say("Saving a glitch report...", 30);
    std::thread(Write, std::string(why)).detach();
}

std::string TakeCapture() {
    std::scoped_lock lock{wanted_mutex};
    return std::exchange(wanted_capture, {});
}

std::string TakePicture() {
    std::scoped_lock lock{wanted_mutex};
    return std::exchange(wanted_picture, {});
}

const char* Message() {
    return Ms() < message_until.load() ? message.load() : nullptr;
}

} // namespace BbGlitch
