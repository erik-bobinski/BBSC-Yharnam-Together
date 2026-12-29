// SPDX-License-Identifier: GPL-2.0-or-later
// Corners of a model without bone weights (renderer_vulkan/weightless_corners.h):
//   ninja -C out/gpu weightless-corners-test && out/gpu/weightless-corners-test.exe [FILE.spv...]
// With files (shaders from the cache): how many of them are changed.
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <fstream>
#include <initializer_list>
#include <iterator>
#include <vector>
#include "video_core/renderer_vulkan/weightless_corners.h"

namespace {

using Words = std::vector<std::uint32_t>;

constexpr std::uint32_t Float = 8, Glsl = 77, Smallest = 76, Other = 75, Sum = 60, One = 31;

struct Shader {
    Words words{0x07230203, 0x00010500, 0, 1000, 0};
    std::size_t Add(std::uint32_t op, std::initializer_list<std::uint32_t> operands) {
        const std::size_t at = words.size();
        words.push_back(static_cast<std::uint32_t>((operands.size() + 1) << 16) | op);
        words.insert(words.end(), operands);
        return at;
    }
    explicit Shader(bool keeps_nan = true) {
        Add(11, {Glsl, 0x4c534c47, 0x6474732e, 0x3035342e, 0}); // "GLSL.std.450"
        if (keeps_nan) {
            Add(16, {95, 4461, 32});
        }
        Add(43, {Float, Smallest, 0x3a83126f}); // 0.001
        Add(43, {Float, Other, 0x3b83126f});    // 0.004
    }
};

// 1 / max(0.001, sum): the constant goes, in either place, for FMax and NMax.
void TestWeights() {
    for (const std::uint32_t max : {40u, 80u}) {
        for (const bool first : {true, false}) {
            Shader s;
            const auto at = first ? s.Add(12, {Float, 678, Glsl, max, Smallest, Sum})
                                  : s.Add(12, {Float, 678, Glsl, max, Sum, Smallest});
            s.Add(136, {Float, 679, One, 678});
            Words expected = s.words;
            expected[at + 5] = expected[at + 6] = Sum;
            assert(Vulkan::HideWeightlessCorners(s.words));
            assert(s.words == expected);
            assert(!Vulkan::HideWeightlessCorners(s.words)); // once is enough
        }
    }
}

// Everything else stays as it is.
void TestOthers() {
    const auto unchanged = [](Shader s) {
        const Words before = s.words;
        assert(!Vulkan::HideWeightlessCorners(s.words));
        assert(s.words == before);
    };
    Shader no_division;
    no_division.Add(12, {Float, 678, Glsl, 40, Smallest, Sum});
    no_division.Add(133, {Float, 679, One, 678}); // a product
    unchanged(no_division);
    Shader numerator;
    numerator.Add(12, {Float, 678, Glsl, 40, Smallest, Sum});
    numerator.Add(136, {Float, 679, 678, One});
    unchanged(numerator);
    Shader other_constant;
    other_constant.Add(12, {Float, 678, Glsl, 40, Other, Sum});
    other_constant.Add(136, {Float, 679, One, 678});
    unchanged(other_constant);
    Shader minimum;
    minimum.Add(12, {Float, 678, Glsl, 37, Smallest, Sum});
    minimum.Add(136, {Float, 679, One, 678});
    unchanged(minimum);
    Shader no_promise{false}; // the driver may assume there is no NaN
    no_promise.Add(12, {Float, 678, Glsl, 40, Smallest, Sum});
    no_promise.Add(136, {Float, 679, One, 678});
    unchanged(no_promise);
}

// A damaged file is not read past its end.
void TestDamaged() {
    Shader s;
    s.words.push_back(0x7000000c);
    assert(!Vulkan::HideWeightlessCorners(s.words));
    s.words.back() = 0;
    assert(!Vulkan::HideWeightlessCorners(s.words));
    Words none;
    assert(!Vulkan::HideWeightlessCorners(none));
}

} // namespace

int main(int count, char** files) {
    TestWeights();
    TestOthers();
    TestDamaged();
    int changed = 0;
    for (int i = 1; i < count; ++i) {
        std::ifstream file(files[i], std::ios::binary);
        const std::vector<char> bytes{std::istreambuf_iterator<char>(file), {}};
        Words words(bytes.size() / 4);
        std::memcpy(words.data(), bytes.data(), words.size() * 4);
        changed += Vulkan::HideWeightlessCorners(words);
    }
    if (count > 1) {
        std::printf("%d of %d shaders changed\n", changed, count - 1);
    }
    std::puts("weightless-corners-test: ok");
}
