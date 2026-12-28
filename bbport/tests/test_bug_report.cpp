// SPDX-License-Identifier: GPL-2.0-or-later
// The bug report's parts that need no game (F9, gpu/shim/bbport_glitch_report.h): its small
// pictures (bbport_jpeg.h), what it leaves out of what a player sends (bbport_report_scrub.h), what
// it kept from before the press (bbport_report_history.h, bbport_report_sound.h) and the event
// flags (bbport_report_flags.h) and the torn shapes (bbport_report_shapes.h).
//   ninja -C out/gpu bug-report-test && out/gpu/bug-report-test.exe [folder for the pictures]
// With a folder the pictures go there too, for a decoder to read (tests/test_bug_report.py). With
// "shapes" and a report's folder it prints that report's shapes.txt.
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <string>
#include <vector>
#include "bbport_jpeg.h"
#include "bbport_report_flags.h"
#include "bbport_report_history.h"
#include "bbport_report_scrub.h"
#include "bbport_report_shapes.h"
#include "bbport_report_sound.h"

namespace {
int failures = 0;
void Check(bool ok, const char* what) {
    if (!ok) {
        std::printf("bug-report-test: %s\n", what);
        ++failures;
    }
}
void Equal(const std::string& got, const std::string& wanted, const char* what) {
    if (got != wanted) {
        std::printf("bug-report-test: %s\n  got    %s\n  wanted %s\n", what, got.c_str(), wanted.c_str());
        ++failures;
    }
}

void Pictures(const char* folder) {
    // Sizes that are no multiple of 8, both byte orders, flat, smooth and noisy pictures.
    struct Case {
        const char* name;
        int width, height, quality;
        bool bgr;
    };
    for (const Case& c : {Case{"smooth", 61, 37, 90, false}, Case{"smooth-bgr", 480, 270, 75, true},
                          Case{"noise", 64, 64, 95, false}, Case{"one", 1, 1, 50, false}}) {
        const size_t stride = size_t(c.width + 3) * 4; // rows with room at their end
        std::vector<uint8_t> pixels(stride * c.height, 0xEE);
        uint32_t seed = 1;
        for (int y = 0; y < c.height; ++y) {
            for (int x = 0; x < c.width; ++x) {
                uint8_t rgb[3]{uint8_t(x * 255 / c.width), uint8_t(y * 255 / c.height), uint8_t(128)};
                if (std::strcmp(c.name, "noise") == 0) {
                    for (auto& value : rgb) {
                        seed = seed * 1103515245 + 12345;
                        value = uint8_t(seed >> 16);
                    }
                }
                uint8_t* p = &pixels[y * stride + size_t(x) * 4];
                p[0] = rgb[c.bgr ? 2 : 0], p[1] = rgb[1], p[2] = rgb[c.bgr ? 0 : 2], p[3] = 255;
            }
        }
        const std::string jpeg = BbJpeg::Encode(pixels.data(), c.width, c.height, stride, c.bgr, c.quality);
        Check(jpeg.starts_with("\xFF\xD8\xFF\xE0") && jpeg.ends_with("\xFF\xD9"), "a JPEG's first and last marker");
        if (folder) {
            const std::string path = std::string{folder} + "/" + c.name + ".jpg";
            if (FILE* f = std::fopen(path.c_str(), "wb")) {
                std::fwrite(jpeg.data(), 1, jpeg.size(), f);
                std::fclose(f);
            }
        }
    }
}

void LeavesOut() {
    BbReport::Scrub scrub;
    scrub.Folder("C:\\Users\\ada");
    scrub.Player("p0123456789abcd");
    scrub.Player("Ada");
    scrub.Player("Ada the Bold");
    scrub.Player("Björn");
    scrub.Player("Hunter"); // the game's word for a player of unknown name
    scrub.Player("");
    scrub.Player("x"); // would empty the log
    scrub.Secret("hunter2");
    const std::string ada = scrub("Ada"), bold = scrub("Ada the Bold"), id = scrub("p0123456789abcd");
    Check(ada.starts_with("<player ") && ada.ends_with(">") && ada != bold && id != ada, "a tag for each player");
    BbReport::Scrub theirs;
    theirs.Player("Ada");
    Equal(theirs("Ada"), ada, "the same tag in a teammate's report");
    Equal(scrub("Ada, Ada the Bold: \"Ada\" Adamant Canada Ada_2"), ada + ", " + bold + ": \"" + ada + "\" Adamant Canada Ada_2",
          "names, not the words around them");
    Equal(scrub("Björn, Hunter x"), scrub("Björn") + ", Hunter x", "a name past ASCII; the words a game uses stay");
    Equal(scrub("peer 7030313233343536373839616263640000 here"), "peer " + id + " here", "an online id's bytes in hex");
    // A teammate: the lobby knows its board's name alone, the log has its online id both ways.
    BbReport::Scrub team;
    team.Player("70666564636261393837000000000000");
    team.Player("0123456789abcdef"); // a team's id, no player's in hex
    const std::string mate = team("pfedcba987");
    Check(mate.starts_with("<player "), "a teammate's online id");
    Equal(team("to pfedcba987: 7066656463626139383700 0a0270666564636261393837000000ff"),
          "to " + mate + ": " + mate + " 0a02" + mate + "ff", "in words, alone and within a packet");
    BbReport::Scrub self;
    self.Player("pfedcba987");
    Equal(self("pfedcba987"), mate, "the same tag in its own report");
    Check(team("team 0123456789abcdef").starts_with("team <player "), "a team's id");
    Equal(scrub("open C:\\Users\\Ada\\bb and c:/users/ada/bb"), "open %USERPROFILE%\\bb and %USERPROFILE%/bb", "the user's folder");
    Equal(scrub("password hunter2."), "password <secret>.", "a password");
    Equal(scrub("mail ada.b+c@example.co.uk, me@home"), "mail <e-mail>, me@home", "an e-mail address");
    const std::string ip = scrub("100.82.1.7");
    Check(ip.starts_with("<ip ") && ip == scrub("100.82.1.7"), "an address");
    Equal(scrub("to 100.82.1.7:31313, 127.0.0.1 and 0.0.0.0"), "to " + ip + ":31313, 127.0.0.1 and 0.0.0.0", "this PC's own stay");
    const std::string hex = scrub("0a1da3a6:3658");
    Check(hex.starts_with("<ip ") && hex.ends_with(">:3658"), "an address as the network code writes it");
    Check(scrub("at 0xa1da3a6:3658,").starts_with("at 0x<ip "), "without its first zero");
    for (const char* text : {"0x7f000001:32314", "map 0x23000000", "0x23000000: 5", "eboot+0x2083ecd", "deadbeef", "12:34:56",
                             "cache_storage.cpp:327"}) {
        Equal(scrub(text), text, "hex that is no address");
    }
    for (const char* text : {"version 1.5.0", "4.1.1.2.3", "1.2.3.400", "v1.2.3.4", "x 12.25 y 1.5 z -3.75", "17.1234.5.6"}) {
        Equal(scrub(text), text, "numbers that are no address");
    }
}

void Before() {
    BbReport::Lines lines{40};
    lines.Add(1000, "first line, which goes");
    lines.Add(2000, "second line");
    lines.Add(2500, "third\n");
    lines.Add(2600, "fourth line, long");
    Equal(lines.Text(3000), "-1.000 second line\n-0.500 third\n-0.400 fourth line, long\n", "the newest lines");

    BbReport::Pad pad{1000};
    using Sample = BbReport::Pad::Sample;
    const Sample rest{.buttons = 0, .axes = {128, 128, 128, 128}}, cross{.buttons = 0x4000, .axes = {128, 0, 128, 128}},
        shot{.buttons = 0x200, .axes = {128, 128, 128, 128}, .r2 = 255};
    pad.Add(0, rest);
    pad.Add(100, cross);
    pad.Add(150, cross); // no change
    pad.Add(2000, shot);
    pad.Add(2400, rest);
    // What was held as the window began, at 0, then each change: BB_PAD_REPLAY's lines.
    Equal(pad.Text(2500), "0 16384 128 0 128 128 0 0\n500 512 128 128 128 128 0 255\n900 0 128 128 128 128 0 0\n", "the pad");
    Equal(pad.Text(9000), "0 0 128 128 128 128 0 0\n", "a pad that rests");
}

void EventFlags() {
    // A store of three blocks of 1000 flags (125 bytes) in the tree the game keeps, in one buffer:
    // address = 0x10000 + offset.
    constexpr uint64_t Base = 0x10000, Manager = Base, Head = Base + 0x100, Pool = Base + 0x1000, Own = Base + 0x3000;
    std::vector<uint8_t> memory(0x4000);
    const auto put = [&](uint64_t at, auto value) { std::memcpy(&memory[at - Base], &value, sizeof(value)); };
    const auto node = [&](uint64_t at, uint64_t left, uint64_t right, uint32_t id, uint32_t kind, uint64_t bits) {
        put(at, left), put(at + 0x10, right), put(at + 0x20, id), put(at + 0x28, kind), put(at + 0x30, bits);
    };
    constexpr uint64_t A = Base + 0x200, B = Base + 0x240, C = Base + 0x280, End = Head;
    put(Base + 0x3F00, uint64_t(Manager)); // where the eboot keeps the manager's address
    put(Manager + 0x1C, uint32_t(1000)), put(Manager + 0x20, uint32_t(125)), put(Manager + 0x28, uint64_t(Pool));
    put(Manager + 0x38, uint64_t(Head));
    put(Head + 8, uint64_t(A));
    memory[Head - Base + 0x19] = 1; // the tree's end
    node(A, B, C, 94000, 1, 2);     // altar 1's record, block 2 of the pool
    node(B, End, End, 14007, 2, Own);
    node(C, End, A, 14008, 0, 0); // a block that is not there; a link back must not loop
    for (int i = 0; const uint8_t byte : {0x1D, 0x0A, 0x5A, 0x00}) {
        memory[Pool - Base + 2 * 125 + i++] = byte;
    }
    memory[Own - Base + 810 / 8] = uint8_t(0x80 >> 810 % 8); // 14007810, its first lantern
    const auto read = [&](uint64_t at, void* to, size_t size) {
        if (at < Base || at + size > Base + memory.size()) {
            return false;
        }
        std::memcpy(to, &memory[at - Base], size);
        return true;
    };
    const auto flags = BbReport::Flags::Take(read, Base + 0x3F00);
    Check(flags.blocks.size() == 2 && flags.per_block == 1000, "the blocks");
    Check(flags.On(14007810) && !flags.On(14007811) && !flags.On(5), "a flag's bit");
    Check(flags.Count() == 1 + 4 + 2 + 4, "how many are on");
    const std::string altars = flags.Altars();
    Check(altars.starts_with("altar 1: dungeon m29_10_5a_00, lanterns 7810, 1 flags of its dungeon on\naltar 2: "), altars.c_str());
    const std::string file = flags.File();
    Check(file.starts_with("BBFLAGS1") && file.size() == 8 + 12 + 2 * (4 + 125), "flags.bin");
    Check(BbReport::Flags::Take(read, 0x20).blocks.empty(), "no game, no flags");
}
} // namespace

