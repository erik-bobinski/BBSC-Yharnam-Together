// SPDX-License-Identifier: GPL-2.0-or-later
#include "bbport_report_history.h"

#include <chrono>
#include <cstdlib>
#include <cstring>

#include "../bbgpu.h"
#include "bbport_glitch_report.h"

namespace BbGlitch {
namespace {
// Never destroyed: threads may still log while the statics go in no defined order.
BbReport::Lines& lines = *new BbReport::Lines{4u << 20}; // ten minutes and more
BbReport::Pad& pad = *new BbReport::Pad{120'000};
} // namespace

bool Enabled() {
    static const bool on = [] {
        const char* env = std::getenv("BB_GLITCH_REPORT");
        return !(env && env[0] == '0');
    }();
    return on;
}

int64_t NowMs() {
    return std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::steady_clock::now().time_since_epoch())
        .count();
}

void NoteLine(std::string line) {
    lines.Add(NowMs(), std::move(line));
}

std::string LogBefore(int64_t now) {
    return lines.Text(now);
}

std::string PadBefore(int64_t now) {
    return pad.Text(now);
}
} // namespace BbGlitch

extern "C" void bbgpu_note_pad(uint32_t buttons, const uint8_t axes[4], uint8_t l2, uint8_t r2) {
    if (!BbGlitch::Enabled()) {
        return;
    }
    BbReport::Pad::Sample sample{.buttons = buttons, .l2 = l2, .r2 = r2};
    std::memcpy(sample.axes, axes, sizeof(sample.axes));
    BbGlitch::pad.Add(BbGlitch::NowMs(), sample);
}
