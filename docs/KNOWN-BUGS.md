# Known bugs

Every open bug we have met, with what is known, how to make it happen and where to look. Read the
entry before you work on one, so nobody repeats a test or a wrong theory.

**Keep it up to date**

- New bug: add an entry, even when it was seen once. Write down the build, the mods and the time.
- Say how sure you are: *proven* (changing the cause makes the bug come and go), *likely*, *guess*.
- Write down what you ruled out, and how many tries that is based on.
- Reproduce a bug in the real game before you fix it. Rare bug: say how long you tried.
- Fixed: remove the entry in the pull request that fixes it.
- This repository is public: no names, addresses, account ids or personal folders.
- Not a bug, but work to do: more chalice dungeons by glyph, [CHALICE_GLYPHS.md](CHALICE_GLYPHS.md).

Evidence is on the maintainer's test PC, not in the repository, under `C:/temp/bbsc-stability`
(called `EVIDENCE` below). F9 reports are explained in [BBPORT.md](BBPORT.md) under "Bug reports (F9)";
read one with `tools/re/glitch_state.py REPORT` and `tools/re/glitch_draws.py REPORT`.

| # | Bug | Can we make it happen? | Bad for players? |
|---|---|---|---|
| 1 | [Freeze on a loading screen, drawing commands scrambled](#1-freeze-on-a-loading-screen-drawing-commands-scrambled) | the damage in 3 of 28 starts, the freeze not | yes, restart needed |
| 2 | [Green beams across the screen](#2-green-beams-across-the-screen) | not yet, seen once | a little, 7 seconds |
| 3 | [A guest who comes back quickly waits 31 seconds longer](#3-a-guest-who-comes-back-quickly-waits-31-seconds-longer) | yes, within 25 s | a little, a longer loading screen |
| 4 | [A shared flag is lost while a neighbouring map loads](#4-a-shared-flag-is-lost-while-a-neighbouring-map-loads) | the lost message yes, harm no | no harm seen |
| 5 | [Two hunters slide together](#5-two-hunters-slide-together) | sometimes | no |
| 6 | [Small difference in boss echoes](#6-small-difference-in-boss-echoes) | not tried, seen once | no |
| 7 | [Freeze right after loading in, tests only](#7-freeze-right-after-loading-in-tests-only) | 2 of 15 drawn test starts | not seen in real play |
| 8 | [A door throws a teammate up for a moment](#8-a-door-throws-a-teammate-up-for-a-moment) | not tried yet, seen once | no, it only looks odd |
| 9 | [Crash: the connection to the graphics card is lost](#9-crash-the-connection-to-the-graphics-card-is-lost) | not yet, seen once | yes, restart needed |
| 10 | [Found by reading the code, not tested](#10-found-by-reading-the-code-not-tested) | - | - |
| 11 | [Flickering bricks round a chalice door](#11-flickering-bricks-round-a-chalice-door) | not tried yet, both players see it | no, it only looks odd |
| 12 | [Two straight strips hang from Lady Maria's scarf](#12-two-straight-strips-hang-from-lady-marias-scarf) | not tried yet, one PC | no, it only looks odd |
| 13 | [Hollow sounds in the world](#13-hollow-sounds-in-the-world) | in two chalice rooms | a little |
| 14 | [A button prompt on an open gate](#14-a-button-prompt-on-an-open-gate) | not tried yet, seen once | no, one press and it is gone |

## 1. Freeze on a loading screen, drawing commands scrambled

**What the player sees:** a loading screen that never ends. The sound goes on. Waiting does not help.

**Seen:** once, 2026-12-26 18:47, real session of two, 1.6.0-test.8 (80cbfc5c), the host loading into
layer three of an Ailing Loran chalice. In no older log of either player. Bug 2 happened 20 minutes
earlier in the same run.

**Known**

- The console prints `Bad PM4 packet` three times (submission 12034065, a command list of 0x75c
  bytes), then no frame is shown again and the game's main thread never ticks again.
- The list lacks pieces: a register packet `c0016900` without its two values, a DMA packet
  `c0055000 60000000 29e3c200` cut off after 3 of its 7 dwords.
- The same broken list is in the game's own memory (guest `0x104ac21d34`), and a second one at
  `0x104b451208`. The list we decode is a copy made when the game submits it (`BB_COPY_GPU_BUFFERS`,
  on by default), so the damage was there **before** the submit.
  The check for lists changed after the submit found none.
- All heaps had plenty of room. This is not the endless loading screen fixed in #8.
- The same trip, after a restart with the same mods, loaded fine (1 of 1). So it does not happen every
  time; it rules nothing out.

**Not known:** what damaged the list. *Guess:* a lost packet held the signal the game waits for. The read-back from the GPU
put old bytes into the game's memory until 1.6.0 (torn shapes, at the end of this page); that could be it, but this list lacks
whole pieces.

**Not a mod (2026-12-27):** the same damage came in 2 of 14 test starts without any menu patch and in 1 of 14 with one. None of the
three froze. All three were at submission 2214 to 2249, on the first load, so that is the place to catch it. The starts used a
copy of a long-played save; 734 older logs of starts with new test characters never show it.

**The damage, read from the bytes:** nothing random. Every wrong stretch is a piece of another valid list, and its edges are packet
edges of one of the two. *Likely:* two threads write into the same block of memory, one command buffer used by both or
the same block of the per-frame command heap handed out twice. Not known: which two.

**How to catch it:** one more report of the same kind shows the damage again, not who did it.

1. Test starts with a copy of a long-played save, the first load only. Count starts, not hours.
2. Run with `BB_WRITE_LOG=1`: at a bad packet the console then lists which of *our* writes landed in
   that list. None listed means the game's own threads or a patch wrote it. It slows the game a
   little and can hide a race; `BB_WRITE_LOG=2` logs the targets earlier.
3. Worth adding: check each list when it is submitted and, at the first bad one, save the lists
   around it and what every thread is doing. The automatic report comes 15 seconds too late for that.

**Read first:** "Fixed: guest heap corruption with the draw pipeline" in `bbport/docs/parallel_gpu.md`.
There the game was told too early that the GPU was done, and reused memory still in use. Same kind of
damage, so an early signal is a good first suspect.

**Code:** `bbport/gpu/shadps4/video_core/amdgpu/liverpool.cpp` (`ReportBadPacket`, `SubmitGfx`),
`bbport/gpu/shim` (`bbport_write_log`, `bbport_free_check`).
The writers in the 1.09 eboot are at image offsets `0x108a8d0`, `0x1075840` and `0x108a870` (`sceGnmSetCsShader`).
Untested suspects of our own: the larger per-frame command heap (`BB_GX_COMMAND_HEAP=0`) and "More Render Commands"
(`BB_GAME_CRASH_FIXES=0`).
**Evidence:** `EVIDENCE/evidence/freeze-1226` (two reports, two dumps, logs);
`EVIDENCE/issues/pm4scan.py` and `pm4where.py` find the lists in `memory.bin`.

## 2. Green beams across the screen

**What the player sees:** bright green beams, for a moment the whole screen green. Goes away by itself.

**Seen:** once, 2026-12-26 18:28, same run as bug 1, in a chalice dungeon, about 4 seconds after both
bosses died and 2 seconds after the player was picked up. It lasted about 7 seconds.

**Known:** it looks like one effect's particles stretched across the view. 90 FPS throughout, all heaps
had room, no draw was skipped, and the log says nothing at that moment.
**Ruled out:** the old flashes from full heaps (#2).
**Not known:** which effect, and why. F9 was pressed 3 seconds after it ended, and the graphics data is
only saved at the press, so those three frames are healthy. They are good to compare with
(`glitch_draws.py NEW --than THIS`).

**How to catch it:** players cannot press F9 fast enough. The game already takes a small picture every
half second; if it compared them, it could save the graphics data itself when the colours jump, and
put it into the report if F9 follows within a minute. In this report the green part of the picture
went from 0.1 % to 54 % between two of those pictures.

**Evidence:** `EVIDENCE/evidence/green-1226`.

## 3. A guest who comes back quickly waits 31 seconds longer

**What the player sees:** the guest's game crashed or was closed and started again at once. The team's loading
screen stays up half a minute longer than usual, then all is well.

**Known** (7 of 36 rig runs, with and without #12): when the guest joins again within about 25 seconds of its game going, the
host's game still has the old connection from the same address. It answers the new connection's first packet with a bare
acknowledgement and nothing more. The game gives up, and the second try 31 seconds later goes through. Later than 25
seconds the first try always worked. In the guest's log: "joining with player slot" twice.

**Make it happen:** rig scenario `team-guest-restart`; it depends on how fast the guest's game starts.
**Fix idea:** drop the member's old connection when the server says it left (after 9 to 16 seconds), or when a new first
packet comes from its address (`p2p_sockets.cpp`).
**Fixed, was part of this:** a guest whose save stood on another map than the host stayed there after the second try,
because a join into a world that already runs undoes the next trip. The trip starts again now.

## 4. A shared flag is lost while a neighbouring map loads

Each game compares its flags every 3 seconds and sends the changes. More than 64 changes at once are
taken for a map load and dropped (`ActOnFlagChanges` in `bloodborne_flags_store.cpp`,
`IsBulkFlagChange` in `bloodborne_party.cpp`). A neighbouring map sets 60 to 90 flags, so a flag set
in the same 3 seconds, such as entering a boss fog, is dropped too and never sent again.

**In the real game no harm was seen:** the guest entered Gascoigne's fog first 59 times, the host knew
every time. In about 17 of them our message was dropped and the game's own sync did the job. Another
rig run did miss the flag 12414800 in 2 of 4 tries; that could not be repeated.
**Not tested:** doors and lamps, and the fogs of Ludwig and Hemwick, where a map also loads close by.
**Fix idea:** count the changes per map instead of all together.
**Test trap:** only the first visit after a game start brings the big batch, and story flags must be
set before the guest joins.

## 5. Two hunters slide together

Two hunters who arrive on the same spot sometimes slide the same way (15 m seen) until one of them
moves. Each game pushes its own hunter away from where it sees the other, a moment late. Players find
it harmless. A fix must not move anybody who stands on an elevator.

## 6. Small difference in boss echoes

2026-12-26, Amygdala in Cursed Pthumerian Defilement: the host got 132,502 echoes, the guest 132,210.

The boss reward is the same sum for both (function at `0x1335400`), and our patch "boss reward echo
rate" (`bloodborne_patch_sites.h`) gives the guest all of it instead of the game's 50 %. Runes add 10 % or more and overkill 20 %, so neither
makes 292. *Guess:* a second small reward that only the host got.
**Next:** press F9 within about 20 minutes of a boss on both PCs and compare the
`Bloodborne echoes:` lines in `detail.txt`.

## 7. Freeze right after loading in, tests only

2 of 15 test games with a picture froze for good right after loading into the world. The main thread
was stuck in `NtDxgkSubmitPresentToHwQueue` inside the NVIDIA driver, with the window in the background
and four games running. None of the players' 12 freeze dumps look like this.
2026-12-27: two more, both at 30 FPS with the window hidden (`BB_WINDOW_HIDDEN=1`), out of 4 such starts; none in about 25
at 90 FPS that night. The driver never let go of one of the processes: it could not be ended and kept 5 GB until the PC
restarts. So test at 30 FPS without a picture where that is enough.
**Evidence:** `EVIDENCE/evidence/issues/world-freeze`.

## 8. A door throws a teammate up for a moment

2026-12-26, build `80cbfc5c` (1.6.0-test.8), Research Hall (m35_00, door o351002_0002 near -336 1557 -801). The host
opened a door that swings towards the one who opens it. The guest saw the host jump to the top of the door and drop back.

**Measured, both players' `moves.txt`:** in the guest's game the host's copy went up to 2.8 m too high and was back
after about 0.6 s. In the host's own game the host stood on the floor all the time. In the guest's pictures the copy is on top of
the opening door's edge.
**Likely:** the moving door's collision pushes the copy up. The player who opens it is not pushed in their own game. It is
not known whether the original game's co-op does this too.
**Reproduce:** the host opens that door while the guest watches; compare the two heights in `moves.txt`.
**Fix idea:** no collision between a teammate's copy and the door while the copy plays the door's animation.
**Evidence:** `EVIDENCE/evidence/issues/clocktower-jump` (`sheet.jpg`).

## 9. Crash: the connection to the graphics card is lost

2026-12-26 23:15:02, build `80cbfc5c` (1.6.0-test.8), guest, in the Hunter's Dream: the game closed.
**Known:** the log ends with "Device lost during submit" (`vk_scheduler.cpp:1102`, thread `bb:VkRecorder1`). The graphics
driver gave up on our device, and the port stops then. RTX 5070, driver 621.14, about 46 frames/s before it, no graphics
error in the 10 minutes before. Seen once. This is not the crash after hours of play (at the end of this page), although that game also had many leaked blocks
(95,644 at 23:09).
**Not known:** why. A command of ours the card could not finish, a driver reset, an unstable card or another program can all
do this. The overlay of Overwolf was loaded into that game (`ow-graphics-vulkan.dll`); nothing shows it is the cause.
**Next:** read the lines after `GPU: device lost` in that run's console log (`user/log/older`): `ReportDeviceLost` prints
what the driver says about the fault there. Windows' event log shows whether the driver was reset at that time.
**Evidence:** `EVIDENCE/evidence/crash-guest-1226-2315` (dump and log, without the console).

## 10. Found by reading the code, not tested

- **The check on joining misses most mods.** It compares the event files, the game program and the
  gameplay settings. Other changed files (maps, `gameparam`, scripts) go unnoticed.
- **`KeepLocalFlagsFromOthers` refuses every per-player flag an event script sets,** this game's own events too: the game
  carries them all out in one place. The ones the game's own scripts need are marked `FlagSetByOwnEvent`. Only matters
  with mods that change event scripts.

## 11. Flickering bricks round a chalice door

2026-12-27, chalice dungeon, a stone arch with a raised gate; both players see it. The bricks left and right of the door change
between a mossy green and a darker blue-grey look for single frames (46 of 168 in a recording); nothing else in the room does.
*Guess:* two wall surfaces in the same place, and the upscaler's sub-pixel shift decides which one wins.
**Next:** `tools/re/glitch_draws.py` on the reports: which draws cover those bricks, at the same depth? Then the same place with
the upscaler off, FSR and DLSS.
**Evidence:** `EVIDENCE/explosion-1730` and `EVIDENCE/friend-door-1227`, both with all files.

## 12. Two straight strips hang from Lady Maria's scarf

2026-12-27, on one of two PCs only, in her cutscene and in the fight: two parallel straight strips from the scarf down to the
floor. The other PC shows the scarf normally at the same moments. It lasts, so it is not the old torn shapes.
*Guess:* the scarf is cloth, so first the cloth patches and frame rates above 60.
**Evidence:** `EVIDENCE/friend-maria-1227`.

## 13. Hollow sounds in the world

The same sound started twice almost at once sounds hollow. Fixed for the layers of one sound (1.6.1) and for menu sounds (1.6.7).
Open, each measured in a bug report:

- Wind in two chalice rooms: `s929236000` with `s929236001`, and `s929238000` with `s929238001`, start 12 to 22 times a second.
- A burning weapon (Fire Paper) and hits with it: `s000000500` four times in the same instant, `s000000800` up to 6 a second.
  Also in Laurence's fight, together with `z006000002` and `s921000000`.

**Not known:** whether the original game does the same. **Next:** the same places at 30 and 90 FPS; compare how many start a second.
Two of the same may come from two places, so do not just drop the second.
**Evidence:** `EVIDENCE/chalice-wind-1227`, `EVIDENCE/laurence-sound-1227`, `EVIDENCE/firepaper-sound-1227`.

## 14. A button prompt on an open gate

2026-12-27, 1.6.5, chalice dungeon, a guest: a gate that was already open still showed its button prompt. One press and it was gone.
*Guess:* the gate's "opened" flag is shared, the prompt's own state is not.
**Next:** the host opens the gate while the guest is near, far, or loads in later.
**Evidence:** `EVIDENCE/gate-1227`.

## Fixed in 1.6.0, watch for them

The cause is found and fixed, but these came up too rarely to see them gone in play. If one comes back, move it up again.

| Bug | How it looked | How to tell | Evidence |
|---|---|---|---|
| Crash on a trip after hours of play | the game closed after about 4 hours, on arrival | the blocks in the console's `GX heaps` line grow all the time (11,000 at the start, 100,000 at the crash). In a test of the same places all 453 visibility queries were answered, 0 of 126 before | `EVIDENCE/evidence/crash-1226-2244` |
| Shapes torn into streaks, lines or flickering sheets | small shapes stretched across the picture, strong flashing | `tools/re/glitch_draws.py REPORT` prints "indices past". A whole 4-byte word that equals the old one is still kept (`twin_runs.h`); `BB_GPU_WRITE_TWINS=0` turns the comparison off | `EVIDENCE/evidence/issues/streaks` |
| Crash after a wipe in a chalice dungeon | the guest's game closed 13 s after both died | the log has the line about an oversized command: it came up and was survived | `EVIDENCE/friend-crash-1225` |
| Crash or freeze before the title screen | 8 of 366 test starts | the stack ends in `IrqController` | `EVIDENCE/evidence/issues/startup-crash` |

## By design

- **A lost connection.** The server keeps a guest's place for 60 seconds and a host's for 2; after that the player joins again from the
  co-op menu, without restarting the game. After a restart of the server the leader makes a new team there.
