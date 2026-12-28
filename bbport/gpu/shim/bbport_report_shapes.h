// SPDX-License-Identifier: GPL-2.0-or-later
// bbport: a bug report's shapes.txt: the triangles of its frame that are far longer than the rest of
// their model, and which corner of them is far off. The vertices themselves are hundreds of MB
// (draws.bin, gpu.bin) and stay on the player's PC, so what a report is sent without says itself
// whether a corner was wrong in the game's own memory or only on the GPU (2026-12-27: two strips
// from a boss's scarf down to the floor, on one of two PCs, and nothing in small.zip to tell why).
// No game, Vulkan or port headers: bbport/tests/test_bug_report.cpp checks it alone.
#pragma once

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <map>
#include <optional>
#include <set>
#include <string>
#include <utility>
#include <vector>

namespace BbReport {

/// draws.bin or gpu.bin: records of address, size and bytes. Read from the disk as asked for.
class RangeFile {
public:
    explicit RangeFile(const std::filesystem::path& path) : file_(path, std::ios::binary) {
        std::uint64_t head[2];
        for (std::uint64_t at = 0; Get(at, head, sizeof(head)); at += sizeof(head) + head[1]) {
            auto& known = ranges_[head[0]];
            if (head[1] > known.first) {
                known = {head[1], at + sizeof(head)};
                longest_ = std::max(longest_, head[1]);
            }
        }
    }

    /// False when not all of it is in the file.
    bool Read(std::uint64_t address, void* to, std::uint64_t size) {
        auto* out = static_cast<char*>(to);
        while (size != 0) {
            // The ranges overlap: the last one that starts before the address may end before it too.
            auto range = ranges_.upper_bound(address);
            do {
                if (range == ranges_.begin() || address - std::prev(range)->first >= longest_) {
                    return false;
                }
                --range;
            } while (range->first + range->second.first <= address);
            const std::uint64_t skip = address - range->first;
            const std::uint64_t part = std::min(size, range->second.first - skip);
            if (!Get(range->second.second + skip, out, part)) {
                return false;
            }
            address += part, out += part, size -= part;
        }
        return true;
    }

private:
    bool Get(std::uint64_t at, void* to, std::uint64_t size) {
        file_.clear();
        file_.seekg(std::streamoff(at));
        file_.read(static_cast<char*>(to), std::streamsize(size));
        return std::uint64_t(file_.gcount()) == size;
    }

    std::ifstream file_;
    std::map<std::uint64_t, std::pair<std::uint64_t, std::uint64_t>> ranges_; ///< address: size, place
    std::uint64_t longest_ = 0;
};

using Corner = std::array<float, 3>;

inline float Between(const Corner& a, const Corner& b) {
    return std::hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]);
}

struct TornShape {
    std::size_t triangles = 0, torn = 0;
    float usual = 0, longest = 0;
    std::vector<std::uint32_t> corners; ///< the far ones, a few
};

/// A model whose triangles are torn: a few of them have a side many times longer than nine in ten of
/// the others have. Many long ones are how the model is made.
inline std::optional<TornShape> FindTorn(const std::vector<Corner>& at,
                                         const std::vector<std::uint32_t>& indices) {
    constexpr float Longer = 12, Least = 0.4f; // times the usual side; metres
    constexpr std::size_t MostCorners = 8;
    struct Triangle {
        float side;
        std::uint32_t corner; ///< the one far from both others
    };
    std::vector<Triangle> all;
    for (std::size_t i = 0; i + 2 < indices.size(); i += 3) {
        const std::array<std::uint32_t, 3> c{indices[i], indices[i + 1], indices[i + 2]};
        if (std::ranges::any_of(c, [&at](std::uint32_t index) { return index >= at.size(); })) {
            continue;
        }
        const std::array<float, 3> side{Between(at[c[1]], at[c[2]]), Between(at[c[2]], at[c[0]]),
                                        Between(at[c[0]], at[c[1]])};
        const auto shortest = std::ranges::min_element(side) - side.begin();
        const float longest = std::ranges::max(side);
        if (std::isfinite(longest)) {
            all.push_back({longest, c[std::size_t(shortest)]});
        }
    }
    if (all.size() < 50) {
        return std::nullopt;
    }
    std::vector<float> sides;
    std::ranges::transform(all, std::back_inserter(sides), &Triangle::side);
    const auto nine_in_ten = sides.begin() + std::ptrdiff_t(sides.size() * 9 / 10);
    std::ranges::nth_element(sides, nine_in_ten);
    TornShape shape;
    shape.triangles = all.size();
    shape.usual = *nine_in_ten;
    std::set<std::uint32_t> far;
    for (const Triangle& triangle : all) {
        if (triangle.side > std::max(Least, Longer * shape.usual)) {
            ++shape.torn;
            shape.longest = std::max(shape.longest, triangle.side);
            if (far.size() < MostCorners) {
                far.insert(triangle.corner);
            }
        }
    }
    if (shape.torn == 0 || shape.torn > std::max<std::size_t>(4, all.size() / 20)) {
        return std::nullopt;
    }
    shape.corners.assign(far.begin(), far.end());
    return shape;
}