/// The sound before the press: the newest seconds, oldest first, and two .wav files of it. With a
/// folder they go there, for a decoder to read.
void Played(const char* folder) {
    BbReport::Sound sound{1};
    std::vector<float> stereo;
    for (int i = 0; i < 60000; ++i) { // 1.25 s: the first quarter is gone
        const float v = 0.5f * std::sin(float(i) * 0.05f);
        stereo.push_back(v), stereo.push_back(i >= 12000 ? -v : 1.0f);
    }
    for (size_t at = 0; at < stereo.size(); at += 512) {
        sound.Add(std::span{stereo}.subspan(at, std::min<size_t>(512, stereo.size() - at)));
    }
    const std::vector<int16_t> played = sound.Take();
    Check(played.size() == 96000, "a second of stereo");
    Check(played[1] == int16_t(-stereo[24000] * 32767.0f) &&
              played.back() == int16_t(stereo.back() * 32767.0f),
          "the newest second, oldest first");
    sound.Dry(9000);
    Equal(sound.DryText(10500), "the sound output ran dry 1 times: -1.500\n", "when it ran dry");
    const std::string plain = BbReport::PlainWav(played), small = BbReport::SmallWav(played);
    Check(plain.starts_with("RIFF") && plain.size() > 192000 && small.starts_with("RIFF"),
          "two .wav files");
    Check(small.size() < plain.size() / 3, "the one to send is a quarter of it");
    uint32_t whole = 0;
    std::memcpy(&whole, small.data() + 4, 4);
    Check(whole + 8 == small.size(), "its length in its head");
    if (folder) {
        for (const auto& [name, data] :
             {std::pair{"/plain.wav", &plain}, std::pair{"/small.wav", &small}}) {
            if (FILE* f = std::fopen((std::string{folder} + name).c_str(), "wb")) {
                std::fwrite(data->data(), 1, data->size(), f);
                std::fclose(f);
            }
        }
    }
}

