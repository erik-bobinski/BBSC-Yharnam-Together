# Seamless co-op on the native port (Bloodborne PC)

`bbport/` is [Supermedo/bloodborne_pc](https://github.com/Supermedo/bloodborne_pc) (branch
`windows`, v1.6), imported with its history, with
[AdrianCsT/bloodborne_pc](https://github.com/AdrianCsT/bloodborne_pc) 1.6.16 merged in
(deadinside28's 0.4 on Windows and its fixes; both are subtree merges into `bbport/`, so later
releases merge with `git merge -X subtree=bbport <ref>`). Upstream 0.5 is not in yet: its new
modules are Linux-only (local branch `merge-0.5` holds the resolved merge, unported). The game's
own x86-64 code runs natively on a small
C runtime (`bbport/src`) with shadPS4's renderer (`bbport/gpu`). The seamless co-op runs on it
as it does in the emulator, from the same sources: nothing in `emulator/src/core/bloodborne_*`
is copied or forked. All players must run the same build; the port and the emulator play on the
same shadNet server and backend.

## How it is wired

- `bbport/gpu/bbcoop.h` is the C interface the loader and the runtime call; `bbport/gpu/bbcoop/`
  implements it with the emulator's co-op code compiled in unchanged (the `bbnet` library in
  `bbport/gpu/CMakeLists.txt`). The port's own headers (`gpu/shim`, `gpu/shadps4`) come first on
  the include path, `emulator/src` last.
- Hooks: `bbcoop/guest_hooks.cpp` installs them with the emulator's trampoline generator
  (`emulator/src/core/guest_hook.{h,cpp}`, shared with `cpu_patches.cpp`). Trampolines live in a
  1 MiB executable block the loader maps next to the image (`probe.c`, `runtime_low_map`).
- Install: `bbcoop_install` runs after relocation, the community patches and the TCB rewrite,
  before the image is made read-only, so the co-op patches write the eboot directly (image
  offset 0 is the eboot's address 0, as in the emulator).
- Memory checks: `bbcoop/memory.cpp` answers the co-op code's `IsValidMapping` and
  `QueryProtection` with the guest's protections (runtime VMAs), then the image segments, then the
  host's (thread stacks), so the renderer's page tracking never fails a co-op write.
- Seams in the runtime: autoplay in `runtime_pad.c`, the save slot in `runtime_file.c`, shared
  trophies in `runtime_services.c`, the crash report in `probe.c`'s fatal exception handler.
- Network: `bbnet` compiles the emulator's `core/libraries/{network,np}` and `shadnet` (the port
  had a vendored copy of them; it is gone). `BB_ONLINE=1` turns them on; `BB_SHADNET_*` give the
  server and account (`gpu/shim/core/emulator_settings.h`, `user_manager.h`).
- Log: `BB_LOG_FILE` writes shadPS4's log format from `BB_LOG_LEVEL` (default info), which
  `tools/re/check_party_log.py` and the rig read. The build's revision is logged as
  `Run: Revision <hash>`.
- Production builds (`BB_PRODUCTION=1`, what `tools/make-release.ps1` builds) log much less, for
  frame time: `LOG_TRACE` and `LOG_DEBUG` are compiled out, and `shad_log.txt` keeps warnings and
  errors only, whatever `BB_LOG_LEVEL` says (plus `LOG_NOTICE` lines: the build revision and the
  co-op start line). Crash and freeze reports, `console.txt` and the
  co-op time and spike warnings stay. For a bug report the player sets `coop_trace=1` in
  bbport.ini (`BB_COOP_TRACE=1`): the co-op trace and the info lines come back. Work done only
  for an info line (a position trail, a hand-out list, talk answers, HTTP request dumps) checks
  `LOG_INFO_ON()` first. Dev and rig builds log as before. Every build keeps its newest 4 MiB of
  lines, info ones too, in memory for a bug report (below).

## Build