/// shapes.txt of the report in `folder` (its first frame's draws.txt, draws.bin and gpu.bin).
inline std::string TornShapes(const std::filesystem::path& folder) {
    std::ifstream draws(folder / "draws.txt");
    RangeFile game(folder / "draws.bin"), gpu(folder / "gpu.bin");
    std::string out, title;
    unsigned long long vertices = 0;
    unsigned stride = 0, records = 0;
    std::set<std::pair<unsigned long long, unsigned long long>> seen;
    std::size_t looked = 0, torn = 0;
    const auto corner = [&](RangeFile& file, std::uint32_t index) -> std::optional<Corner> {
        Corner at{};
        return file.Read(vertices + std::uint64_t(index) * stride, at.data(), sizeof(at))
                   ? std::optional{at}
                   : std::nullopt;
    };
    for (std::string line; std::getline(draws, line);) {
        unsigned slot = 0, count = 0, bytes = 0;
        unsigned long long address = 0;
        if (line.starts_with("draw ")) {
            title = line;
            vertices = 0;
        } else if (std::sscanf(line.c_str(), " vb %u %llx stride %u records %u", &slot, &address, &stride,
                               &records) == 4 && slot == 0) {
            vertices = address;
        } else if (std::sscanf(line.c_str(), " ib %llx count %u bytes %u", &address, &count, &bytes) == 3) {
            // A character's parts and its cloth; scenery is bigger, and big sides are how it is made.
            if (vertices == 0 || stride < 12 || stride > 64 || records > 65536 || count < 150 ||
                count > 400'000 || (bytes != 2 && bytes != 4) || !seen.emplace(address, vertices).second) {
                continue;
            }
            std::vector<std::uint8_t> raw(std::size_t(count) * bytes);
            const std::uint64_t size = std::uint64_t(records - 1) * stride + sizeof(Corner);
            std::vector<std::uint8_t> bytes_of(size);
            const auto load = [&](std::uint64_t from, std::vector<std::uint8_t>& to) {
                return gpu.Read(from, to.data(), to.size()) || game.Read(from, to.data(), to.size());
            };
            if (records == 0 || !load(address, raw) || !load(vertices, bytes_of)) {
                continue;
            }
            std::vector<std::uint32_t> indices(count);
            for (std::size_t i = 0; i < count; ++i) {
                std::memcpy(&indices[i], raw.data() + i * bytes, bytes);
            }
            std::vector<Corner> at(records);
            for (std::size_t i = 0; i < records; ++i) {
                std::memcpy(at[i].data(), bytes_of.data() + i * stride, sizeof(Corner));
            }
            ++looked;
            const auto shape = FindTorn(at, indices);
            if (!shape) {
                continue;
            }
            ++torn;
            char text[256];
            std::snprintf(text, sizeof(text), "\n  %zu of %zu triangles torn, up to %.4g long, usual %.3f\n",
                          shape->torn, shape->triangles, double(shape->longest), double(shape->usual));
            out += title + text;
            for (const std::uint32_t index : shape->corners) {
                std::snprintf(text, sizeof(text), "  corner %u at %.4g %.4g %.4g", index, double(at[index][0]),
                              double(at[index][1]), double(at[index][2]));
                out += text;
                const auto own = corner(game, index);
                if (!own) {
                    out += ", not in the game's memory\n";
                } else if (*own == at[index]) {
                    out += ", the same in the game's memory\n";
                } else {
                    std::snprintf(text, sizeof(text), ", in the game's memory %.4g %.4g %.4g\n",
                                  double((*own)[0]), double((*own)[1]), double((*own)[2]));
                    out += text;
                }
            }
        }
    }
    return std::to_string(looked) + " models looked at, " + std::to_string(torn) + " with torn triangles\n" + out;
}

} // namespace BbReport