/// A cloth of 20 by 20 squares of 2 cm, one corner of it 1.5 m too low: once only on the GPU, once in
/// the game's memory too, once nowhere.
void Shapes() {
    namespace fs = std::filesystem;
    constexpr uint32_t Side = 21, Stride = 20, Index = 0x9000, Vertex = 0x20000, Low = 5 * Side + 7;
    const fs::path folder = fs::temp_directory_path() / "bbport-shapes-test";
    std::vector<uint16_t> indices;
    for (uint32_t y = 0; y + 1 < Side; ++y) {
        for (uint32_t x = 0; x + 1 < Side; ++x) {
            const auto at = uint16_t(y * Side + x);
            for (const int add : {0, 1, int(Side), 1, int(Side) + 1, int(Side)}) {
                indices.push_back(uint16_t(at + add));
            }
        }
    }
    const auto cloth = [&](bool torn) {
        std::vector<char> bytes(Side * Side * Stride);
        for (uint32_t i = 0; i < Side * Side; ++i) {
            const float at[3] = {float(i % Side) * 0.02f, 1.5f - float(i / Side) * 0.02f - (torn && i == Low ? 1.5f : 0), 0};
            std::memcpy(&bytes[i * Stride], at, sizeof(at));
        }
        return bytes;
    };
    const auto write = [&](const char* name, const std::vector<char>& vertices) {
        // The vertices in two overlapping ranges, as a report's are.
        std::ofstream file(folder / name, std::ios::binary);
        const auto range = [&](uint64_t address, const void* data, uint64_t size) {
            const uint64_t head[2] = {address, size};
            file.write(reinterpret_cast<const char*>(head), sizeof(head));
            file.write(static_cast<const char*>(data), std::streamsize(size));
        };
        range(Vertex + 4000, &vertices[4000], vertices.size() - 4000);
        range(Index, indices.data(), indices.size() * 2);
        range(Vertex, vertices.data(), 5000);
    };
    const auto report = [&](bool gpu, bool game) {
        fs::create_directories(folder);
        std::ofstream(folder / "draws.txt") << "draw 7 pass 4 vs 0a ps 0b indices " << indices.size()
            << " instances 1\n  vb 0 0x20000 stride 20 records 441\n  vb 1 0x2000c stride 20 records 441\n"
               "  ib 0x9000 count " << indices.size() << " bytes 2\n  tex 0x1 Bc7 4x4\n";
        write("gpu.bin", cloth(gpu));
        write("draws.bin", cloth(game));
        return BbReport::TornShapes(folder);
    };
    Equal(report(false, false), "1 models looked at, 0 with torn triangles\n", "a whole cloth");
    const std::string torn = "1 models looked at, 1 with torn triangles\n"
                             "draw 7 pass 4 vs 0a ps 0b indices 2400 instances 1\n"
                             "  6 of 800 triangles torn, up to 1.52 long, usual 0.028\n"
                             "  corner 112 at 0.14 -0.1 0";
    Equal(report(true, false), torn + ", in the game's memory 0.14 1.4 0\n", "torn on the GPU only");
    Equal(report(true, true), torn + ", the same in the game's memory\n", "torn by the game itself");
    std::error_code ec;
    fs::remove_all(folder, ec);
    Equal(BbReport::TornShapes(folder), "0 models looked at, 0 with torn triangles\n", "no report");
}

int main(int argc, char** argv) {
    if (argc == 3 && std::strcmp(argv[1], "shapes") == 0) {
        std::fputs(BbReport::TornShapes(argv[2]).c_str(), stdout);
        return 0;
    }
    Pictures(argc > 1 ? argv[1] : nullptr);
    Played(argc > 1 ? argv[1] : nullptr);
    LeavesOut();
    Before();
    EventFlags();
    Shapes();
    if (failures == 0) {
        std::printf("bug-report-test: ok\n");
    }
    return failures != 0;
}
