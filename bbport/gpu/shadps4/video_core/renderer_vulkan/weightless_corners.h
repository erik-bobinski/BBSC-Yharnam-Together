// SPDX-License-Identifier: GPL-2.0-or-later
// bbport: corners of a model that hang on no bone. No game, Vulkan or port headers:
// bbport/tests/test_weightless_corners.cpp checks it alone.
#pragma once

#include <algorithm>
#include <cstdint>
#include <cstring>
#include <vector>

namespace Vulkan {

/// Cloth pieces of the game's models can have corners without any bone weight (Lady Maria's hair
/// ribbon: 513 of 541): the cloth's physics always place them. A character drawn without its
/// physics goes through the bones instead, with weights x 1 / max(0.001, their sum): these corners
/// land on the world's zero point, and the ribbon becomes strips across the room (2026-12-27).
/// This takes the 0.001 out of a vertex shader (max(sum, sum)): 0 x 1/0 is no number, and a
/// triangle with such a corner is not drawn. Nothing changes for a corner with weights.
/// The shaders promise the driver to keep NaN and infinity (SignedZeroInfNanPreserve); one
/// without that promise is left alone. Returns whether something was changed.
inline bool HideWeightlessCorners(std::vector<std::uint32_t>& spv) {
    constexpr std::uint32_t Header = 5, Smallest = 0x3a83126f; // 0.001f
    constexpr std::uint32_t ExtInstImport = 11, ExtInst = 12, ExecutionMode = 16, Constant = 43,
                            FDiv = 136;
    constexpr std::uint32_t FMax = 40, NMax = 80, SignedZeroInfNanPreserve = 4461;
    struct Max {
        std::uint32_t result, constant_at, sum;
    };
    std::vector<std::uint32_t> constants;
    std::vector<Max> maxima;
    std::uint32_t glsl = 0;
    bool keeps_nan = false, changed = false;
    const auto is_constant = [&](std::uint32_t id) {
        return std::find(constants.begin(), constants.end(), id) != constants.end();
    };
    for (std::size_t at = Header; at < spv.size();) {
        const std::uint32_t op = spv[at] & 0xffff, words = spv[at] >> 16;
        if (words == 0 || at + words > spv.size()) {
            return changed; // damaged: for the driver to refuse
        }
        const std::uint32_t* w = spv.data() + at;
        if (op == ExtInstImport && words >= 6 &&
            std::memcmp(w + 2, "GLSL.std.450", sizeof("GLSL.std.450")) == 0) {
            glsl = w[1];
        } else if (op == ExecutionMode && words == 4 && w[2] == SignedZeroInfNanPreserve &&
                   w[3] == 32) {
            keeps_nan = true;
        } else if (op == Constant && words == 4 && w[3] == Smallest) {
            constants.push_back(w[2]);
        } else if (op == ExtInst && words == 7 && glsl != 0 && w[3] == glsl &&
                   (w[4] == FMax || w[4] == NMax) && is_constant(w[5]) != is_constant(w[6])) {
            const std::uint32_t constant = is_constant(w[5]) ? 5 : 6;
            maxima.push_back({w[2], static_cast<std::uint32_t>(at + constant), w[11 - constant]});
        } else if (op == FDiv && words == 5 && keeps_nan) {
            for (const Max& max : maxima) {
                if (max.result == w[4]) {
                    spv[max.constant_at] = max.sum;
                    changed = true;
                }
            }
        }
        at += words;
    }
    return changed;
}

} // namespace Vulkan