- Windows: MSYS2 CLANG64 with the packages in `bbport/packaging/windows/README.md`, then
  `tools\build-bbport.ps1 [-Src <bbport dir>] [-Test]`: `bash build.sh`, the co-op tests
  (`coop-hooks-test`, `log-file-test`) with `-Test`, and what the rig runs staged in
  `C:\bb\out\bbport` (`run.py`, `scripts`, `patches`, `bin\bb-probe.exe`).
  `tools\ci-check.ps1 -Component bbport` does the same.
- Linux: `bbport/build.sh --test`; needs clang (GCC 13 lacks deducing `this`), Vulkan headers
  with `VK_VALVE_shader_mixed_float_dot_product` (1.4.33x or newer).
  The renderer tests (`ninja -C out/gpu scene-resolution-test taa-shader-test`) run on lavapipe
  (`VK_DRIVER_FILES=.../lvp_icd.json`).

## Co-op kit for players

The port's counterpart of the shadPS4 co-op kit, unzipped into a player's Bloodborne.PC.Online
folder: `SeamlessCoopPort\` and the "... Port Co-op" launchers beside it.

- Build: `bash packaging/windows/package.sh` in the CLANG64 shell (with
  `WINPYTHON=<python.org 3.10+ python.exe>`: it otherwise takes the last Python it finds, which
  may be too old), then `tools\make-port-kit.ps1 [-Package <bbport>\out\stage\bbport-windows]
  [-Servers <shadPS4 kit>]`. It writes `C:\bb\port-kit` and `C:\bb\port-kit.zip`: the port's
  package (the launcher: its window `BLauncher.exe`, built with cargo from `launcher-ui`, and its logic,
  frozen as `_internal\BLauncherCore.exe`, so players need no Python or MSYS2), the kit's scripts from
  `tools\port-kit` (CRLF added), and the servers, backend and map event files of a shadPS4 kit.
- `tools\port-kit\tools\setup.ps1` takes the shadPS4 kit's answers when it sits beside it, copies
  the saves once (from that kit, else the install) to `user\savedata\1`, and makes
  `game\CUSA03173` (the game with its update, links only) and `game\CUSA03173-mods` (the
  install's mods plus the co-op event files), which the port reads beside the game.
- `2 - PLAY.bat` sets the same co-op variables as the shadPS4 kit plus the port's `BB_*` ones and
  runs `BLauncher.exe --run` (run.py). Logs: `user\log\shad_log.txt` and `console.txt`.
- The HOST scripts start the shadPS4 kit's servers when it is beside this one (its accounts).
  The backend runs inside `BLauncher.exe --script` (package.sh freezes the standard modules it
  needs), so the host needs no Python; its log is `user\log\backend.txt`, and
  `HOST - Stop Servers` stops it and shadnet.
- Port and shadPS4 players are never in one party (Kaniel): everyone uses the same kit. Since
  phase 6 the port plays only in teams made on its team screen, all of its co-op traffic through
  the server's UDP port 31314; shadPS4 keeps the party settings, bells and P2P.

## Public release

`tools\make-release.ps1 -Version x.y.z [-Publish]` (see the README) makes the zip for GitHub's
releases page: the same package and kit scripts, but for players who have nothing but their own
game. Its own files are in `tools\release\kit`: `tools\setup.ps1` takes a game folder (or finds
the one the launcher's Install from PKG made in `game\`), merges a separate 1.09 update folder
over it as links in `coop-game\CUSA03173`, and makes the co-op event files from the player's own
event files (`tools\party_boss_events.py` inside `BLauncher.exe`), comparing them with the hashes
in `event-reference.json`. `tools\release\check_release.py` refuses a release with game files,
saves, logs or settings in it.

## Window mode and HDR output

Port-only display settings in bbport.ini, shown on the game's System menu page "Screen" and in
the Insert menu (the launcher's Window card edits the same keys):

- `window_mode=windowed|borderless|fullscreen`: borderless is SDL 3's fullscreen at the desktop's
  mode, `fullscreen` asks for the closest exclusive display mode. Changes apply at once. Without the
  key the launcher's old `BB_FULLSCREEN=1` means borderless.
- `hdr=1`, `hdr_peak_nits`, `hdr_paper_white`, `hdr_highlights` (0..1), `hdr_scene`: HDR10 (Rec.2020, ST.2084)
  output. Offered only when the Vulkan surface lists HDR10 and SDL reports HDR on for the window's
  display (Windows HDR on); `BB_HDR=1` skips the display check, `BB_HDR=0` turns HDR off. Every
  pass up to presentation stays SDR (upscalers, frame generation, the rig's pictures); the
  presenter composes into an SDR image, draws the overlay into its own layer and encodes both into
  the swapchain (`host_passes/hdr_pass.h`, `host_shaders/hdr_output.frag`): SDR white at the paper
  white, highlights brightened toward the peak.
- `hdr_highlights` (0..1, `host_shaders/hdr_highlight.glsl`): above a knee the SDR picture's
  luminance is raised smoothly; 0.5 takes SDR white to the peak with the knee at 0.4 linear, higher
  values lower the knee, 0 keeps the SDR picture.
- `hdr_scene=1` (default): a gain map per frame (`vk_scene_hdr.h`). The upscaler hooks copy the
  scene color at the post-processing combine (cs 0x9a9cf8a9) and the finished scene before the
  first Scaleform draw; `hdr_exposure.comp` measures the tonemap's mid-tone ratio (SDR / scene
  luminance, smoothed) and `hdr_gain.comp` writes the gain (RG16F, display buffer size): the
  expansion of the UI-free scene, or the scene's luminance at that exposure over the SDR luminance
  where larger, 1 where the UI was drawn (the frame differs clearly from the UI-free copy; small
  differences come from the game's brightness curve in the display pass). Measured in the game
  (2026-10-11): Bloodborne's 16-bit scene at the combine holds little above SDR white (scene / SDR
  at the brightest 1% is 0.5-1.5, a few flame pixels more), so the expansion does most of the work.
  Frames without a scene (menus, movies) and `hdr_scene=0` expand the whole SDR frame.
  `BB_HDR_SCENE_TEST=1` makes the gain maps with SDR output too; `BB_FRAME_DUMP_TRIGGER` then saves
  them as `hdr_gain_NNN_<w>x<h>.raw` (`tools/dump_view.py` draws them). HDR output stays on through
  short drops of the display's HDR state (90 presents). Background:
  /mnt/project-files/research/hdr-feasibility.md.

## The game's fixed heaps

The 1.09 eboot sizes its heaps from a table at 0x04b36dc0 and never grows them. `ReportGxHeaps`
prints the free space of the main heap and the GX heaps with the Perf line; the bug report below
records all but the main heap.

| Heap | Size in the table | Object (from the image base) | Free bytes |
|---|---|---|---|
| Main (also files over 48 MiB) | `0x04b36dc0`: 524 MiB | [+0x5540408], its state at [+0x08] + 0x28 | +0x08 |
| GX, CPU side (per-frame commands) | `0x04b36dc8`: 276 MiB | [[+0x55406c8]] + 0xdc10 | +0x28 |
| GX, GPU-visible (resource tables, shader objects, occlusion queries) | `0x04b36dd0`: 152 MiB | [[+0x55406c8]] + 0xdc18 | +0x28 |
| Textures | `0x04b36dd8`: 2287 MiB | +0x569cdd0 | +0xe0 |
| Models | `0x04b36de0`: 886 MiB | +0x569cf28 | +0x10 |

- The main heap gets 652 MiB, or 780 with 6912 MiB of direct memory or more (`BB_MAIN_HEAP=0` leaves
  it, a number is its size in MiB): see "Loading screens that never end".
- The GPU-visible GX heap gets 280 MiB (`BB_GX_RESOURCE_HEAP=0` leaves it): about 5 MiB of the 152
  is free in the first area. When it is full, the game hands the GPU null tables, or panics
  ("Transaction failed", a write of 0xdeadba to address 0).
- Textures and models get 3311 and 1398 MiB on PCs with 12 GB of memory or more
  (`BB_TRAVEL_HEAPS=0` or `1` decides instead), with 6912 MiB of direct memory: a trip holds the
  area left and the area entered, and what does not fit is never loaded (missing buildings).

## Loading screens that never end

The game's file loader (thread `Core.Res.TaskManager`, 0x020C7080) finishes files strictly in order.
Before a file is read it needs one block for its whole unpacked size (0x020D8210, the task's state 15)
and asks again every millisecond, for good. The loading pool has 48 MiB in all; larger files go to the
main heap, whose free pieces get smaller while travelling. Rig, 2026-12-24, `o353006.objbnd` (The Old
Hunters, 51.4 MiB):

| Main heap | Largest free piece | The file |
|---|---|---|
| 524 MiB, a lap of the 45 lamps | 51.0 MiB | waits for good, 87 more files behind it |
| 414 MiB, on purpose | 41 and 28 MiB | the same |
| 414 MiB, first visit | 64 MiB | loads |
| 780 MiB, the same lap | 259 MiB at the lowest | loads |

`o222000.objbnd` (Hemwick) needs 70 MiB, and texture mods have files of 168. While a load hangs the
game saves nothing and refuses every trip, so it looks like "lamp travel is broken until a restart".

The co-op core watches for it (`LoadWatch`): the stage step waits in its steps 9, 11 and 12 for the
game's check 0x019E8190 (map parts, collision, objects, characters). After 60 s with the loader held
by one file, or 180 s in any other case (a slow disk is not called stuck), the log gets a line
`Co-op load:` with what is missing and that file, and a bug report saves itself. It changes nothing in
the game: a load let go on without what was missing left the queue blocked, and the next trip hung.

## Exploding models

The game places faces and other animated shapes with its own copy shader, which the port runs as
copies of its own (`vk_shader_hle.cpp`). Only the GPU has the result. When the game's CPU writes
beside such memory, the port brings what the GPU wrote there back first, once it is done: it keeps
the tick of the newest GPU write per 64 KiB. Up to 1.5.0 the copy shader's writes had no tick, so a
readback could come before the copy, bring the memory's old contents back and later upload them
over the shape. A glitch report of 2026-12-23 has a hunter's face made of an old texture's bytes, the
same in the game's memory and on the GPU (a healthy shape differs), drawn only with the hunter
near. It is likelier while the GPU is behind, as in a new build's first session (its shader cache
is empty).

The log's Perf lines have `Readbacks: N met a copy of the game's not done yet`. `BB_COPY_TICKS=0`
is the old rule; `BB_READBACK_CHECK=1` reads every readback again, in order, and counts the ones
that brought old bytes (slow, for tests).

