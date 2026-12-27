// SPDX-License-Identifier: GPL-2.0-or-later
// bbport: what happens to an image FindImage has to replace because it has too few mips or layers
// for the one now asked for at its address. Pure: no Vulkan, tests/test_texture_gc.cpp.
#pragma once

namespace VideoCore {

struct ReplacedImage {
    bool gpu_valid = false;         ///< Image::HasGpuValidData: the GPU's copy is the current one
    bool same_size = false;         ///< width, height and depth
    bool same_type = false;
    bool same_samples = false;
    bool compatible_format = false; ///< IsVulkanFormatCompatible
    int view_mip = -1;              ///< where the overlap resolved into the old image, -1: itself
    int view_slice = -1;
};

/// True when the replacement takes over what the GPU drew into the old image. Such an image was
/// never written back: made again from guest memory, its replacement showed that memory's leftovers
/// (rainbow tiles on enemies being hit; the blood on them is drawn into 256x256 images). An image
/// the CPU wrote since (gpu_valid is false), or another picture's, is made again from guest memory.
constexpr bool KeepsReplacedContents(const ReplacedImage& old) {
    return old.gpu_valid && old.same_size && old.same_type && old.same_samples &&
           old.compatible_format && old.view_mip <= 0 && old.view_slice <= 0;
}

} // namespace VideoCore
