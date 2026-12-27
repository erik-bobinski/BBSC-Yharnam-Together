// SPDX-License-Identifier: GPL-2.0-or-later
// bbport: the game's own sound before a bug report (bbport_glitch_report.h): a sound that was wrong
// is over before anyone can record it. Only what the game gives to its speakers' output: no
// microphone, no other program. Kept in memory all along and written only with a report.
#pragma once

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <deque>
#include <mutex>
#include <span>
#include <string>
#include <vector>

#include "bbport_report_history.h"

namespace BbReport {
constexpr uint32_t SoundRate = 48000;

/// The newest `seconds` of stereo sound, and when the output ran dry (silence was put in: heard as
/// a gap).
class Sound {
public:
    explicit Sound(uint32_t seconds) : ring_(size_t(seconds) * SoundRate * 2) {}
    void Add(std::span<const float> stereo) {
        std::scoped_lock lock{mutex_};
        for (const float v : stereo) {
            ring_[at_] = int16_t(std::clamp(v, -1.0f, 1.0f) * 32767.0f);
            at_ = at_ + 1 == ring_.size() ? 0 : at_ + 1;
        }
        have_ = std::min(have_ + stereo.size(), ring_.size());
    }
    void Dry(int64_t ms) {
        std::scoped_lock lock{mutex_};
        dry_.push_back(ms);
        if (dry_.size() > 200) {
            dry_.pop_front();
        }
    }
    /// Oldest first; empty when a stuck thread holds it.
    std::vector<int16_t> Take() const {
        std::unique_lock lock{mutex_, std::defer_lock};
        if (!Hold(lock)) {
            return {};
        }
        std::vector<int16_t> out(have_);
        const size_t from = (at_ + ring_.size() - have_) % ring_.size();
        for (size_t i = 0; i < have_; ++i) {
            out[i] = ring_[(from + i) % ring_.size()];
        }
        return out;
    }
    std::string DryText(int64_t now) const {
        std::unique_lock lock{mutex_, std::defer_lock};
        if (!Hold(lock)) {
            return "no answer\n";
        }
        std::string out = "the sound output ran dry " + std::to_string(dry_.size()) + " times:";
        for (const int64_t ms : dry_) {
            char when[32];
            std::snprintf(when, sizeof(when), " %.3f", double(ms - now) / 1000.0);
            out += when;
        }
        return out + "\n";
    }

private:
    mutable std::mutex mutex_;
    std::vector<int16_t> ring_;
    size_t at_ = 0, have_ = 0;
    std::deque<int64_t> dry_;
};

namespace Wav {
inline void Put(std::string& out, uint32_t value, int bytes) {
    for (int i = 0; i < bytes; ++i) {
        out += char(value >> (8 * i) & 0xFF);
    }
}
inline std::string Head(uint32_t tag, uint32_t per_second, uint32_t align, uint32_t bits,
                        const std::string& more, uint32_t frames, uint32_t data) {
    std::string out = "RIFF";
    const uint32_t format = 16 + uint32_t(more.size());
    Put(out, 4 + 8 + format + 12 + 8 + data, 4);
    out += "WAVEfmt ";
    Put(out, format, 4), Put(out, tag, 2), Put(out, 2, 2), Put(out, SoundRate, 4),
        Put(out, per_second, 4);
    Put(out, align, 2), Put(out, bits, 2);
    out += more + "fact";
    Put(out, 4, 4), Put(out, frames, 4);
    out += "data";
    Put(out, data, 4);
    return out;
}
} // namespace Wav

/// A .wav as it is, 16 bit stereo.
inline std::string PlainWav(std::span<const int16_t> stereo) {
    const uint32_t bytes = uint32_t(stereo.size() * 2);
    std::string out = Wav::Head(1, SoundRate * 4, 4, 16, "", uint32_t(stereo.size() / 2), bytes);
    out.append(reinterpret_cast<const char*>(stereo.data()), bytes);
    return out;
}

/// A .wav of a quarter of the size (IMA ADPCM, every player knows it), for what a player sends.
inline std::string SmallWav(std::span<const int16_t> stereo) {
    static constexpr int Steps[89] = {
        7,     8,     9,     10,    11,    12,    13,    14,    16,    17,    19,   21,    23,
        25,    28,    31,    34,    37,    41,    45,    50,    55,    60,    66,   73,    80,
        88,    97,    107,   118,   130,   143,   157,   173,   190,   209,   230,  253,   279,
        307,   337,   371,   408,   449,   494,   544,   598,   658,   724,   796,  876,   963,
        1060,  1166,  1282,  1411,  1552,  1707,  1878,  2066,  2272,  2499,  2749, 3024,  3327,
        3660,  4026,  4428,  4871,  5358,  5894,  6484,  7132,  7845,  8630,  9493, 10442, 11487,
        12635, 13899, 15289, 16818, 18500, 20350, 22385, 24623, 27086, 29794, 32767};
    static constexpr int Turn[8] = {-1, -1, -1, -1, 2, 4, 6, 8};
    constexpr uint32_t Align = 2048,
                       PerBlock = (Align - 8) + 1; // the head's sample, then 8 each in 4 bytes
    const size_t frames = stereo.size() / 2;
    const auto sample = [&](size_t frame, int channel) {
        return frame < frames ? int(stereo[frame * 2 + channel]) : 0;
    };
    std::string data;
    int step[2] = {0, 0};
    for (size_t frame = 0; frame < frames; frame += PerBlock) {
        int now[2];
        for (int c = 0; c < 2; ++c) {
            now[c] = sample(frame, c);
            Wav::Put(data, uint16_t(int16_t(now[c])), 2), Wav::Put(data, uint32_t(step[c]), 2);
        }
        for (uint32_t i = 1; i < PerBlock; i += 8) {
            for (int c = 0; c < 2; ++c) {
                uint32_t word = 0;
                for (uint32_t k = 0; k < 8; ++k) {
                    const int size = Steps[step[c]];
                    int off = sample(frame + i + k, c) - now[c];
                    uint32_t code = off < 0 ? 8 : 0;
                    off = std::abs(off);
                    int moved = size >> 3;
                    for (int bit = 4, part = size; bit; bit >>= 1, part >>= 1) {
                        if (off >= part) {
                            code |= uint32_t(bit), off -= part, moved += part;
                        }
                    }
                    now[c] = std::clamp(now[c] + (code & 8 ? -moved : moved), -32768, 32767);
                    step[c] = std::clamp(step[c] + Turn[code & 7], 0, 88);
                    word |= code << (4 * k);
                }
                Wav::Put(data, word, 4);
            }
        }
    }
    std::string more;
    Wav::Put(more, 2, 2), Wav::Put(more, PerBlock, 2);
    return Wav::Head(0x11, SoundRate * Align / PerBlock, Align, 4, more, uint32_t(frames),
                     uint32_t(data.size())) +
           data;
}
} // namespace BbReport