## Bug reports (F9)

F9 saves what the game was doing to `user\log\glitch-<time>`, in every build: for any bug, also one
that takes hours to show, is over by the time the player reacts or is gone after a restart. So do
D-pad down with L3+R3 held, and "Report a bug" in the port's menu. The game asks for one itself,
once, when 500 draws a second have no tables for three seconds or the GPU-visible GX heap is full, and each time it
freezes: no tick of the game's thread and no frame for 15 seconds. Nothing is sent anywhere: the
launcher's Support bundle takes the newest three along. `BB_GLITCH_REPORT=0` turns it all off.

Two switches in the port's menu, both off until the player turns them on:

- "Report bugs with your team" (`report_with_team`): a teammate's F9 saves a report here too, on
  this PC, at the same moment (`moment` in both `state.txt`s; room peers, frame type 0x3D). Most
  co-op bugs are two games that disagree. A game without it leaves the frame out.
- "Add your saves to bug reports" (`report_save`): `save.zip`, the saves as they are on the disk,
  to start from the same place: unpack it and let the launcher's "Bring saves from another folder"
  take it into a test install.

- `small.zip`: what to send, a few MB. Its texts name no player, id, address, password or user
  folder (`<player 1a2b>` is the same player in every report of a session); its pictures show what
  was on screen. It holds:
  - `before\`: a picture every half second of the last 30 seconds; `after\`: the next 16 frames, for
    what flickers; named by the seconds from the press. The game without the port's overlay.
    `picture.jpg`: the screen, overlay and all;
  - `state.txt`: build, place, team, rules, altars, heaps; `flags.bin`: every event flag (doors,
    lamps, bosses, items); `team-flags.txt`: the ones the server's world has on;
  - `detail.txt`: the log up to the press, seconds first, with the info lines a release's file
    leaves out; `console.txt` and `shad_log.txt`. Its "enemies by this player" lines say twice a second
    where the living enemies within 45 m went: id, HP, place, which game runs it, and "passes" while
    it lets blows through;
  - `flight.csv` (a line a second for the last ten minutes: frame rate, worst frame, heaps, skipped
    draws, party); `moves.txt`: where everybody stood, ten times a second while anybody moves;
    `input.txt`: the pad's last two minutes, which `BB_PAD_REPLAY` plays back;
  - `sound.wav`: the game's own sound of the last 40 seconds (no microphone, no other program; the one in
    `small.zip` is packed to a quarter); `sounds.txt`: every sound the game started, with TWICE at one
    that started again within 60 ms, and when the sound output ran dry;
    `settings.ini`;
  - `freeze.txt`, when the game was stuck: where its thread was (`user\log\freeze-*.dmp` has them all);
  - `frame.txt` and `draws.txt`: every pass and draw of a frame; `frame-2.txt` and `frame-3.txt`;
    `shapes.txt`: the models of that frame with torn triangles, their far corners, and whether the
    game's own memory has those there too (no: the GPU's copy is wrong).
- A crash leaves the same memory of the last minutes beside its dump: `crash-<time>-before.txt`.
- `tools/re/glitch_state.py <report> [<a teammate's>]` reads all that from a folder, a small.zip or a
  support bundle: the state, the log's troubles, the longest frames, what the server's world has
  and this game has not, and the flags two players' games differ in. `--sheet out.jpg` puts the
  pictures on one sheet.
- `draws.bin`, `draws-2.bin`, `draws-3.bin`: the game's memory that three frames in a row read
  (vertices, indices, constants; the later ones only what changed), which `draws.txt` points into.
  `gpu.bin`, `gpu-2.bin`, `gpu-3.bin`: vertices, indices and bones as the GPU had them (animated ones
  never reach the game's memory). `tools/re/glitch_draws.py <folder> --than <a healthy report>` lists
  the draws with bad data, frame by frame. The newest three of this player's own reports keep these,
  and the newest one that a teammate or the game itself asked for.
- `memory.bin`: the game's memory without its texture and model heaps (its main heap is in there since
  1.6.10: the characters, the cutscenes, the files being loaded), for the newest six of the
  player's own reports and the newest other one. With 15 GB of free disk space or less only the newest two
  of their own keep it, with 8 GB or less none is written. The newest 20 reports are kept.

## Rig

- `py -3.12 tools\rig\run_scenario.py --engine port --setup` makes `C:\bb\rig\port`: the game
  with its 1.09 update as one folder (`port\game\CUSA03173`, links only), and `host`, `guest`,
  `guest2` with the emulator rig's baseline saves and party files, low-spec settings
  (`bbport.ini`: 720p, no upscaler, lowest model detail, effects off; 30 FPS) and the rig's
  backend as game server. Each role keeps its own baseline.
- `tools\smoke-boot.ps1 -Engine port` boots one game and checks that every co-op part went in.
- `py -3.12 tools\rig\run_scenario.py --engine port <scenario>...` runs the same scenarios as the
  emulator. The port's console output is kept beside the log (`user\log\console.txt`).
