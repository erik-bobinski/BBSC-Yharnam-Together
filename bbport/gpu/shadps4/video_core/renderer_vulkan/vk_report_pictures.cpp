// SPDX-License-Identifier: GPL-2.0-or-later
#include "video_core/renderer_vulkan/vk_report_pictures.h"

#include <algorithm>
#include <array>
#include <atomic>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <filesystem>
#include <memory>
#include <set>
#include <span>
#include <thread>
#include <utility>

#include <vk_mem_alloc.h>

#include "bbport_glitch_report.h"
#include "bbport_jpeg.h"
#include "video_core/renderer_vulkan/vk_instance.h"
#include "video_core/renderer_vulkan/vk_scheduler.h"

namespace Vulkan {
namespace {
/// Pictures in one host buffer, `count` of up to `width` x `height`, the oldest overwritten.
struct Ring {
    struct Slot {
        std::int64_t ms = 0;
        int width = 0, height = 0;
        std::atomic<bool> ready{false}; ///< the GPU has written it
    };
    const int width, height, count;
    VmaAllocator allocator{};
    VkBuffer buffer{};
    VmaAllocation allocation{};
    VmaAllocationInfo info{};
    std::unique_ptr<Slot[]> slots;
    int next = 0;

    Ring(int width_, int height_, int count_) : width{width_}, height{height_}, count{count_} {}
    ~Ring() {
        if (buffer) {
            vmaDestroyBuffer(allocator, buffer, allocation);
        }
    }
    bool Make(VmaAllocator from) {
        allocator = from;
        slots = std::make_unique<Slot[]>(count);
        const VkBufferCreateInfo buffer_ci{.sType = VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO,
                                           .size = VkDeviceSize(Size()) * count,
                                           .usage = VK_BUFFER_USAGE_TRANSFER_DST_BIT};
        const VmaAllocationCreateInfo alloc_ci{
            .flags = VMA_ALLOCATION_CREATE_MAPPED_BIT | VMA_ALLOCATION_CREATE_HOST_ACCESS_RANDOM_BIT,
            .usage = VMA_MEMORY_USAGE_AUTO_PREFER_HOST};
        return vmaCreateBuffer(allocator, &buffer_ci, &alloc_ci, &buffer, &allocation, &info) == VK_SUCCESS;
    }
    size_t Size() const {
        return size_t(width) * height * 4;
    }
};

// The present thread's, but for what Save reads while `held`.
std::shared_ptr<Ring> history, burst;
VkImage small_image{};
VmaAllocation small_allocation{};
bool failed = false;
std::int64_t last_ms = 0;
std::atomic<bool> held{false};        ///< a report reads the history: nothing new goes in
std::atomic<int> burst_left{0};       ///< frames still to keep for it
std::atomic<int> recording{0};        ///< Record() is past its look at `held`

std::int64_t NowMs() {
    return std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::steady_clock::now().time_since_epoch())
        .count();
}

bool MakeImage(const Instance& instance, vk::Format format) {
    // The frame's own encoding: a blit between an sRGB and a plain format would change the values.
    const bool srgb = format == vk::Format::eB8G8R8A8Srgb || format == vk::Format::eR8G8B8A8Srgb;
    const VkImageCreateInfo image_ci{
        .sType = VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO,
        .imageType = VK_IMAGE_TYPE_2D,
        .format = srgb ? VK_FORMAT_B8G8R8A8_SRGB : VK_FORMAT_B8G8R8A8_UNORM,
        .extent = {u32(ReportPictures::BurstWidth), u32(ReportPictures::BurstHeight), 1},
        .mipLevels = 1,
        .arrayLayers = 1,
        .samples = VK_SAMPLE_COUNT_1_BIT,
        .tiling = VK_IMAGE_TILING_OPTIMAL,
        .usage = VK_IMAGE_USAGE_TRANSFER_DST_BIT | VK_IMAGE_USAGE_TRANSFER_SRC_BIT,
    };
    const VmaAllocationCreateInfo alloc_ci{.usage = VMA_MEMORY_USAGE_AUTO_PREFER_DEVICE};
    return vmaCreateImage(instance.GetAllocator(), &image_ci, &alloc_ci, &small_image, &small_allocation, nullptr) ==
           VK_SUCCESS;
}

void Copy(Scheduler& scheduler, vk::CommandBuffer cmdbuf, vk::Image from, u32 width, u32 height,
          const std::shared_ptr<Ring>& ring) {
    const int index = std::exchange(ring->next, (ring->next + 1) % ring->count);
    auto& slot = ring->slots[index];
    slot.ready.store(false);
    slot.ms = NowMs();
    // The whole frame, in its own shape.
    const double scale = std::min({double(ring->width) / width, double(ring->height) / height, 1.0});
    slot.width = std::max(1, int(width * scale));
    slot.height = std::max(1, int(height * scale));
    const vk::ImageSubresourceRange range{vk::ImageAspectFlagBits::eColor, 0, 1, 0, 1};
    const vk::ImageSubresourceLayers layers{vk::ImageAspectFlagBits::eColor, 0, 0, 1};
    const auto transition = [&](vk::AccessFlags before, vk::AccessFlags after, vk::ImageLayout old, vk::ImageLayout now) {
        const vk::ImageMemoryBarrier barrier{.srcAccessMask = before,
                                             .dstAccessMask = after,
                                             .oldLayout = old,
                                             .newLayout = now,
                                             .srcQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED,
                                             .dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED,
                                             .image = small_image,
                                             .subresourceRange = range};
        cmdbuf.pipelineBarrier(vk::PipelineStageFlagBits::eTransfer, vk::PipelineStageFlagBits::eTransfer, {}, {}, {},
                               barrier);
    };
    transition(vk::AccessFlagBits::eTransferRead, vk::AccessFlagBits::eTransferWrite, vk::ImageLayout::eUndefined,
               vk::ImageLayout::eTransferDstOptimal);
    cmdbuf.blitImage(from, vk::ImageLayout::eTransferSrcOptimal, small_image, vk::ImageLayout::eTransferDstOptimal,
                     vk::ImageBlit{.srcSubresource = layers,
                                   .srcOffsets = {{vk::Offset3D{0, 0, 0}, vk::Offset3D{s32(width), s32(height), 1}}},
                                   .dstSubresource = layers,
                                   .dstOffsets = {{vk::Offset3D{0, 0, 0}, vk::Offset3D{slot.width, slot.height, 1}}}},
                     vk::Filter::eLinear);
    transition(vk::AccessFlagBits::eTransferWrite, vk::AccessFlagBits::eTransferRead,
               vk::ImageLayout::eTransferDstOptimal, vk::ImageLayout::eTransferSrcOptimal);
    cmdbuf.copyImageToBuffer(small_image, vk::ImageLayout::eTransferSrcOptimal, ring->buffer,
                             vk::BufferImageCopy{.bufferOffset = ring->Size() * index,
                                                 .bufferRowLength = u32(ring->width),
                                                 .bufferImageHeight = u32(ring->height),
                                                 .imageSubresource = layers,
                                                 .imageExtent = {u32(slot.width), u32(slot.height), 1}});
    const vk::MemoryBarrier to_host{.srcAccessMask = vk::AccessFlagBits::eTransferWrite,
                                    .dstAccessMask = vk::AccessFlagBits::eHostRead};
    cmdbuf.pipelineBarrier(vk::PipelineStageFlagBits::eTransfer, vk::PipelineStageFlagBits::eHost, {}, to_host, {}, {});
    scheduler.DeferPriorityOperation([ring, index] { ring->slots[index].ready.store(true); });
}

int Write(const Ring& ring, const std::string& folder, std::int64_t pressed_ms, int quality) {
    std::error_code ec;
    std::filesystem::create_directories(folder, ec);
    vmaInvalidateAllocation(ring.allocator, ring.allocation, 0, VK_WHOLE_SIZE);
    int written = 0;
    std::set<std::int64_t> named;
    for (int i = 0; i < ring.count; ++i) {
        const auto& slot = ring.slots[i];
        if (!slot.ready.load()) {
            continue;
        }
        const auto* pixels = static_cast<const std::uint8_t*>(ring.info.pMappedData) + ring.Size() * i;
        const std::string jpeg =
            BbJpeg::Encode(pixels, slot.width, slot.height, size_t(ring.width) * 4, true, quality);
        // The folder lists them in order: -29.500 to -0.012, then +0.001.
        char name[48];
        auto off = slot.ms - pressed_ms;
        while (!named.insert(off).second) { // two frames in a millisecond
            ++off;
        }
        std::snprintf(name, sizeof(name), "%c%06.3fs.jpg", off < 0 ? '-' : '+', double(std::abs(off)) / 1000.0);
        if (FILE* f = std::fopen((folder + name).c_str(), "wb")) {
            written += std::fwrite(jpeg.data(), 1, jpeg.size(), f) == jpeg.size();
            std::fclose(f);
        }
    }
    return written;
}
} // namespace

