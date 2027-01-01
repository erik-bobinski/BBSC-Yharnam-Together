// SPDX-License-Identifier: GPL-2.0-or-later
#include "bbport_glitch_report.h"

#include <algorithm>
#include <array>
#include <atomic>
#include <chrono>
#include <cstdarg>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <deque>
#include <filesystem>
#include <future>
#include <memory>
#include <mutex>
#include <random>
#include <thread>
#include <vector>
#include <miniz.h>
#include <sys/uio.h>
#include <unistd.h>
#include "../bbcoop.h"
#include "bbcoop_revision.h"
#include "bbport_guest_hooks.h"
#include "bbport_null_tables.h"
#include "bbport_report_flags.h"
#include "bbport_report_history.h"
#include "bbport_report_scrub.h"
#include "bbport_report_shapes.h"
#include "bbport_report_sound.h"
#include "bbport_settings.h"
#include "video_core/renderer_vulkan/vk_report_pictures.h"

extern "C" int runtime_memory_vma_info(uintptr_t address, int* prot, int* type, uintptr_t* end);

namespace BbGlitch {
namespace {
namespace fs = std::filesystem;
using Clock = std::chrono::steady_clock;

std::atomic<uint32_t> frames{0}, worst_us{0};
std::atomic<int64_t> message_from{0}, message_until{0};
std::atomic<Notice> message{Notice::None};
std::atomic<bool> busy{false};
std::atomic<int64_t> flipped_ms{0}; ///< the last presented frame
std::mutex wanted_mutex;
std::string wanted_capture, wanted_picture;
std::mutex flight_mutex;
std::deque<std::string> flight; ///< the last ten minutes, a line a second
constexpr size_t FlightSeconds = 600;
constexpr size_t KeptReports = 20; ///< the newest ones; their big files: KeepsBigFiles
BbReport::Lines moves{512u << 10}; ///< who stood where, ten times a second while anybody moves
BbReport::Sound sound{40};         ///< what the game played
constexpr char FlightHeader[] = "time,map,fps,worst_ms,gx_gpu_free_kib,gx_gpu_blocks,gx_cpu_free_kib,texture_"
                                "free_mib,model_free_mib,null_walks,draws_skipped,null_pointers,party\n";

void Say(Notice what, int seconds) {
    message.store(what);
    message_from.store(NowMs() + (what == Notice::Saving || what == Notice::SavingForTeam ? 200 : 0)); // not over what picture.png is of
    message_until.store(NowMs() + seconds * 1000);
}

/// A copy of the process's own memory that does not fault on what is not there.
bool Copy(uint64_t address, void* to, size_t size) {
    iovec local{to, size}, remote{reinterpret_cast<void*>(address), size};
    return process_vm_readv(getpid(), &local, 1, &remote, 1, 0) == ssize_t(size);
}
uint64_t Read(uint64_t address) {
    uint64_t value = 0;
    return address >= 0x10000 && Copy(address, &value, sizeof(value)) ? value : 0;
}

constexpr uint64_t Image = 0x800000000;
struct Heaps {
    uint64_t gpu_free, gpu_blocks, cpu_free, textures_free, models_free;
};
/// The 1.09 eboot's heap objects (docs/BBPORT.md): the GX device's two, then textures and models.
Heaps ReadHeaps() {
    const uint64_t device = Read(Read(Image + 0x55406c8));
    const uint64_t gpu = device ? Read(device + 0xdc18) : 0, cpu = device ? Read(device + 0xdc10) : 0;
    return {gpu ? Read(gpu + 0x28) : 0, gpu ? Read(gpu + 0x30) : 0, cpu ? Read(cpu + 0x28) : 0,
            device ? Read(Image + 0x569cdd0 + 0xe0) : 0, device ? Read(Image + 0x569cf28 + 0x10) : 0};
}

std::string Format(const char* format, ...) {
    char line[512];
    va_list args;
    va_start(args, format);
    std::vsnprintf(line, sizeof(line), format, args);
    va_end(args);
    return line;
}

std::string Stamp(const char* format) {
    const std::time_t now = std::time(nullptr);
    std::tm parts{};
#ifdef _WIN32
    localtime_s(&parts, &now);
#else
    localtime_r(&now, &parts);
#endif
    char text[64];
    std::strftime(text, sizeof(text), format, &parts);
    return text;
}

std::string Party() {
    bbcoop_panel panel{};
    std::string out;
    if (bbcoop_party_panel(&panel)) {
        static constexpr const char* vitals[] = {"off", "up", "down", "dead", "spectating"};
        out = Format("me %s", vitals[std::clamp(panel.vital, 0, 4)]);
        for (int i = 0; i < std::min<int>(panel.member_count, BBCOOP_PANEL_MEMBERS); ++i) {
            const auto& m = panel.members[i];
            out += Format("; member %d %s %s hp %d/%d", i + 1, vitals[std::clamp(m.vital, 0, 4)],
                          m.here ? "here" : "elsewhere", m.hp, m.hp_max);
        }
    }
    return out;
}

std::mutex scrub_mutex;
BbReport::Scrub scrub; ///< everybody this session has shown, noted as it goes: a stuck game may not say

/// The players, teams and worlds the game knows of: none of them is named in what a player sends.
void NoteNames() {
    const auto lobby = std::make_unique<bbcoop_lobby>();
    const bool known = bbcoop_lobby_view(lobby.get()) != 0;
    bbcoop_panel panel{};
    const bool party = bbcoop_party_panel(&panel) != 0;
    std::scoped_lock lock{scrub_mutex};
    if (party) {
        for (int i = 0; i < std::min<int>(panel.member_count, BBCOOP_PANEL_MEMBERS); ++i) {
            scrub.Player(panel.members[i].name);
        }
    }
    if (!known) {
        return;
    }
    scrub.Player(lobby->me);
    scrub.Player(lobby->team);
    scrub.Player(lobby->code);
    const auto entries = [](const auto& list, int count) {
        for (int i = 0; i < std::min<int>(count, int(std::size(list))); ++i) {
            scrub.Player(list[i].name);
            scrub.Player(list[i].id);
        }
    };
    entries(lobby->members, lobby->member_count);
    entries(lobby->players, lobby->player_count);
    entries(lobby->invites, lobby->invite_count);
    entries(lobby->friends, lobby->friend_count);
    entries(lobby->requests, lobby->request_count);
    entries(lobby->sent, lobby->sent_count);
    entries(lobby->search, lobby->search_count);
    entries(lobby->asks, lobby->ask_count);
    entries(lobby->open_teams, lobby->open_count);
    entries(lobby->worlds, lobby->world_count);
    for (int i = 0; i < std::min<int>(lobby->world_count, BBCOOP_LOBBY_WORLDS); ++i) {
        const std::string_view who = lobby->worlds[i].characters; // "Kaniel, Ada"
        for (size_t at = 0; at < who.size();) {
            const size_t end = std::min(who.find(", ", at), who.size());
            scrub.Player(who.substr(at, end - at));
            at = end + 2;
        }
    }
}

/// This player and its teammates: "0x23000000 -454.88 1595.57 -824.44; 0x23000000 ...".
std::string Places() {
    std::array<bbcoop_report_place, 1 + BBCOOP_PANEL_MEMBERS> places{};
    const int count = bbcoop_report_places(places.data(), int(places.size()));
    std::string out;
    for (int i = 0; i < count; ++i) {
        const auto& p = places[i];
        out += (i == 0 ? "" : "; ") + Format("%#010x", p.map) + (p.known ? Format(" %.2f %.2f %.2f", p.x, p.y, p.z) : " -");
    }
    return out;
}

void Recorder() {
    {
        const auto env = [](const char* name) {
            const char* value = std::getenv(name);
            return std::string{value ? value : ""};
        };
        std::scoped_lock lock{scrub_mutex};
        scrub.Folder(env("USERPROFILE"));
        scrub.Folder(env("HOME"));
        scrub.Player(env("BB_SHADNET_NPID"));
        scrub.Secret(env("BB_SHADNET_PASSWORD"));
        scrub.Secret(env("BB_SHADNET_SERVER_KEY"));
    }
    Alarm alarm;
    auto last = Clock::now();
    const char* trigger = std::getenv("BB_GLITCH_TRIGGER"); // the rig: a report once this file is there
    std::string stood;
    int64_t stood_ms = 0;
    for (int tenths = 1;; ++tenths) {
        std::this_thread::sleep_for(std::chrono::milliseconds(100));
        if (std::string places = Places(); places != stood || NowMs() - stood_ms >= 10'000) {
            stood_ms = NowMs();
            stood = places;
            moves.Add(stood_ms, std::move(places));
        }
        if (tenths % 10 != 0) {
            continue;
        }
        const auto now = Clock::now();
        const double seconds = std::chrono::duration<double>(now - last).count();
        last = now;
        const Heaps h = ReadHeaps();
        const auto null = BbNullTables::Total();
        std::string line = Format("%s,%#x,%.1f,%.1f,%llu,%llu,%llu,%llu,%llu,%llu,%llu,%llu,",
                                  Stamp("%H:%M:%S").c_str(),
                                  bbcoop_current_map(), frames.exchange(0) / seconds, worst_us.exchange(0) / 1000.0,
                                  (unsigned long long)(h.gpu_free >> 10), (unsigned long long)h.gpu_blocks,
                                  (unsigned long long)(h.cpu_free >> 10), (unsigned long long)(h.textures_free >> 20),
                                  (unsigned long long)(h.models_free >> 20), (unsigned long long)null.null_root_walks,
                                  (unsigned long long)null.vertex_skips, (unsigned long long)null.game_pointers) +
                           Party() + "\n";
        {
            std::scoped_lock lock{flight_mutex};
            flight.push_back(std::move(line));
            if (flight.size() > FlightSeconds) {
                flight.pop_front();
            }
        }
        static int until_names = 0;
        if (--until_names < 0) {
            until_names = 15;
            NoteNames();
        }
        if (alarm.Take(null.vertex_skips, h.gpu_free, h.gpu_blocks != 0)) {
            Press("the game: draws without their tables, or no room left in the GX heap");
        }
        std::error_code ec;
        if (trigger && fs::remove(trigger, ec)) {
            Press("the rig");
        }
    }
}

fs::path LogFolder() {
    if (const char* log = std::getenv("BB_LOG_FILE"); log && log[0]) {
        return fs::path(log).parent_path();
    }
    const char* user = std::getenv("BB_USER_DIR");
    return fs::path(user && user[0] ? user : "user") / "log";
}

void Save(const fs::path& path, const std::string& text) {
    if (FILE* f = std::fopen(path.string().c_str(), "wb")) {
        std::fwrite(text.data(), 1, text.size(), f);
        std::fclose(f);
    }
}

/// The game's memory without its texture and model heaps: records of address, size and bytes, blocks
/// of zeros left out. Threads run on meanwhile: objects may be seen half changed. The main heap is as
/// big as those (780 MiB) and holds the characters, the cutscenes and the files being loaded.
uint64_t SaveMemory(const fs::path& path) {
    FILE* f = std::fopen(path.string().c_str(), "wb");
    if (!f) {
        return 0;
    }
    constexpr uint64_t Block = 1 << 16;
    std::vector<uint8_t> bytes(Block);
    static const std::vector<uint8_t> zeros(Block);
    uint64_t written = 0;
    const auto save = [&](uint64_t from, uint64_t to) {
        for (uint64_t at = from; at < to; at += Block) {
            const uint64_t size = std::min(Block, to - at);
            if (Copy(at, bytes.data(), size) && std::memcmp(bytes.data(), zeros.data(), size) != 0) {
                const uint64_t head[2] = {at, size};
                std::fwrite(head, 1, sizeof(head), f);
                written += std::fwrite(bytes.data(), 1, size, f);
            }
        }
    };
    save(Image + 0x5290000, Image + 0x5e20000); // the eboot's data
    constexpr uint64_t MainHeapPointer = 0x5540408; // its size at +0x10, its start at +0x28
    const uint64_t main = Read(Image + MainHeapPointer), main_heap = Read(main + 0x28);
    for (uint64_t at = 0x1000000000; at < 0x1300000000;) {
        int prot = 0, type = -1;
        uintptr_t end = 0;
        if (!runtime_memory_vma_info(at, &prot, &type, &end) || end <= at) {
            at += 1 << 20;
            continue;
        }
        if (end - at < (700ull << 20)) { // textures and models: more
            save(at, end);
        } else if (main_heap >= at && main_heap < end) {
            save(main_heap & ~(Block - 1), std::min<uint64_t>(end, main_heap + Read(main + 0x10) + Block));
        }
        at = end;
    }
    std::fclose(f);
    return written;
}

std::string Load(const fs::path& path) {
    std::string text;
    if (FILE* f = std::fopen(path.string().c_str(), "rb")) {
        std::array<char, 1 << 16> part;
        while (const size_t n = std::fread(part.data(), 1, part.size(), f)) {
            text.append(part.data(), n);
        }
        std::fclose(f);
    }
    return text;
}

/// small.zip: what a player sends. Nobody is named in its texts (bbport_report_scrub.h), and the
/// game's memory and the draws' data stay out of it.
void Pack(const fs::path& folder, const std::string& sound_wav) {
    mz_zip_archive zip{};
    if (!mz_zip_writer_init_heap(&zip, 0, 1 << 20)) {
        return;
    }
    const auto add = [&](const std::string& name, const std::string& data, int level) {
        if (!data.empty()) {
            mz_zip_writer_add_mem(&zip, name.c_str(), data.data(), data.size(), mz_uint(level));
        }
    };
    for (const char* name : {"state.txt", "flight.csv", "detail.txt", "console.txt", "shad_log.txt", "settings.ini",
                             "freeze.txt"}) {
        std::string text = Load(folder / name);
        std::scoped_lock lock{scrub_mutex};
        add(name, scrub(std::move(text)), 6);
    }
    for (const char* name :
         {"picture.jpg", "input.txt", "moves.txt", "sounds.txt", "flags.bin", "team-flags.txt",
          "frame.txt", "frame-2.txt", "frame-3.txt", "draws.txt", "shapes.txt"}) {
        add(name, Load(folder / name), name == std::string_view{"picture.jpg"} ? 0 : 6);
    }
    add("sound.wav", sound_wav, 0);
    std::error_code ec;
    for (const char* pictures : {"before", "after"}) {
        for (const auto& entry : fs::directory_iterator(folder / pictures, ec)) {
            add(std::string{pictures} + "/" + entry.path().filename().string(), Load(entry.path()), 0);
        }
    }
    void* data = nullptr;
    size_t size = 0;
    if (mz_zip_writer_finalize_heap_archive(&zip, &data, &size)) {
        Save(folder / "small.tmp", {static_cast<const char*>(data), size});
        mz_free(data);
        fs::rename(folder / "small.tmp", folder / "small.zip", ec); // whole under its name
    }
    mz_zip_writer_end(&zip);
}

/// The big files of the newest few reports only, and no more reports than anybody looks at.
void Tidy(const fs::path& logs) {
    std::error_code ec;
    std::vector<fs::path> reports;
    for (const auto& entry : fs::directory_iterator(logs, ec)) {
        const std::string name = entry.path().filename().string();
        if (entry.is_directory(ec) && name.size() == 22 && name.starts_with("glitch-") && name[15] == '-') {
            reports.push_back(entry.path());
        }
    }
    std::ranges::sort(reports, std::greater{});
    const auto space = fs::space(logs, ec);
    const uint64_t room = ec ? 0 : space.available;
    size_t newer[2] = {}; // of a teammate's or the game's, of this player's own
    for (size_t i = 0; i < reports.size(); ++i) {
        if (i >= KeptReports) {
            fs::remove_all(reports[i], ec);
            continue;
        }
        const bool own = Load(reports[i] / "state.txt").find(std::string{"asked for by "} + OwnPress) != std::string::npos;
        const KeptFiles kept = KeepsBigFiles(own, newer[own]++, room);
        for (const char* name : {"draws.bin", "draws-2.bin", "draws-3.bin", "gpu.bin", "gpu-2.bin", "gpu-3.bin"}) {
            if (!kept.draws) {
                fs::remove(reports[i] / name, ec);
            }
        }
        if (!kept.memory) {
            fs::remove(reports[i] / "memory.bin", ec);
        }
    }
}

/// What `make` gives, or `instead` after three seconds: a stuck game may hold a lock it waits for.
template <typename Make>
std::string Within(Make make, const char* instead) {
    auto result = std::make_shared<std::promise<std::string>>();
    auto answer = result->get_future();
    std::thread([result, make] { result->set_value(make()); }).detach();
    return answer.wait_for(std::chrono::seconds(3)) == std::future_status::ready ? answer.get() : instead;
}

/// Where the player stands, the team and its rules, the lit lamps.
std::string Session() {
    std::string out;
    const auto map = std::make_unique<bbcoop_map>();
    // The game thread reads the lamps while the map screen is up, every 0.4 s: asked for a moment.
    bool seen = false;
    for (int i = 0; i < 12 && !(seen && map->has_me); ++i) {
        seen = bbcoop_map_view(map.get(), 1) != 0;
        std::this_thread::sleep_for(std::chrono::milliseconds(100));
    }
    bbcoop_map_view(std::make_unique<bbcoop_map>().get(), 0);
    if (seen) {
        out += "places, this player's first: " + Places() + Format(", the camera facing %.2f\n", map->heading);
        out += "lit lamps:";
        for (int i = 0; i < std::min<int>(map->lamp_count, BBCOOP_MAP_LAMPS); ++i) {
            out += map->lamps[i].lit ? " " + std::to_string(map->lamps[i].warp_point) : "";
        }
        out += "\nareas with their boss down:";
        for (int i = 0; i < std::min<int>(map->cleared_count, int(std::size(map->cleared))); ++i) {
            out += Format(" %#010x", map->cleared[i]);
        }
        out += "\n";
    }
    const auto lobby = std::make_unique<bbcoop_lobby>();
    if (!bbcoop_lobby_view(lobby.get())) {
        return out + "co-op: off\n";
    }
    out += Format("co-op: %s, %s, team of %d, %s%s\n", lobby->signed_in ? "signed in" : "not signed in",
                  !lobby->in_team ? "in no team" : lobby->leader ? "leads the team" : "in a team", lobby->member_count,
                  lobby->started ? "started" : "not started", lobby->in_hunt ? ", in the team's world" : "");
    for (int i = 0; i < std::min<int>(lobby->member_count, BBCOOP_LOBBY_TEAM); ++i) {
        const auto& m = lobby->members[i];
        out += Format("team member %d: %s%s\n", i + 1,
                      m.state == BBCOOP_LOBBY_PLAYING ? "playing" : m.state == BBCOOP_LOBBY_TITLE ? "at the title" : "offline",
                      m.ready ? ", ready" : "");
    }
    out += Format("rules%s: rot %d travel %d vote %d scale %d tempo %d friendly fire %d hp %.2f (bosses %.2f) damage %.2f poise %.2f "
                  "death %d invaders %d\n",
                  lobby->in_team ? "" : " kept for the next team, not in use", lobby->rule_rot, lobby->rule_travel,
                  lobby->rule_vote, lobby->rule_scale, lobby->rule_tempo,
                  lobby->rule_friendly_fire, lobby->rule_hp, lobby->rule_boss_hp, lobby->rule_damage, lobby->rule_poise,
                  lobby->death_mode, lobby->allow_invaders);
    if (lobby->notice[0]) {
        out += Format("the server's last refusal: %s\n", lobby->notice);
    }
    return out;
}

/// The altars and the flags as this game has them, and where the server's copy differs.
std::string World(const fs::path& folder) {
    const auto flags = BbReport::Flags::Take(
        [](uint64_t at, void* to, size_t size) { return Copy(at, to, size); });
    if (flags.blocks.empty()) {
        return "event flags: none (no save loaded)\n";
    }
    Save(folder / "flags.bin", flags.File());
    std::string out = Format("event flags: %zu on in %zu blocks\n", flags.Count(), flags.blocks.size()) + flags.Altars();
    std::vector<int32_t> team(200'000);
    char line[512] = "";
    team.resize(size_t(bbcoop_report_team_world(line, sizeof(line), team.data(), int(team.size()))));
    out += line;
    if (!team.empty()) {
        std::string list;
        size_t missing = 0;
        for (const int flag : team) {
            list += std::to_string(flag) + "\n";
            missing += !flags.On(flag);
        }
        Save(folder / "team-flags.txt", list);
        out += Format("the server's world has %zu flags on, %zu of them off here (tools/re/glitch_state.py lists them)\n",
                      team.size(), missing);
    }
    return out;
}

/// The saves as they are on the disk, for whoever is to play from there: savedata\1\... as the
/// launcher's "Bring saves from another folder" takes them.
void CopySaves(const fs::path& to) {
    const char* set = std::getenv("BB_USER_DIR");
    const fs::path user = set && set[0] ? set : "user";
    std::error_code ec;
    std::vector<fs::path> roots{user / "savedata"};
    for (const auto& home : fs::directory_iterator(user / "home", ec)) {
        roots.push_back(home.path() / "savedata");
    }
    mz_zip_archive zip{};
    if (!mz_zip_writer_init_heap(&zip, 0, 1 << 20)) {
        return;
    }
    size_t taken = 0;
    for (const auto& root : roots) {
        for (auto at = fs::recursive_directory_iterator(root, ec); !ec && at != fs::recursive_directory_iterator{};
             at.increment(ec)) {
            if (!at->is_regular_file(ec)) {
                continue;
            }
            const std::string data = Load(at->path());
            taken += data.size();
            if (taken > (256u << 20)) { // no hunter's saves are that big
                break;
            }
            const std::string name = fs::relative(at->path(), user, ec).generic_string();
            mz_zip_writer_add_mem(&zip, name.c_str(), data.data(), data.size(), 6);
        }
    }
    void* data = nullptr;
    size_t size = 0;
    if (taken != 0 && mz_zip_writer_finalize_heap_archive(&zip, &data, &size)) {
        Save(to, {static_cast<const char*>(data), size});
        mz_free(data);
    }
    mz_zip_writer_end(&zip);
}

void Write(std::string why, uint32_t id, int64_t pressed) {
    const fs::path logs = LogFolder(), folder = logs / ("glitch-" + Stamp("%Y%m%d-%H%M%S"));
    std::error_code ec;
    fs::create_directories(folder, ec);
    const auto space = fs::space(logs, ec);
    const uint64_t room = ec ? 0 : space.available;
    const bool draws = room > (2ull << 30);
    {
        std::scoped_lock lock{wanted_mutex};
        wanted_picture = (folder / "").string() + "picture.png";
        wanted_capture = draws ? (folder / "").string() : "";
    }
    // First what a stuck game cannot keep from the report.
    Save(folder / "detail.txt", LogBefore(pressed));
    Save(folder / "input.txt", PadBefore(pressed));
    Save(folder / "moves.txt", moves.Text(pressed));
    const std::vector<int16_t> played = sound.Take();
    Save(folder / "sound.wav", BbReport::PlainWav(played));
    Save(folder / "sounds.txt",
         sound.DryText(pressed) +
             Within(
                 [pressed] {
                     std::string text(512u << 10, '\0');
                     text.resize(std::min(bbcoop_report_sounds(text.data(), text.size(), pressed),
                                          text.size() - 1));
                     return text;
                 },
                 "no answer\n"));
    std::string recorded = FlightHeader;
    {
        std::scoped_lock lock{flight_mutex};
        for (const auto& line : flight) {
            recorded += line;
        }
    }
    Save(folder / "flight.csv", recorded);
    const char* config = std::getenv("BB_CONFIG");
    fs::copy_file(config && config[0] ? config : "bbport.ini", folder / "settings.ini",
                  fs::copy_options::overwrite_existing, ec);
    if (const auto stalled = bbcoop_game_stalled_ms(); stalled != 0) {
        Save(folder / "freeze.txt", Within([] {
                 std::string text(16 << 10, '\0');
                 bbcoop_report_freeze(text.data(), text.size());
                 return text.substr(0, text.find('\0'));
             }, "no answer\n"));
    }
    if (BbSettings::Get().report_save) {
        CopySaves(folder / "save.zip");
    }
    const Heaps h = ReadHeaps();
    const auto null = BbNullTables::Total();
    std::string state =
        Format("Bug report %s, build %s\nmoment %08x, asked for by %s\n", Stamp("%Y-%m-%d %H:%M:%S").c_str(),
               BB_SCM_REV, id, why.c_str()) +
        Within([] { return Format("map %#010x\nparty: %s\n", bbcoop_current_map(), Party().c_str()); },
               "party: no answer\n") +
        Format("GX heap GPU-visible %llu bytes free, %llu blocks; CPU %llu bytes free\ntexture heap %llu "
               "bytes free, model heap %llu bytes free\n",
               (unsigned long long)h.gpu_free, (unsigned long long)h.gpu_blocks, (unsigned long long)h.cpu_free,
               (unsigned long long)h.textures_free, (unsigned long long)h.models_free) +
        Format("table walks with a null root %llu, draws skipped %llu, null pointers from the game %llu\n",
               (unsigned long long)null.null_root_walks, (unsigned long long)null.vertex_skips,
               (unsigned long long)null.game_pointers);
    Save(folder / "state.txt", state);
    state += Within(Session, "session: no answer\n");
    state += Within([folder] { return World(folder); }, "world: no answer\n");
    Save(folder / "state.txt", state);
    const auto begin = Clock::now();
    const uint64_t memory = room > RoomForMemory ? SaveMemory(folder / "memory.bin") : 0;
    std::printf("Bug report (%s): %llu MiB of memory in %.1f s, in %s\n", why.c_str(), (unsigned long long)(memory >> 20),
                std::chrono::duration<double>(Clock::now() - begin).count(), folder.string().c_str());
    std::fflush(stdout);
    // The picture and the draws come from the next frames, on their own threads.
    const auto there = [&](const char* name) { return fs::exists(folder / name, ec); };
    for (int i = 0; i < 80 && !(there("picture.jpg") && (!draws || (there("draws-3.txt") && there("gpu-3.bin")))); ++i) {
        std::this_thread::sleep_for(std::chrono::milliseconds(100));
    }
    if (there("draws.txt") && there("gpu.bin")) {
        try {
            Save(folder / "shapes.txt", BbReport::TornShapes(folder));
        } catch (const std::exception& error) { // a full disk or memory: the report goes on without
            std::printf("Bug report: no shapes.txt (%s)\n", error.what());
        }
    }
    const int pictures = Vulkan::ReportPictures::Save((folder / "").string(), pressed, 3000);
    for (const char* name : {"console.txt", "shad_log.txt"}) {
        fs::copy_file(logs / name, folder / name, fs::copy_options::overwrite_existing, ec);
    }
    Within([] { return NoteNames(), std::string{}; }, "");
    Pack(folder, BbReport::SmallWav(played));
    Tidy(logs);
    std::printf("Bug report: %d small pictures, %llu KiB to send in %s\n", pictures,
                (unsigned long long)(fs::file_size(folder / "small.zip", ec) >> 10), (folder / "small.zip").string().c_str());
    std::fflush(stdout);
    Say(there("small.zip") ? Notice::Saved : Notice::Failed, 8);
    busy.store(false);
}
} // namespace

namespace {
void Start(std::string why, uint32_t id, Notice notice) {
    Vulkan::ReportPictures::Start();
    Say(notice, 30);
    std::thread(Write, std::move(why), id, NowMs()).detach();
}

/// Room peers' thread: a teammate saved a report and asks for one of the same moment.
void OnTeamAsks(uint32_t id) {
    if (BbSettings::Get().report_with_team && !busy.exchange(true)) {
        Start("a teammate", id, Notice::SavingForTeam);
    }
}

/// A game that neither ticks nor shows a frame for a while: the player will close it, and with it
/// what tells why. Once per freeze. On a thread of its own: the recorder's may wait for the game.
void Watchdog() {
    constexpr int64_t Frozen = 15'000;
    uint32_t loads = 0;
    for (bool told = false;;) {
        std::this_thread::sleep_for(std::chrono::seconds(1));
        if (const uint32_t endless = bbcoop_endless_loads(); endless != std::exchange(loads, endless)) {
            Press("the game: a loading screen does not end");
        }
        const bool frozen = bbcoop_game_stalled_ms() >= Frozen && NowMs() - flipped_ms.load() >= Frozen;
        if (frozen && !told) {
            Press("the game: it froze");
        }
        told = frozen;
    }
}
} // namespace

void SaveBeforeCrash() {
    if (!Enabled()) {
        return;
    }
    const auto now = NowMs();
    Save(LogFolder() / Format("crash-%lld-before.txt", (long long)std::time(nullptr)),
         "Seconds before the crash. The log:\n" + LogBefore(now) + "\nWho stood where:\n" + moves.Text(now) +
             "\nThe pad, milliseconds from 120 s before (BB_PAD_REPLAY's lines):\n" + PadBefore(now));
}

void OnFlip() {
    if (!Enabled()) {
        return;
    }
    flipped_ms.store(NowMs(), std::memory_order_relaxed);
    static Clock::time_point last = Clock::now();
    const auto now = Clock::now();
    const auto us = uint32_t(std::chrono::duration_cast<std::chrono::microseconds>(now - last).count());
    last = now;
    frames.fetch_add(1, std::memory_order_relaxed);
    if (us > worst_us.load(std::memory_order_relaxed)) {
        worst_us.store(us, std::memory_order_relaxed);
    }
    static const bool started = [] {
        std::thread(Recorder).detach();
        std::thread(Watchdog).detach();
        bbcoop_report_on_ask(OnTeamAsks);
        return true;
    }();
    (void)started;
}

void Press(const char* why) {
    if (!Enabled() || busy.exchange(true)) {
        return;
    }
    const auto id = uint32_t(std::random_device{}());
    Start(why, id, Notice::Saving);
    std::thread([id] { // a link loses packets; the teammates' games take the first
        for (int i = 0; i < 3; ++i) {
            bbcoop_report_ask_team(id);
            std::this_thread::sleep_for(std::chrono::milliseconds(100));
        }
    }).detach();
}

std::string TakeCapture() {
    std::scoped_lock lock{wanted_mutex};
    return std::exchange(wanted_capture, {});
}

std::string TakePicture() {
    std::scoped_lock lock{wanted_mutex};
    return std::exchange(wanted_picture, {});
}

Notice Message() {
    const auto now = NowMs();
    return now >= message_from.load() && now < message_until.load() ? message.load() : Notice::None;
}

} // namespace BbGlitch

extern "C" void bbgpu_note_sound(const float* stereo, uint32_t frames) {
    BbGlitch::sound.Add({stereo, size_t(frames) * 2});
}

extern "C" void bbgpu_note_sound_dry(void) {
    BbGlitch::sound.Dry(BbGlitch::NowMs());
}
