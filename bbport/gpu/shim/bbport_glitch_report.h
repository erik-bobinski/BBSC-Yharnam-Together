// SPDX-License-Identifier: GPL-2.0-or-later
// bbport: a bug report. F9 (or the game itself, once what comes before a broken picture shows up)
// saves what is needed to find the cause of what just went wrong, in user/log/glitch-<time>:
//   before/       a picture every half second of the last half minute; after/: the next 16 frames
//   picture.png   the screen as shown
//   detail.txt    the log's last lines, the ones a release's file leaves out too
//   input.txt     the pad's last two minutes, as BB_PAD_REPLAY plays them back
//   moves.txt     where this player and its teammates stood, ten times a second while anybody moves
//   state.txt     build, place, team, rules, altars, heaps, counters; flags.bin: every event flag;
//                 team-flags.txt: the ones the server's world has on
//   flight.csv    frame rate, heaps and party each second for ten minutes back
//   frame.txt     a frame's passes; draws.txt, draws.bin and gpu.bin: every draw with its vertices,
//                 indices, constants and bones as the game and the GPU had them; -2 and -3 the two
//                 frames after it; shapes.txt: that frame's triangles far longer than the rest of
//                 their model, and whether the game's memory has their far corners there too
//   console.txt, shad_log.txt, settings.ini
//   freeze.txt    where the game is stuck, if it is (user/log/freeze-*.dmp has every thread)
//   save.zip      the saves, only with the player's report_save on
//   memory.bin    the game's memory but for textures and models (big; stays on this PC)
//   small.zip     what to send: no names, ids, addresses or passwords in its texts, and without the
//                 .bin files but flags.bin
// Nothing is sent anywhere. BB_GLITCH_REPORT=0 turns it off.
// The party's other games are asked for a report of the same moment, which each saves on its own PC
// if its player lets it (report_with_team). A game that froze for a while makes one by itself, and a
// crash report gets what this keeps in memory: user/log/crash-<time>-before.txt.
#pragma once

#include <cstddef>
#include <cstdint>
#include <string>

namespace BbGlitch {

/// What the game's own trouble looks like before the picture breaks for good (null tables while the
/// GPU-visible GX heap is full: the world flashes until a restart). Pure: tests/test_null_tables.cpp.
class Alarm {
public:
    /// Told once a second. True once per kind of trouble: a report is due. Skipped draws count once
    /// they go on: a cutscene's start left 914 out within one second, on a black screen (2026-12-27).
    bool Take(uint64_t draws_skipped, uint64_t heap_free, bool heap_known) {
        const uint64_t skipped = draws_skipped - last_skipped_;
        last_skipped_ = draws_skipped;
        skipping_ = skipped >= 500 ? skipping_ + 1 : 0;
        if (skipping_ >= 3 && !told_skips_) {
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
    int skipping_ = 0; // seconds in a row
    bool told_skips_ = false, told_heap_ = false;
};

/// Which of its big files a report keeps, with `newer` reports of its kind after it: the player's
/// own presses longer than the ones a teammate or the game itself asked for, which pushed them out.
/// The memory, about 1 GB each, of six: one session can have that many bugs, and the first one's was
/// gone after two more. Of two only when the disk has little `room` (bytes) left.
struct KeptFiles {
    bool draws = false, memory = false;
};
constexpr uint64_t RoomForMemory = 8ull << 30;      ///< less: no report's memory is written
constexpr uint64_t RoomForMoreMemory = 15ull << 30; ///< less: only the newest two keep theirs
constexpr KeptFiles KeepsBigFiles(bool own_press, size_t newer, uint64_t room) {
    return own_press ? KeptFiles{newer < 3, newer < (room > RoomForMoreMemory ? 6u : 2u)}
                     : KeptFiles{newer < 1, newer < 1};
}
/// How a report says that this player asked for it: "the player (F9)", "(menu)", "(controller)".
constexpr char OwnPress[] = "the player";

bool Enabled();
/// The steady clock's milliseconds: every time in a report counts from the press.
int64_t NowMs();
/// What went on before a report (bbport_report_history.h): the log's lines, then as text.
void NoteLine(std::string line);
std::string LogBefore(int64_t now);
std::string PadBefore(int64_t now);

/// Each presented frame: frame times for the flight recorder (starts it).
void OnFlip();
/// Starts a report unless one is being written, and asks the party's games for one. Any thread.
void Press(const char* why);
/// The crash handler, after its own report: the log's last lines, who stood where and the pad.
void SaveBeforeCrash();
/// The folder a frame capture is wanted in, once per report ("" otherwise): FrameCapture.
std::string TakeCapture();
/// The path of a picture wanted of the next presented frame, once per report: the presenter.
std::string TakePicture();
/// What the overlay says of a report for a moment.
enum class Notice { None, Saving, SavingForTeam, Saved, Failed };
Notice Message();

} // namespace BbGlitch