void ReportPictures::Record(const Instance& instance, Scheduler& scheduler, vk::CommandBuffer cmdbuf, vk::Image image,
                            u32 width, u32 height, vk::Format format) {
    if (failed || width == 0 || height == 0 || !BbGlitch::Enabled()) {
        return;
    }
    recording.store(1);
    if (!held.load()) {
        if (const auto now = NowMs(); now - last_ms >= HistoryEveryMs) {
            last_ms = now;
            if (!history) {
                history = std::make_shared<Ring>(HistoryWidth, HistoryHeight, HistoryCount);
                failed = !history->Make(instance.GetAllocator()) || !MakeImage(instance, format);
            }
            if (!failed) {
                Copy(scheduler, cmdbuf, image, width, height, history);
            }
        }
    } else if (burst_left.load() > 0 && small_image) {
        if (!burst) {
            burst = std::make_shared<Ring>(BurstWidth, BurstHeight, BurstCount);
            if (!burst->Make(instance.GetAllocator())) {
                burst_left.store(0);
            }
        }
        if (burst_left.load() > 0) {
            Copy(scheduler, cmdbuf, image, width, height, burst);
            burst_left.fetch_sub(1);
        }
    }
    recording.store(0);
}

void ReportPictures::Start() {
    burst_left.store(BurstCount);
    held.store(true);
}

int ReportPictures::Save(const std::string& folder, std::int64_t pressed_ms, int wait_ms) {
    // A game that stopped presenting never brings the frames: what there is goes in.
    const auto until = NowMs() + wait_ms;
    while (burst_left.load() > 0 && NowMs() < until) {
        std::this_thread::sleep_for(std::chrono::milliseconds(20));
    }
    burst_left.store(0);
    for (int i = 0; i < 100 && recording.load() != 0; ++i) {
        std::this_thread::sleep_for(std::chrono::milliseconds(5));
    }
    const auto frames = std::exchange(burst, nullptr);
    for (int i = 0; frames && i < 50 && !std::ranges::all_of(std::span{frames->slots.get(), size_t(frames->count)},
                                                            [](const auto& slot) { return slot.ms == 0 || slot.ready.load(); });
         ++i) {
        std::this_thread::sleep_for(std::chrono::milliseconds(20));
    }
    int written = 0;
    if (history && history->buffer) {
        written += Write(*history, folder + "before/", pressed_ms, 75);
    }
    if (frames && frames->buffer) {
        written += Write(*frames, folder + "after/", pressed_ms, 85);
    }
    held.store(false);
    return written;
}

} // namespace Vulkan
