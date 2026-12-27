// SPDX-License-Identifier: GPL-2.0-or-later
// bbport: a small baseline JPEG writer (4:4:4, the standard's own tables) for the bug report's
// pictures: a PNG of each would be ten times the size of the zip a player sends.
#pragma once

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <string>

namespace BbJpeg {
namespace Detail {
constexpr std::array<uint8_t, 64> ZigZag{
    0,  1,  8,  16, 9,  2,  3,  10, 17, 24, 32, 25, 18, 11, 4,  5,  12, 19, 26, 33, 40, 48,
    41, 34, 27, 20, 13, 6,  7,  14, 21, 28, 35, 42, 49, 56, 57, 50, 43, 36, 29, 22, 15, 23,
    30, 37, 44, 51, 58, 59, 52, 45, 38, 31, 39, 46, 53, 60, 61, 54, 47, 55, 62, 63};
// Annex K: quantisation and Huffman tables, luminance then chrominance.
constexpr std::array<std::array<uint8_t, 64>, 2> Quant{{
    {16, 11, 10, 16, 24,  40,  51,  61,  12, 12, 14, 19, 26,  58,  60,  55,  14, 13, 16, 24, 40,  57,
     69, 56, 14, 17, 22,  29,  51,  87,  80, 62, 18, 22, 37,  56,  68,  109, 103, 77, 24, 35, 55,  64,
     81, 104, 113, 92, 49, 64, 78, 87, 103, 121, 120, 101, 72, 92, 95, 98, 112, 100, 103, 99},
    {17, 18, 24, 47, 99, 99, 99, 99, 18, 21, 26, 66, 99, 99, 99, 99, 24, 26, 56, 99, 99, 99,
     99, 99, 47, 66, 99, 99, 99, 99, 99, 99, 99, 99, 99, 99, 99, 99, 99, 99, 99, 99, 99, 99,
     99, 99, 99, 99, 99, 99, 99, 99, 99, 99, 99, 99, 99, 99, 99, 99, 99, 99, 99, 99}}};
constexpr std::array<uint8_t, 16> DcBits[2]{{0, 1, 5, 1, 1, 1, 1, 1, 1, 0, 0, 0, 0, 0, 0, 0},
                                            {0, 3, 1, 1, 1, 1, 1, 1, 1, 1, 1, 0, 0, 0, 0, 0}};
constexpr std::array<uint8_t, 12> DcValues{0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11};
constexpr std::array<uint8_t, 16> AcBits[2]{{0, 2, 1, 3, 3, 2, 4, 3, 5, 5, 4, 4, 0, 0, 1, 0x7D},
                                            {0, 2, 1, 2, 4, 4, 3, 4, 7, 5, 4, 4, 0, 1, 2, 0x77}};
constexpr std::array<uint8_t, 162> AcValues[2]{
    {0x01, 0x02, 0x03, 0x00, 0x04, 0x11, 0x05, 0x12, 0x21, 0x31, 0x41, 0x06, 0x13, 0x51, 0x61, 0x07, 0x22, 0x71,
     0x14, 0x32, 0x81, 0x91, 0xA1, 0x08, 0x23, 0x42, 0xB1, 0xC1, 0x15, 0x52, 0xD1, 0xF0, 0x24, 0x33, 0x62, 0x72,
     0x82, 0x09, 0x0A, 0x16, 0x17, 0x18, 0x19, 0x1A, 0x25, 0x26, 0x27, 0x28, 0x29, 0x2A, 0x34, 0x35, 0x36, 0x37,
     0x38, 0x39, 0x3A, 0x43, 0x44, 0x45, 0x46, 0x47, 0x48, 0x49, 0x4A, 0x53, 0x54, 0x55, 0x56, 0x57, 0x58, 0x59,
     0x5A, 0x63, 0x64, 0x65, 0x66, 0x67, 0x68, 0x69, 0x6A, 0x73, 0x74, 0x75, 0x76, 0x77, 0x78, 0x79, 0x7A, 0x83,
     0x84, 0x85, 0x86, 0x87, 0x88, 0x89, 0x8A, 0x92, 0x93, 0x94, 0x95, 0x96, 0x97, 0x98, 0x99, 0x9A, 0xA2, 0xA3,
     0xA4, 0xA5, 0xA6, 0xA7, 0xA8, 0xA9, 0xAA, 0xB2, 0xB3, 0xB4, 0xB5, 0xB6, 0xB7, 0xB8, 0xB9, 0xBA, 0xC2, 0xC3,
     0xC4, 0xC5, 0xC6, 0xC7, 0xC8, 0xC9, 0xCA, 0xD2, 0xD3, 0xD4, 0xD5, 0xD6, 0xD7, 0xD8, 0xD9, 0xDA, 0xE1, 0xE2,
     0xE3, 0xE4, 0xE5, 0xE6, 0xE7, 0xE8, 0xE9, 0xEA, 0xF1, 0xF2, 0xF3, 0xF4, 0xF5, 0xF6, 0xF7, 0xF8, 0xF9, 0xFA},
    {0x00, 0x01, 0x02, 0x03, 0x11, 0x04, 0x05, 0x21, 0x31, 0x06, 0x12, 0x41, 0x51, 0x07, 0x61, 0x71, 0x13, 0x22,
     0x32, 0x81, 0x08, 0x14, 0x42, 0x91, 0xA1, 0xB1, 0xC1, 0x09, 0x23, 0x33, 0x52, 0xF0, 0x15, 0x62, 0x72, 0xD1,
     0x0A, 0x16, 0x24, 0x34, 0xE1, 0x25, 0xF1, 0x17, 0x18, 0x19, 0x1A, 0x26, 0x27, 0x28, 0x29, 0x2A, 0x35, 0x36,
     0x37, 0x38, 0x39, 0x3A, 0x43, 0x44, 0x45, 0x46, 0x47, 0x48, 0x49, 0x4A, 0x53, 0x54, 0x55, 0x56, 0x57, 0x58,
     0x59, 0x5A, 0x63, 0x64, 0x65, 0x66, 0x67, 0x68, 0x69, 0x6A, 0x73, 0x74, 0x75, 0x76, 0x77, 0x78, 0x79, 0x7A,
     0x82, 0x83, 0x84, 0x85, 0x86, 0x87, 0x88, 0x89, 0x8A, 0x92, 0x93, 0x94, 0x95, 0x96, 0x97, 0x98, 0x99, 0x9A,
     0xA2, 0xA3, 0xA4, 0xA5, 0xA6, 0xA7, 0xA8, 0xA9, 0xAA, 0xB2, 0xB3, 0xB4, 0xB5, 0xB6, 0xB7, 0xB8, 0xB9, 0xBA,
     0xC2, 0xC3, 0xC4, 0xC5, 0xC6, 0xC7, 0xC8, 0xC9, 0xCA, 0xD2, 0xD3, 0xD4, 0xD5, 0xD6, 0xD7, 0xD8, 0xD9, 0xDA,
     0xE2, 0xE3, 0xE4, 0xE5, 0xE6, 0xE7, 0xE8, 0xE9, 0xEA, 0xF2, 0xF3, 0xF4, 0xF5, 0xF6, 0xF7, 0xF8, 0xF9, 0xFA}};

struct Code {
    uint16_t bits = 0;
    uint8_t length = 0;
};
using Codes = std::array<Code, 256>;
template <typename Values>
Codes MakeCodes(const std::array<uint8_t, 16>& counts, const Values& values) {
    Codes codes{};
    uint16_t code = 0;
    size_t next = 0;
    for (int length = 1; length <= 16; ++length, code <<= 1) {
        for (int i = 0; i < counts[length - 1]; ++i) {
            codes[values[next++]] = {code++, uint8_t(length)};
        }
    }
    return codes;
}

struct Bits {
    std::string& out;
    uint32_t held = 0;
    int count = 0;
    void Put(uint32_t bits, int length) {
        held = held << length | (bits & ((1u << length) - 1));
        for (count += length; count >= 8; count -= 8) {
            const auto byte = uint8_t(held >> (count - 8));
            out.push_back(char(byte));
            if (byte == 0xFF) {
                out.push_back(0);
            }
        }
    }
    void Put(Code code) {
        Put(code.bits, code.length);
    }
    /// A coefficient's own bits, `size` of them: a negative one less one.
    void Value(int value, int size) {
        Put(uint32_t(value < 0 ? value - 1 : value), size);
    }
};
inline int SizeOf(int value) {
    int size = 0;
    for (value = std::abs(value); value != 0; value >>= 1) {
        ++size;
    }
    return size;
}
} // namespace Detail

/// `pixels`: 4 bytes each, rows of `stride` bytes; `bgr`: blue first. Quality 1 to 100.
inline std::string Encode(const uint8_t* pixels, int width, int height, size_t stride, bool bgr, int quality) {
    using namespace Detail;
    static const Codes dc[2]{MakeCodes(DcBits[0], DcValues), MakeCodes(DcBits[1], DcValues)};
    static const Codes ac[2]{MakeCodes(AcBits[0], AcValues[0]), MakeCodes(AcBits[1], AcValues[1])};
    static const auto cosine = [] {
        std::array<std::array<float, 8>, 8> table{};
        for (int k = 0; k < 8; ++k) {
            for (int n = 0; n < 8; ++n) {
                table[k][n] = float(std::cos((2 * n + 1) * k * 3.14159265358979 / 16) * (k == 0 ? std::sqrt(0.125) : 0.5));
            }
        }
        return table;
    }();
    quality = std::clamp(quality, 1, 100);
    const int scale = quality < 50 ? 5000 / quality : 200 - 2 * quality;
    std::array<std::array<uint8_t, 64>, 2> quant{};
    for (int t = 0; t < 2; ++t) {
        for (int i = 0; i < 64; ++i) {
            quant[t][i] = uint8_t(std::clamp((Quant[t][i] * scale + 50) / 100, 1, 255));
        }
    }
    std::string out;
    out.reserve(size_t(width) * height / 4 + 1024);
    const auto byte = [&](int value) { out.push_back(char(value)); };
    const auto word = [&](int value) { byte(value >> 8), byte(value & 0xFF); };
    const auto marker = [&](int code, int size) { byte(0xFF), byte(code), word(size); };
    byte(0xFF), byte(0xD8);
    marker(0xE0, 16);
    out.append("JFIF\0\1\1\0\0\1\0\1\0\0", 14);
    marker(0xDB, 2 + 2 * 65);
    for (int t = 0; t < 2; ++t) {
        byte(t);
        for (const uint8_t at : ZigZag) {
            byte(quant[t][at]);
        }
    }
    marker(0xC0, 17);
    byte(8), word(height), word(width), byte(3);
    for (int c = 0; c < 3; ++c) {
        byte(c + 1), byte(0x11), byte(c != 0);
    }
    marker(0xC4, 2 + 2 * (17 + 12 + 17 + 162));
    for (int t = 0; t < 2; ++t) {
        byte(t);
        out.append(DcBits[t].begin(), DcBits[t].end());
        out.append(DcValues.begin(), DcValues.end());
        byte(0x10 | t);
        out.append(AcBits[t].begin(), AcBits[t].end());
        out.append(AcValues[t].begin(), AcValues[t].end());
    }
    marker(0xDA, 12);
    byte(3);
    for (int c = 0; c < 3; ++c) {
        byte(c + 1), byte(c == 0 ? 0 : 0x11);
    }
    byte(0), byte(63), byte(0);

    Bits bits{out};
    std::array<int, 3> last{};
    std::array<std::array<float, 64>, 3> blocks;
    for (int y = 0; y < height; y += 8) {
        for (int x = 0; x < width; x += 8) {
            for (int i = 0; i < 64; ++i) {
                const uint8_t* p = pixels + size_t(std::min(y + i / 8, height - 1)) * stride +
                                   size_t(std::min(x + i % 8, width - 1)) * 4;
                const float r = p[bgr ? 2 : 0], g = p[1], b = p[bgr ? 0 : 2];
                blocks[0][i] = 0.299f * r + 0.587f * g + 0.114f * b - 128.0f;
                blocks[1][i] = -0.168736f * r - 0.331264f * g + 0.5f * b;
                blocks[2][i] = 0.5f * r - 0.418688f * g - 0.081312f * b;
            }
            for (int c = 0; c < 3; ++c) {
                const int t = c != 0;
                std::array<float, 64> rows{};
                for (int v = 0; v < 8; ++v) {
                    for (int k = 0; k < 8; ++k) {
                        for (int n = 0; n < 8; ++n) {
                            rows[v * 8 + k] += blocks[c][v * 8 + n] * cosine[k][n];
                        }
                    }
                }
                std::array<int, 64> levels{};
                for (int i = 0; i < 64; ++i) {
                    const int at = ZigZag[i], k = at / 8, u = at % 8;
                    float sum = 0.0f;
                    for (int n = 0; n < 8; ++n) {
                        sum += rows[n * 8 + u] * cosine[k][n];
                    }
                    levels[i] = std::clamp(int(std::lround(sum / quant[t][at])), i == 0 ? -2047 : -1023, i == 0 ? 2047 : 1023);
                }
                const int difference = levels[0] - last[c];
                last[c] = levels[0];
                const int size = SizeOf(difference);
                bits.Put(dc[t][size]);
                if (size != 0) {
                    bits.Value(difference, size);
                }
                int zeros = 0;
                for (int i = 1; i < 64; ++i) {
                    if (levels[i] == 0) {
                        ++zeros;
                        continue;
                    }
                    for (; zeros >= 16; zeros -= 16) {
                        bits.Put(ac[t][0xF0]);
                    }
                    const int length = SizeOf(levels[i]);
                    bits.Put(ac[t][zeros << 4 | length]);
                    bits.Value(levels[i], length);
                    zeros = 0;
                }
                if (zeros != 0) {
                    bits.Put(ac[t][0]); // the block's end
                }
            }
        }
    }
    bits.Put(0x7F, 7); // the last byte filled with ones
    byte(0xFF), byte(0xD9);
    return out;
}
} // namespace BbJpeg
