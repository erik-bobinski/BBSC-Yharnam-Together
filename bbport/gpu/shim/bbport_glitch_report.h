// SPDX-License-Identifier: GPL-2.0-or-later
// bbport: a glitch report. F9 (or the game itself, once what comes before a broken picture shows up)
// saves what is needed to find the cause of what is on screen, in user/log/glitch-<time>:
//   picture.png   the frame as shown
//   frame.txt     its passes; draws.txt and draws.bin: every draw with its vertices, indices, constants
//                 and bones as the game gave them
//   state.txt     map, party, heaps, counters; flight.csv: the same each second for ten minutes back
//   console.txt, shad_log.txt
//   memory.bin    the game's memory but for textures and models (big; stays on this PC)
//   small.zip     all but draws.bin and memory.bin, to send
// Nothing is sent anywhere. BB_GLITCH_REPORT=0 turns it off.
#pragma once

#include <cstdint>
#include <string>

namespace BbGlitch {

/// What the game's own trouble looks like before the picture breaks for good (null tables while the
/// GPU-visible GX heap is full: the world flashes until a restart). Pure: tests/test_null_tables.cpp.
class Alarm {
public:
    /// Told once a second. True once per kind of trouble: a report is due.
    bool Take(uint64_t draws_skipped, uint64_t heap_free, bool heap_known) {
        const uint64_t skipped = draws_skipped - last_skipped_;
        last_skipped_ = draws_skipped;
        if (skipped >= 500 && !told_skips_) {
            told_skips_ = true;
            return true;
        }
        if (heap_known && heap_free < (256u << 10) && !told_heap_) {
            told_heap_ = true;
            return true;
        }
        return false;
    }

private:
    uint64_t last_skipped_ = 0;
    bool told_skips_ = false, told_heap_ = false;
};

/// Each presented frame: frame times for the flight recorder (starts it).
void OnFlip();
/// Starts a report unless one is being written. Any thread.
void Press(const char* why);
/// The folder a frame capture is wanted in, once per report ("" otherwise): FrameCapture.
std::string TakeCapture();
/// The path of a picture wanted of the next presented frame, once per report: the presenter.
std::string TakePicture();
/// The overlay's line while there is something to say, else nullptr.
const char* Message();

} // namespace BbGlitch
