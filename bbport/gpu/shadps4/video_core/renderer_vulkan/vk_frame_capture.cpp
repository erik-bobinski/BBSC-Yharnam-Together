// SPDX-License-Identifier: GPL-2.0-or-later
#include "video_core/renderer_vulkan/vk_frame_capture.h"

#include <algorithm>
#include <cstdlib>
#include <ctime>
#include <deque>
#include <filesystem>
#include <format>
#include <mutex>
#include <thread>
#include <unordered_map>
#include <unordered_set>
#include <utility>

#include <xxhash.h>

#include "bbport_glitch_report.h"
#include "video_core/renderer_vulkan/vk_common.h"
#include "video_core/texture_cache/image_info.h"

namespace Vulkan {

namespace {

struct Target {
    VAddr address{};
    vk::Format format{};
    u32 width{}, height{};
    bool operator==(const Target&) const = default;
};

struct Entry {
    bool compute{};
    std::vector<Target> colors;
    Target depth;
    u32 draws{};
    u64 indices{};
    std::vector<u64> shaders; ///< vs/ps pairs (graphics) or cs (compute), first few
    std::vector<std::pair<Target, bool>> sampled; ///< textures (false) and storage images (true)
    std::string note;
    std::vector<std::string> buffers; ///< dumped constants, per draw
};

// GPU thread only.
std::vector<Entry> entries;
std::vector<std::pair<Target, bool>> pending_sampled;
std::vector<std::string> pending_buffers;

/// A glitch report's capture: a line per draw in draws.txt, its buffers' memory in draws.bin as
/// records of address, size and bytes (memory.bin's format), each 4 KiB page once: a model's
/// vertices are bound several times over, an attribute each. Of ReportFrames frames in a row, as a
/// broken picture may flicker: draws-2.txt and draws-2.bin on, where the .bin has only the pages
/// that are not as the frame before had them.
struct FullCapture {
    std::string folder; ///< empty: none
    u32 frame{1};
    std::string text, pending;
    std::deque<std::vector<u8>> chunks; ///< the .bin: hundreds of MiB, which one vector would copy as it grows
    u64 size{};
    std::unordered_set<u64> pages; ///< looked at for this frame
    std::unordered_map<u64, u64> written; ///< each page's hash as last written, this frame or before
    u32 draws{};
    u64 own{1};
};
FullCapture full;
constexpr u64 MaxFullBytes = 512ull << 20, MaxBufferBytes = 8ull << 20;
constexpr u32 ReportFrames = 3;

void Record(u64 address, const void* data, u64 size) {
    constexpr u64 Chunk = 16ull << 20;
    const u64 head[2] = {address, size};
    if (full.chunks.empty() || full.chunks.back().size() + sizeof(head) + size > Chunk) {
        full.chunks.emplace_back().reserve(Chunk);
    }
    auto& bytes = full.chunks.back();
    const auto* from = static_cast<const u8*>(data);
    bytes.insert(bytes.end(), reinterpret_cast<const u8*>(head), reinterpret_cast<const u8*>(head) + sizeof(head));
    bytes.insert(bytes.end(), from, from + size);
    full.size += sizeof(head) + size;
}

/// Keeps `size` bytes of the game's memory at `address`; what draws.txt says of it: nothing, or
/// why it is not all there.
const char* Keep(VAddr address, u64 size) {
    constexpr u64 Page = 4096;
    if (address == 0 || size == 0) {
        return " none";
    }
    const u64 kept = std::min(size, MaxBufferBytes);
    for (u64 page = address / Page; page <= (address + kept - 1) / Page; ++page) {
        if (full.pages.contains(page)) {
            continue;
        }
        if (full.size + Page > MaxFullBytes) {
            return " full";
        }
        full.pages.insert(page);
        const auto* data = reinterpret_cast<const char*>(page * Page);
        const u64 hash = XXH3_64bits(data, Page);
        const auto [known, fresh] = full.written.try_emplace(page, hash);
        if (fresh || std::exchange(known->second, hash) != hash) {
            Record(page * Page, data, Page);
        }
    }
    return kept < size ? " cut" : "";
}

/// "draws.txt" of the first frame, "draws-2.txt" of the second.
std::string FrameName(const char* name, u32 frame, const char* end) {
    return frame == 1 ? std::format("{}{}", name, end) : std::format("{}-{}{}", name, frame, end);
}

void WriteFull() {
    // Hundreds of MiB: not on the GPU thread. The next frame's starts from this one's pages.
    FullCapture next{.folder = full.folder, .frame = full.frame + 1, .written = std::move(full.written)};
    std::thread([capture = std::exchange(full, std::move(next))] {
        const std::string text = FrameName("draws", capture.frame, ".txt"), part = text + ".tmp";
        if (FILE* f = std::fopen((capture.folder + FrameName("draws", capture.frame, ".bin")).c_str(), "wb")) {
            for (const auto& bytes : capture.chunks) {
                std::fwrite(bytes.data(), 1, bytes.size(), f);
            }
            std::fclose(f);
        }
        if (FILE* f = std::fopen((capture.folder + part).c_str(), "wb")) {
            std::fwrite(capture.text.data(), 1, capture.text.size(), f);
            std::fclose(f);
        }
        // Whole under its name: the report waits for it.
        std::error_code ec;
        std::filesystem::rename(capture.folder + part, capture.folder + text, ec);
        std::printf("Frame capture: frame %u, %u draws, %zu MiB of their buffers\n", capture.frame, capture.draws,
                    size_t(capture.size >> 20));
    }).detach();
}

void AddBuffers(Entry& entry) {
    // Constants of full-screen passes (post-processing: camera matrices) and of the first draw
    // of each geometry pass.
    if (entry.draws <= 4) {
        for (auto& b : pending_buffers) {
            entry.buffers.push_back(std::move(b));
        }
    }
    pending_buffers.clear();
}
bool pass_open = false;
std::mutex full_mutex;
std::string full_wanted; ///< the folder of the capture that starts with the next frame
std::mutex display_mutex;
std::vector<VAddr> display_buffers;
// bbport: read on every draw; the game registers a handful of display buffers once.
std::array<std::atomic<VAddr>, 16> display_list{};
std::atomic<u32> display_count{0};

Target ToTarget(const VideoCore::ImageInfo& info) {
    return {info.guest_address, info.pixel_format, info.size.width, info.size.height};
}

std::string Describe(const Target& t) {
    if (!t.address) {
        return "-";
    }
    return std::format("{:#x} {} {}x{}", t.address, vk::to_string(t.format), t.width, t.height);
}

void AddSampled(Entry& entry) {
    for (const auto& s : pending_sampled) {
        if (entry.sampled.size() < 32 &&
            std::ranges::find(entry.sampled, s) == entry.sampled.end()) {
            entry.sampled.push_back(s);
        }
    }
    pending_sampled.clear();
}

void AddShader(Entry& entry, u64 hash) {
    if (entry.shaders.size() < 8 && std::ranges::find(entry.shaders, hash) == entry.shaders.end()) {
        entry.shaders.push_back(hash);
    }
}

void Write(VAddr presented) {
    const char* dir = std::getenv("BB_CAPTURE_DIR");
    const std::string path =
        !full.folder.empty()
            ? full.folder + FrameName("frame", full.frame, ".txt")
            : std::format("{}/frame_{}.txt", dir ? dir : ".", static_cast<long long>(std::time(nullptr)));
    FILE* f = std::fopen(path.c_str(), "w");
    if (!f) {
        std::printf("Frame capture: cannot write %s\n", path.c_str());
        return;
    }
    std::fprintf(f, "presented buffer %#llx\n", static_cast<unsigned long long>(presented));
    u32 index = 0;
    for (const auto& e : entries) {
        if (e.compute) {
            std::fprintf(f, "\n#%u COMPUTE dispatches %u, cs", index++, e.draws);
        } else {
            std::fprintf(f, "\n#%u PASS draws %u (indices %llu), vs/ps", index++, e.draws,
                         static_cast<unsigned long long>(e.indices));
        }
        for (const u64 h : e.shaders) {
            std::fprintf(f, " %016llx", static_cast<unsigned long long>(h));
        }
        std::fprintf(f, "\n");
        for (size_t i = 0; i < e.colors.size(); ++i) {
            std::fprintf(f, "  color%zu %s\n", i, Describe(e.colors[i]).c_str());
        }
        if (!e.compute) {
            std::fprintf(f, "  depth  %s\n", Describe(e.depth).c_str());
        }
        for (const auto& [t, storage] : e.sampled) {
            std::fprintf(f, "  %s %s\n", storage ? "writes " : "samples", Describe(t).c_str());
        }
        if (!e.note.empty()) {
            std::fprintf(f, "  note: %s\n", e.note.c_str());
        }
        for (const auto& b : e.buffers) {
            std::fprintf(f, "%s\n", b.c_str());
        }
    }
    std::fclose(f);
    std::printf("Frame capture: %zu passes written to %s\n", entries.size(), path.c_str());
}

} // namespace

void FrameCapture::OnFlip(VAddr presented_address) {
    last_presented.store(presented_address, std::memory_order_relaxed);
    flips.fetch_add(1, std::memory_order_release);
    BbGlitch::OnFlip();
    if (state.load(std::memory_order_relaxed) == Idle) {
        if (std::string folder = BbGlitch::TakeCapture(); !folder.empty()) {
            std::scoped_lock lk{full_mutex};
            full_wanted = std::move(folder);
            state.store(Armed, std::memory_order_release);
        }
    }
    static const char* trigger = std::getenv("BB_CAPTURE_TRIGGER");
    if (trigger && state.load(std::memory_order_relaxed) == Idle &&
        std::filesystem::exists(trigger)) {
        std::error_code ec;
        std::filesystem::remove(trigger, ec);
        state.store(Armed, std::memory_order_release);
        std::printf("Frame capture: armed\n");
    }
}

void FrameCapture::Poll() {}

bool FrameCapture::IsDisplayBuffer(VAddr address) {
    const u32 count = display_count.load(std::memory_order_acquire);
    for (u32 i = 0; i < count; ++i) {
        if (display_list[i].load(std::memory_order_relaxed) == address) {
            return true;
        }
    }
    if (count < display_list.size()) {
        return false;
    }
    std::scoped_lock lk{display_mutex};
    return std::ranges::find(display_buffers, address) != display_buffers.end();
}

void FrameCapture::AddDisplayBuffer(VAddr address) {
    std::scoped_lock lk{display_mutex};
    if (std::ranges::find(display_buffers, address) == display_buffers.end()) {
        display_buffers.push_back(address);
        const u32 count = display_count.load(std::memory_order_relaxed);
        if (count < display_list.size()) {
            display_list[count].store(address, std::memory_order_relaxed);
            display_count.store(count + 1, std::memory_order_release);
        }
    }
}

void FrameCapture::BeginPass(const VideoCore::ImageInfo* const* colors, u32 num_colors,
                             const VideoCore::ImageInfo* depth) {
    std::vector<Target> targets;
    bool display = false;
    {
        std::scoped_lock lk{display_mutex};
        for (u32 i = 0; i < num_colors; ++i) {
            targets.push_back(colors[i] ? ToTarget(*colors[i]) : Target{});
            display |= colors[i] && std::ranges::find(display_buffers, colors[i]->guest_address) !=
                                        display_buffers.end();
        }
    }
    // Frame boundaries in the command stream: the pass that writes a display buffer.
    const bool new_pass = !(pass_open && !entries.empty() && !entries.back().compute &&
                            entries.back().colors == targets);
    if (display && new_pass) {
        if (state.load(std::memory_order_relaxed) == Recording) {
            Write(last_presented.load(std::memory_order_relaxed));
            bool more = false;
            if (!full.folder.empty()) {
                WriteFull();
                more = full.frame <= ReportFrames;
            }
            if (!more) {
                full = {};
                entries.clear();
                pending_sampled.clear();
                pending_buffers.clear();
                state.store(Idle, std::memory_order_release);
                return;
            }
            pass_open = false; // this pass starts the next frame
        }
        entries.clear();
        pending_sampled.clear();
        pending_buffers.clear();
        pass_open = false;
        if (full.folder.empty()) {
            std::scoped_lock lk{full_mutex};
            full = {.folder = std::exchange(full_wanted, {})};
        }
        state.store(Recording, std::memory_order_release);
    }
    if (state.load(std::memory_order_relaxed) != Recording) {
        pending_sampled.clear();
        pending_buffers.clear();
        return;
    }
    const Target d = depth ? ToTarget(*depth) : Target{};
    if (pass_open && !entries.empty() && !entries.back().compute &&
        entries.back().colors == targets && entries.back().depth == d) {
        return;
    }
    entries.push_back({.compute = false, .colors = std::move(targets), .depth = d});
    pass_open = true;
}

void FrameCapture::Draw(u64 vs_hash, u64 ps_hash, u32 num_indices, u32 num_instances) {
    if (state.load(std::memory_order_relaxed) != Recording || entries.empty() ||
        entries.back().compute) {
        return;
    }
    auto& e = entries.back();
    ++e.draws;
    e.indices += u64(num_indices) * std::max(num_instances, 1u);
    AddShader(e, vs_hash);
    AddShader(e, ps_hash);
    if (!full.folder.empty()) {
        full.text += std::format("draw {} pass {} vs {:016x} ps {:016x} indices {} instances {}{}\n", full.draws++,
                                 entries.size() - 1, vs_hash, ps_hash, num_indices, num_instances,
                                 std::exchange(full.pending, {}));
        for (const auto& [target, storage] : pending_sampled) {
            full.text += "  tex " + Describe(target) + "\n";
        }
    }
    AddSampled(e);
    AddBuffers(e);
}

void FrameCapture::Dispatch(u64 cs_hash, u32 x, u32 y, u32 z) {
    if (state.load(std::memory_order_relaxed) != Recording) {
        pending_sampled.clear();
        pending_buffers.clear();
        return;
    }
    if (!entries.empty() && entries.back().compute && !entries.back().shaders.empty() &&
        entries.back().shaders[0] == cs_hash) {
        ++entries.back().draws;
    } else {
        entries.push_back({.compute = true, .draws = 1, .shaders = {cs_hash}});
        entries.back().note = std::format("groups {}x{}x{}", x, y, z);
    }
    AddSampled(entries.back());
    AddBuffers(entries.back());
    pass_open = false;
}

void FrameCapture::Buffer(u64 stage_hash, u32 slot, VAddr address, const void* data, u64 size) {
    if (!full.folder.empty()) {
        // Constants the renderer makes itself have no address in the game: the draw's own record,
        // at the number after '#'.
        full.pending += std::format("\n  buf {:016x} slot {} {:#x} size {}", stage_hash, slot, address, size);
        if (address != 0) {
            full.pending += Keep(address, std::min<u64>(size, 64 << 10));
        } else if (data && size != 0) {
            full.pending += std::format(" #{}", full.own);
            Record(full.own++, data, std::min<u64>(size, 64 << 10));
        }
    }
    const u64 bytes = std::min<u64>(size, 1024) & ~u64(3);
    std::string out = std::format("  buffer stage {:016x} slot {} at {:#x} size {}:", stage_hash,
                                  slot, address, size);
    const auto* words = static_cast<const float*>(data);
    for (u64 i = 0; i < bytes / 4; ++i) {
        if (i % 8 == 0) {
            out += std::format("\n    [{:3}]", i);
        }
        out += std::format(" {:12.6g}", words[i]);
    }
    pending_buffers.push_back(std::move(out));
}

void FrameCapture::Sampled(const VideoCore::ImageInfo& info, bool storage) {
    if (pending_sampled.size() < 64) {
        pending_sampled.emplace_back(ToTarget(info), storage);
    }
}

bool FrameCapture::Full() {
    return Active() && !full.folder.empty();
}

std::string FrameCapture::GpuFile() {
    return full.folder + FrameName("gpu", full.frame, ".bin");
}

void FrameCapture::Vertices(u32 slot, VAddr address, u32 stride, u32 records, u64 size) {
    full.pending += std::format("\n  vb {} {:#x} stride {} records {}", slot, address, stride, records) +
                    Keep(address, size);
}

void FrameCapture::Indices(VAddr address, u32 count, u32 index_size, u64 size) {
    full.pending += std::format("\n  ib {:#x} count {} bytes {}", address, count, index_size) + Keep(address, size);
}

void FrameCapture::Note(const char* text) {
    if (!entries.empty()) {
        entries.back().note += text;
    }
}

} // namespace Vulkan
