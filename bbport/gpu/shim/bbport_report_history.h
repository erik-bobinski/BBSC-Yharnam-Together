// SPDX-License-Identifier: GPL-2.0-or-later
// bbport: what went on before a bug report (bbport_glitch_report.h): most bugs are over by the time
// a player presses F9. Kept in memory all along and written only with a report.
#pragma once

#include <chrono>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <deque>
#include <mutex>
#include <string>
#include <thread>
#include <utility>

namespace BbReport {
/// Half a second at most: a thread that crashed or got stuck may hold the lock for good.
inline bool Hold(std::unique_lock<std::mutex>& lock) {
    for (int tries = 0; !lock.try_lock(); ++tries) {
        if (tries == 50) {
            return false;
        }
        std::this_thread::sleep_for(std::chrono::milliseconds(10));
    }
    return true;
}

/// The newest lines of the log, the ones a release's file leaves out too, each with when it came.
class Lines {
public:
    explicit Lines(size_t most_bytes) : most_(most_bytes) {}
    void Add(int64_t ms, std::string line) {
        std::scoped_lock lock{mutex_};
        bytes_ += line.size();
        lines_.emplace_back(ms, std::move(line));
        while (bytes_ > most_ && !lines_.empty()) {
            bytes_ -= lines_.front().second.size();
            lines_.pop_front();
        }
    }
    /// All of them, the time before `now` in seconds first: "-12.345 line".
    std::string Text(int64_t now) const {
        std::unique_lock lock{mutex_, std::defer_lock};
        if (!Hold(lock)) {
            return {};
        }
        std::string out;
        out.reserve(bytes_ + lines_.size() * 12);
        for (const auto& [ms, line] : lines_) {
            char when[32];
            std::snprintf(when, sizeof(when), "%.3f ", double(ms - now) / 1000.0);
            out += when;
            out += line;
            if (out.back() != '\n') {
                out += '\n';
            }
        }
        return out;
    }

private:
    mutable std::mutex mutex_;
    std::deque<std::pair<int64_t, std::string>> lines_;
    size_t bytes_ = 0;
    const size_t most_;
};

/// The controller (or the keyboard as one) as the game got it, a line per change, in the format
/// BB_PAD_REPLAY plays back (src/runtime_pad.c): ms, buttons, the four sticks' axes, L2, R2.
class Pad {
public:
    struct Sample {
        uint32_t buttons = 0;
        uint8_t axes[4]{};
        uint8_t l2 = 0, r2 = 0;
        bool operator==(const Sample&) const = default;
    };
    explicit Pad(int64_t keep_ms) : keep_(keep_ms) {}
    void Add(int64_t ms, const Sample& sample) {
        std::scoped_lock lock{mutex_};
        if (!samples_.empty() && samples_.back().second == sample) {
            return;
        }
        samples_.emplace_back(ms, sample);
        // The one before the window says what was held as it began.
        while (samples_.size() > 1 && samples_[1].first < ms - keep_) {
            samples_.pop_front();
        }
    }
    /// From `keep_ms` before `now` on.
    std::string Text(int64_t now) const {
        std::unique_lock lock{mutex_, std::defer_lock};
        if (!Hold(lock)) {
            return {};
        }
        const int64_t from = now - keep_;
        std::string out;
        for (size_t i = 0; i < samples_.size(); ++i) {
            const auto& [ms, s] = samples_[i];
            if (i + 1 < samples_.size() && samples_[i + 1].first <= from) {
                continue;
            }
            char line[96];
            std::snprintf(line, sizeof(line), "%lld %u %u %u %u %u %u %u\n", (long long)(ms > from ? ms - from : 0), s.buttons,
                          s.axes[0], s.axes[1], s.axes[2], s.axes[3], s.l2, s.r2);
            out += line;
        }
        return out;
    }

private:
    mutable std::mutex mutex_;
    std::deque<std::pair<int64_t, Sample>> samples_;
    const int64_t keep_;
};
} // namespace BbReport
