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

Evidence is on the maintainer's test PC, not in the repository, under `C:/temp/bbsc-stability`
(called `EVIDENCE` below). F9 reports are explained in [BBPORT.md](BBPORT.md) under "Bug reports (F9)";
read one with `tools/re/glitch_state.py REPORT` and `tools/re/glitch_draws.py REPORT`.

| # | Bug | Can we make it happen? | Bad for players? |
|---|---|---|---|
| 1 | [Freeze on a loading screen, drawing commands scrambled](#1-freeze-on-a-loading-screen-drawing-commands-scrambled) | not yet, seen once | yes, restart needed |
| 2 | [Players stay apart after a connection drop of 20 s or more](#2-players-stay-apart-after-a-connection-drop-of-20-s-or-more) | yes, every time | yes |
| 3 | [Players stay apart after the server restarts](#3-players-stay-apart-after-the-server-restarts) | yes, every time | yes |
| 4 | [Crash or freeze before the title screen](#4-crash-or-freeze-before-the-title-screen) | yes, about 1 in 46 starts | a little, start again |
| 5 | [Green beams across the screen](#5-green-beams-across-the-screen) | not yet, seen once | a little, 7 seconds |
| 6 | [Crash after a wipe in a chalice dungeon](#6-crash-after-a-wipe-in-a-chalice-dungeon) | no, 12 tries | yes, fix is in #9 but not proven |
| 7 | [Restarted guest lands on another map (only with #12)](#7-restarted-guest-lands-on-another-map-only-with-12) | 1 in 7 | yes, check before merging #12 |
| 8 | [A shared flag is lost while a neighbouring map loads](#8-a-shared-flag-is-lost-while-a-neighbouring-map-loads) | the lost message yes, harm no | no harm seen |
| 9 | [Two hunters slide together](#9-two-hunters-slide-together) | sometimes | no |
| 10 | [Small difference in boss echoes](#10-small-difference-in-boss-echoes) | not tried, seen once | no |
| 11 | [Freeze right after loading in, tests only](#11-freeze-right-after-loading-in-tests-only) | 2 of 15 drawn test starts | not seen in real play |
| 12 | [Chalice shop messengers rise again and again](#12-chalice-shop-messengers-rise-again-and-again) | not tried, cause read from the event files | no, animation and sound only |
| 13 | [Some sounds play twice](#13-some-sounds-play-twice) | not tried yet | a little, a boss sounds wrong |
| 14 | [A teammate who joins stays invisible](#14-a-teammate-who-joins-stays-invisible) | not tried yet, seen a few times | yes, until a rejoin |
| 15 | [Brador attacks from one player's game only](#15-brador-attacks-from-one-players-game-only) | not tried yet, seen once | yes, he cannot be hit |
| 16 | [A door throws a teammate up for a moment](#16-a-door-throws-a-teammate-up-for-a-moment) | not tried yet, seen once | no, it only looks odd |
| 17 | [Crash on a trip after hours of play](#17-crash-on-a-trip-after-hours-of-play) | not tried yet, seen once | **yes, the game closes** |
| 18 | [A guest can talk to Brador only while the host stands there](#18-a-guest-can-talk-to-brador-only-while-the-host-stands-there) | not tried yet, cause read from the scripts | a little, no talk |
| 19 | [Sent back to the Dream on arrival](#19-sent-back-to-the-dream-on-arrival) | not tried yet, cause proven by the logs | a little, travel again |
| 20 | [Living Failures: a guest misses the revived ones and the purple sky](#20-living-failures-a-guest-misses-the-revived-ones-and-the-purple-sky) | not tried yet, cause read from the scripts | **yes, a guest can hardly help in the fight** |
| 21 | [Crash: the connection to the graphics card is lost](#21-crash-the-connection-to-the-graphics-card-is-lost) | not yet, seen once | yes, restart needed |
| 22 | [Shapes torn into streaks, lines and flickering sheets](#22-shapes-torn-into-streaks-lines-and-flickering-sheets) | not tried yet, cause read from three reports | **yes, strong flashing** |
| 23 | [Headstones do nothing after a guest takes over as host](#23-headstones-do-nothing-after-a-guest-takes-over-as-host) | not tried yet, cause read from the report | a little, travel by the map |
| 24 | [Found by reading the code, not tested](#24-found-by-reading-the-code-not-tested) | - | - |

## 1. Freeze on a loading screen, drawing commands scrambled

**What the player sees:** a loading screen that never ends. The sound goes on. Waiting does not help.

**Seen:** once, 2026-12-26 18:47, real session of two, 1.6.0-test.8 (80cbfc5c), the host loading into
layer three of an Ailing Loran chalice. In no older log of either player. Bug 5 happened 20 minutes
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

**Not known:** what damaged the list. *Guess:* a lost packet held the signal the game waits for.

**New in that session, none proven:** the third-party patch Better Menus 1.1 (adds code to the game),
test.8 itself (graphics changes since 59cad49b: only `vk_runtime` and `vk_scheduler`, #9), and a mod
that swaps the player's action script (the least likely).

**How to catch it:** one more report of the same kind shows the damage again, not who did it.

1. Two test games, no sound, travel between chalice layers again and again, half of the runs with
   Better Menus. Count loads, not hours.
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
**Evidence:** `EVIDENCE/evidence/freeze-1226` (two reports, two dumps, logs);
`EVIDENCE/issues/pm4scan.py` and `pm4where.py` find the lists in `memory.bin`.

## 2. Players stay apart after a connection drop of 20 s or more

**What the player sees:** after a longer drop the two never get back together by themselves.
**For now:** only the player who dropped restarts their game. Going to the title screen hangs.

**Tried in the real game** (two test players, a build with the code of test.8)

| Drop | Result |
|---|---|
| 15 s | back together (1 of 1) |
| 20 s, 30 s, 90 s, host or guest | never again (5 of 5, waited 2.5 to 4 minutes) |
| 30 s, then the dropped player restarts | works (1 of 1) |
| 30 s, then both restart | works (1 of 1) |
| 30 s, then title screen, or leave and join in the menu | fails (1 each) |

**Cause, likely:** the server signs a silent player out after about 12 seconds. A request the game had
sent is then never answered, so its matching waits for good, and after signing in again the game does
not send `ContextStart` a second time.

**Fix idea, one for bugs 2 and 3:** answer the requests still open when the link dies, and start the
matching context again after a new sign-in.

**Code:** `emulator/src/core/libraries/np/np_matching2/np_matching2_mm.cpp` (`MmContextStart`),
`emulator/src/core/libraries/np/np_handler.cpp` (`DisconnectUser`, `MarkForReconnect`, `TryReconnect`),
`server/src/server_link.cpp`, `server/src/cmd_matching.cpp` (`CmdContextStart`,
`CleanupMatchingOnDisconnect`).
**Tests:** `EVIDENCE/issues/go.py` with the `cut-*` and `drop*` cases of `cases.py`.

## 3. Players stay apart after the server restarts

**What the player sees:** the server restarts in the middle of play, and nobody can join again.
**For now:** both players restart their games (worked 2 of 2).

Waiting, inviting from the in-game menu, or only the guest restarting does not help (1 try each).
Going to the title screen hangs in both games (2 of 2, over 8 minutes); without a server restart the
same way back works.

Cause, fix idea and code: see bug 2. **Tests:** the `server-restart-*` cases.

## 4. Crash or freeze before the title screen

**What the player sees:** the game closes or hangs while starting. Nothing is lost.
**For now:** start it again.

**How often:** 8 of 366 test starts (4 crashes, 4 freezes), all in games without a picture that ran
beside others. None in 14 starts with a picture.

**Cause, crash proven by its stack, freeze likely the same:** `IrqController` in
`bbport/gpu/shadps4/core/platform.h` calls `irq_contexts.try_emplace(irq)` on an `unordered_map` from
several threads without a lock (`Register`, `RegisterOnce`, `Unregister`, `Signal`).

**Fix idea:** a lock around the map, or a fixed array, as the ids are known.
**Tests:** the `boot` case with `--times`; about 150 clean starts are needed to trust a fix.
A console line with `GpuCommandProcessor` alone is normal, not this bug.
**Evidence:** `EVIDENCE/evidence/issues/startup-crash`.

## 5. Green beams across the screen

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

## 6. Crash after a wipe in a chalice dungeon

**What the player sees:** the guest's game closed about 13 seconds after both died and respawned.

**Seen:** once, 2026-12-25 22:29, build 59cad49b, layer two of Cursed Pthumerian Defilement.
**Known:** the game stopped at the check in `Scheduler::ReserveRecordData`
(`bbport/gpu/shadps4/video_core/renderer_vulkan/vk_scheduler.h`): one command had more than 128 KiB of
data. *Guess:* very many image barriers at once.
**State:** #9 lets such a command through. 12 wipes in the same dungeon with the guest's settings did
not crash, but no oversized command came up either, so the fix is **not proven**.
**Not tested:** the guest's game had the mod Stake of Marika 2.1 (respawn points at bosses) installed,
the 12 wipes ran without it.
**Next:** if a log shows #9's line about an oversized command, the cause has come up and was survived.
**Evidence:** `EVIDENCE/friend-crash-1225`.

## 7. Restarted guest lands on another map (only with #12)

In the rig's `team-guest-restart` the restarted guest needed a second join and loaded another map than
the host: 1 of 7 runs with #12. Without #12 the same way back worked 19 of 19 times. Cause unknown.
**Next:** run it at least 20 times with #12 before merging that one.

## 8. A shared flag is lost while a neighbouring map loads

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

## 9. Two hunters slide together

Two hunters who arrive on the same spot sometimes slide the same way (15 m seen) until one of them
moves. Each game pushes its own hunter away from where it sees the other, a moment late. Players find
it harmless. A fix must not move anybody who stands on an elevator.

## 10. Small difference in boss echoes

2026-12-26, Amygdala in Cursed Pthumerian Defilement: the host got 132,502 echoes, the guest 132,210.

The boss reward is the same sum for both (function at `0x1335400`), and our patch "boss reward echo
rate" (`bloodborne_patch_sites.h`) gives the guest all of it instead of the game's 50 %. Runes add 10 % or more and overkill 20 %, so neither
makes 292. *Guess:* a second small reward that only the host got.
**Next:** press F9 within about 20 minutes of a boss on both PCs and compare the
`Bloodborne echoes:` lines in `detail.txt`.

## 11. Freeze right after loading in, tests only

2 of 15 test games with a picture froze for good right after loading into the world. The main thread
was stuck in `NtDxgkSubmitPresentToHwQueue` inside the NVIDIA driver, with the window in the background
and four games running. None of the players' 12 freeze dumps look like this.
**Evidence:** `EVIDENCE/evidence/issues/world-freeze`.

## 12. Chalice shop messengers rise again and again

2026-12-26, build `80cbfc5c` (1.6.0-test.8), two players in a chalice dungeon. After one player used the
Bath Messengers' shop, their animation and sound played a few times in a row. The shop itself worked.

*Likely:* the Hunter's Dream bug that is already fixed there, in its chalice copy. `m29.emevd` event
12905235 (slots 0-3, started by 1,881 chalice map files) raises the messengers while flag 12907224 (shop
menu open) is on, sinks them when it goes off, and restarts. It is the same script as the Dream's 12105040
with flag 12105041. In step, the other player's end of the event restarts it. The Dream's is made each
game's own by `LOCAL_EVENTS` in `tools/re/party_boss_events.py` and by a per-player row in
`bloodborne_flags.h`; the chalice event and flag have neither. The log shows 12907224 going to the server
as a shared map flag when the shop opens and closes. The repeat itself is not in the report: its pictures
are too far apart to show it.
**Reproduce:** copy the rig scenario `dream-shop-messengers` (`tools/rig/scenarios.py`) to a chalice layer
with a messenger bath: one player keeps the shop open while the other opens and closes it twice.
**Fix to try:** add 12905235 to `LOCAL_EVENTS['m29.emevd.dcx']`, and make 12905235-12905238 and 12907224
per player, also in the altars' copies (14k05235, 14k07224). It changes the event files, so all players need
the same build.
**Evidence:** `EVIDENCE/evidence/issues/bath`.

## 13. Some sounds play twice

2026-12-26, build `80cbfc5c` (1.6.0-test.8), Loran Darkbeast in a chalice dungeon, two players, 90 FPS.
**What the player hears:** some of the boss's roars and blasts sound wrong, as if played more than once.

**Measured in a recording of 120 s:** in 8 places, 1 to 3 s each, the game's sound holds a second copy of
itself, exactly 512 samples (10.7 ms) later and about as loud. Nothing of the kind in between.
**Ruled out:** the sound output playing old blocks again (see the top of `bbport/src/runtime_audio.c`). That
would give stretches that match the sound 512 samples earlier almost fully; the match is even and partial,
as with two copies mixed. *Likely:* the game starts the same sound twice, in two frames in a row (11.1 ms
at 90 FPS; its mixer works in blocks of 512).
**Not known:** what starts it twice. It could be the frame rate, co-op (both games play a forced animation,
as in the limb break events m29 12904723-12904727), or the game itself.
**Next:** the same boss with `BB_AUDIO=none BB_AUDIO_DUMP=path` (writes the sound without playing it): one
player against two, and 30 against 90 FPS. Look for the 512 sample copy with `echo.py`.
**Evidence:** `EVIDENCE/issues/darkbeast` (`echo.py`, `stale.py`), `EVIDENCE/evidence/issues/darkbeast`.

## 14. A teammate who joins stays invisible

2026-12-26, build `80cbfc5c` (1.6.0-test.8): the guest rejoined in the Nightmare from the Dream. The host saw
the guest's name and health bar but no hunter. The players met it a few times before, also with 1.5.0.
**For now:** restart (worked once); a guest who leaves the team and joins again may help too.

*Likely:* the game makes a joining member's character at the map's origin and moves it once the member's game
is in. `ReconcileMemberPresence` (`bloodborne_re.cpp`) hid a character by no member after 15 s
(`PresenceNewCharacterMs`), and this guest took about 20 s. Log: `no member on map 0x22000000 by player
0x10044001 at (0, 0, 0): hidden`, 7 s later `a member stands by player ... again: shown`, and still no body. The
other hidden characters of that evening were not at the origin.
**Fix to try:** do not hide a character that still waits at the origin (`WaitsAtOrigin`,
`PresenceArrivingMs`).
**Reproduce:** set `PresenceNewCharacterMs` to 1 s in a test build and let the guest join from another map, or
slow the guest's load to more than 15 s. Look at the host's screen: the logs say "shown" either way.
**Not in the report:** `memory.bin` leaves out the heap with the characters, so their state is not saved.
**Evidence:** `EVIDENCE/evidence/issues/invisible-1226`.

## 15. Brador attacks from one player's game only

2026-12-26, build `80cbfc5c` (1.6.0-test.8), the corridor below the Nightmare Grand Cathedral
(m35_00, about -375 1513 -790). **What the players see:** the guest sees Brador and is attacked, the host sees
only a wisp of smoke. Both are hit, neither can hit him. He stops while the host is near and attacks again once
the host walks away.

Seen again 25 minutes later after a trip to the Dream; Brador stands there, visible, from the first look.

**Cause, read in the game's code (proven there, not yet by a test)**
- He is entity 3500936 (character 0x1003c008). m35_00 event 13505902 keeps him waiting: AI order 30 (2004:17),
  invincible (2004:15), hits off (2004:39) and SpEffect 5560 (2004:8), which leaves only a wisp of smoke.
- A guest's game (state +0x124 == 6) refuses an effect a script puts on an enemy that another player's game runs:
  AddSpEffect `0x018C6DB0`, check at `0x018C6F52` and `0x018C6FE9` (the ownership word's top bit). The host's game
  applies it and sends it to the others once (`0x018C7080`), as the host loads the area.
- So a guest who loads the area after the host never gets it: loaded 3 min later the first time, 12 s later the second.
  The hits are off in both games (a plain switch, no such check), so nobody can hit him.
- He did not invade: neither player has goods 4015, and flags 13505910 and 13505911 never came on.

- The effect is also what holds him back: his AI (`006520_battle.lua`) only waits while he has 5560. Without it he
  attacks as soon as the guest's game runs him, which is when the host walks away.

**For now, not tested:** the guest takes the lamp first and the host follows once the guest is in.
**Reproduce:** two players without the key, the host loads the Nightmare Grand Cathedral lamp 15 s before the guest,
both walk down. Then the other way round.
**Fix written, not tested in game:** on a guest, a script's effect on an enemy that another game runs (2004:8, hook at
`0x017BCAC8`) is applied in this game only, as the function's fifth argument (r8b = 1) does: no check and nothing sent.
The same script runs in every game. Other enemies that wait with an effect profit too (`GiveScriptEffectHere`).
**Evidence:** `EVIDENCE/evidence/issues/ghost-enemy` (`guest-2122`, `guest-2140` are the guest's), `EVIDENCE/issues/ghost`
(`cases.py` disassembles a script command, `par.py` prints an event with its values).

## 16. A door throws a teammate up for a moment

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

## 17. Crash on a trip after hours of play

2026-12-26, build `80cbfc5c` (1.6.0-test.8), host, 90 FPS, 3 h 52 min after the start: the game closed about 4 s after
arriving from the Hunter's Dream at the Nightmare Grand Cathedral ("Transaction failed", thread `GXWorker:3`).
**For now:** restart the game every two to three hours, or once the console's `GX heaps` line shows 80,000 blocks.

**The crash, from the dump and the log**
- The GPU-visible GX heap gains small blocks that are not given back: 11,283 at the start, 100,437 at the end. The guest's
  game does the same (58,087 at 22:02, 95,644 at 23:09).
- Leaving an area works through one list of them (`0x00EC6970`). It had 92,170 entries and was full. The next step needs
  room for 138,255 (1.05 MiB); the allocation returned nothing (`0x02949460`) and the game panicked.
- The heap itself was not full: 120 of 280 MiB free, so its size does not help.

**What the blocks are, from two F9 reports 5 minutes apart** (23:26 and 23:31): 2,208 new blocks of 144 bytes, 7 a second,
none given back, all zeros. Each is the result memory (8 pairs of counters) of a visibility query. The game keeps a pool of
queries (`0x00EC68D0` takes one or makes one) and takes a query back once the valid bit of all 16 counters is on
(`0x0216A3CA`). These were asked and ended, and never became valid.
**Cause, read in the code:** the game clears a query's counters with a DMA_DATA fill, then begins and ends the query. We ran
the fill on the recording thread and wrote the made-up counts when decoded, so a fill that came late wiped them. The
game's own WAIT_REG_MEM after the fill asks for 0 or more and is always met.
**Fix written:** the counts are written in order with the fill (`RunCounterEvent`, `Rasterizer::WriteCounters`).
**Headless test games do not leak** (no recording thread): the blocks stayed at 13,470. A test needs a game that draws
(`BB_WINDOW_HIDDEN=1` keeps its window away).
**Evidence:** `EVIDENCE/evidence/crash-1226-2244` (dump, log, `lst.py` reads the list from the dump); `EVIDENCE/issues`
`gxnew.py`, `gxref.py`, `pk2.py` read the blocks, their owners and the commands from two reports' `memory.bin`.

## 18. A guest can talk to Brador only while the host stands there

2026-12-26, build `80cbfc5c` (1.6.0-test.8), Brador's cell (m35_00, near -330 1497 -790). The guest talked to him
through the door. Once the host had walked away, the talk prompt only flashed and pressing the button did nothing.
**For now:** the host comes to the door too.

**Cause, from the scripts and the guest's report**
- His talk (`t350505`, entity 3500901) works through the door while flag 73500410 is on: "the player is close". m35_00
  event 13500942 turns it on inside region 3502902 and off outside.
- That event ends at once for a player who is not of type 0 (4:3, then 1000:2), so it runs in the host's game only. The
  flag reaches the guest by the game's flag sync and says where the *host* stands.
- In the report the flag went off as the host left. From then on the guest's talk started over about 25 times a second
  (flag 73500414 in the log).

**Fix written, not tested in game:** as for the shop messengers: 13500942 runs for a guest, each game's own
(`OWN_PLACE_EVENTS`, `LOCAL_EVENTS`), and flag 73500410 is per player. Three more talks have the same event and get the
same fix: m24_01 12410748, m28_00 12800906, m35_00 13500998.
**Left alone:** m23_00 12300750 and m32_00 13200100 also follow the host's place, but set no talk's flag.
**Reproduce:** host and guest at the cell door, the host walks away, the guest talks.
**Evidence:** `EVIDENCE/evidence/issues/brador-talk`.

## 19. Sent back to the Dream on arrival

Seen many times, also with the original BBSC. 2026-12-26, build `80cbfc5c` (1.6.0-test.8): the host travelled to the
Research Hall lamp by the map, knelt down at once without a button pressed, and was in the Hunter's Dream.
**For now:** travel again. It happens once per lamp.

**Cause, proven by the host's log**
- A lamp's "travel to the Hunter's Dream" sets a flag (7MMM01LL, here 73500100). Common event 7200 turns it off and
  makes the trip, but ends for a client. A guest's trip is made by our code (`RestInsteadOfLampTravel`), so the
  flag stayed on, in the save too.
- That player had used this lamp as a guest 73 minutes earlier. Now a host, the event ran as the map loaded, found the
  flag on and made the trip.
- Both players' saves had three more of these on: 72500101, 73200103, 73400102 and 72600101, 72600102, 73300101.

**Fix, written, not tested in a game:** a guest's trip no longer sets the flag, and flags left on are cleared as any map
loads (`LampTripsLeftOn`).
**Reproduce:** a guest takes a lamp to the Dream, both leave the team, that player hosts and travels to the same lamp.
**Evidence:** `EVIDENCE/evidence/issues/lamp-bounce`.

## 20. Living Failures: a guest misses the revived ones and the purple sky

2026-12-26, build `80cbfc5c` (1.6.0-test.8), the Living Failures (m35_00), only in the guest's game:
- After a few kills the guest could not see or hit the failures any more. The host fought on.
- During the meteor attack the guest saw the meteors but not the purple sky.

**For now:** the player who wants the full fight hosts.

**Cause, from the scripts and the guest's two reports.** Two m35_00 events ask for a player of type 0 (4:3), which a
guest is not, so they do their work in the host's game only:
- 13505662 switches on the generators 3503814-3503817 (2003:3), which bring dead failures (3500851-3500854) back. In the
  guest's log each of the four died once and never came back. In the host's log of the same fight they came back nine
  times in a minute and a half.
  Bringing back on a guest what the host's generator brought back exists already (`BroughtBackByTheHost`), but it left out
  bosses, told by their HP (1500 or more). The failures are ordinary enemies (NpcParam npcType 0) that pass that with the
  co-op HP. **Fix written, not tested in game:** told by npcType, as elsewhere (`IsGameBoss`).
- 13504865 gives the local player SpEffect 8035 and switches on the map effect 3503854 (2006:2) while a failure casts.

**The sky, still open:** letting 13504865 run for a guest is not enough. It ends when flag 13504866 goes off, which only
13505680 does, a host-only event that also gives the meteor caster its orders; 13505670 starts on the same flag. A guest
needs an end of its own.
**More of this kind:** 113 events draw, spawn or play something behind a 4:3 type 0 check (`EVIDENCE/issues/hostonly.py`).
Most are story steps the game keeps in step; the ones that give the local player an effect or play a sound are worth a look.
**Reproduce:** two players, the guest watches the failures rise and the sky during the meteors.
**Evidence:** the guest's F9 reports of 23:07:59 and 23:09:14, `EVIDENCE/evidence/issues/living-failures`.

## 21. Crash: the connection to the graphics card is lost

2026-12-26 23:15:02, build `80cbfc5c` (1.6.0-test.8), guest, in the Hunter's Dream: the game closed.
**Known:** the log ends with "Device lost during submit" (`vk_scheduler.cpp:1102`, thread `bb:VkRecorder1`). The graphics
driver gave up on our device, and the port stops then. RTX 5070, driver 621.14, about 46 frames/s before it, no graphics
error in the 10 minutes before. Seen once. This is not bug 17, although that game also had many leaked blocks
(95,644 at 23:09).
**Not known:** why. A command of ours the card could not finish, a driver reset, an unstable card or another program can all
do this. The overlay of Overwolf was loaded into that game (`ow-graphics-vulkan.dll`); nothing shows it is the cause.
**Next:** read the lines after `GPU: device lost` in that run's console log (`user/log/older`): `ReportDeviceLost` prints
what the driver says about the fault there. Windows' event log shows whether the driver was reset at that time.
**Evidence:** `EVIDENCE/evidence/crash-guest-1226-2315` (dump and log, without the console).

## 22. Shapes torn into streaks, lines and flickering sheets

2026-12-26, build `80cbfc5c` (1.6.0-test.8), one session of one player, 90 FPS:
- 23:14, Hunter's Dream: a thin bluish line diagonally across the picture, in one place in the world.
- 23:26, garden after the Living Failures (m35_00): about 75 small debris shapes drawn as long parallel streaks.
- 23:31, same place: the same shapes flash across the whole screen, many times a second.
**For now:** leave the area and load it again, so the shape loads anew (likely, not tested). `BB_GPU_WRITE_TWINS=0` turns
the cause off, for a test.

**Cause, from the reports:** `BB_GPU_WRITE_TWINS` (`buffer_cache.cpp`, on by default in `run.py`). The game writes into memory
the GPU wrote before; the port keeps the older bytes (the "twin") and uploads only what differs from them. It compared
byte by byte, so a new byte equal to the old one counted as not written, and the GPU's leftover byte stayed.
- 23:26: the index list `0x1143947b00` (36 indices, 14 corners) is right in the game's memory. The GPU's copy has 5 wrong
  bytes, each a 0 high byte: 0 became 23808. Its vertices have 7 more. All 12 are in words whose other bytes did arrive.
- 23:31: the same 5 wrong bytes are now in the game's memory too. Reading back from the GPU (`DownloadMemory`) uses the
  same comparison and wrote them there. The wrong corners lie in memory that changes all the time: the flashing.
- 23:14: two wrong bytes in the index list of `m21_00_00_00_000010.flver.dcx`, in the game's memory, the file is right.
  That is the state after the read-back; *likely* the same cause.
**Fix written, not tested in game:** a word (4 bytes, the least a shader writes) with one changed byte counts as written
(`twin_runs.h`, `twin-runs-test`; the test fails with the old rule).
**Left open:** a whole word that happens to equal the old one is still kept. Forgetting what the GPU wrote once the game
frees the memory would cover that too (`NoteFreshRange` does so, but only with `BB_GUEST_IN_PLACE`).
**Reproduce:** not tried yet. Load areas over each other for long at 90 FPS, and count index lists that reach past their
corners on the GPU (`tools/re/glitch_draws.py`: "indices past"), with the old and the new rule.
*Guess:* bug 1 (commands broken in the game's memory) could come from the same read-back. Its list lacks whole pieces, which
this does not explain.
**Evidence:** `EVIDENCE/evidence/issues/dream-line`, `EVIDENCE/evidence/issues/streaks`.

## 23. Headstones do nothing after a guest takes over as host

2026-12-26 23:21, build `80cbfc5c` (1.6.0-test.8): a guest stood in the Hunter's Dream when the host's game crashed (bug 21).
The guest's game hosted from there on. Its Hunter's Nightmare headstone then showed the list, took the pick, and nothing
happened, three times in a row.
**For now:** travel once with the map, or load the Dream again. After that the headstone worked (1 of 1).

**Cause, from the report:** the headstone's trip is the Dream's event 12107000. It ends for a client (1003:6), and it asks
only as the map loads. The Dream had loaded with this player a guest, so nothing waited for the pick (72103500 stayed on,
the player never knelt). Our own trip, which stands in for the event, was for guests only.
A lamp's trip to the Dream (common event 7200) ends the same way; not seen, read from the event file.
**Fix written, not tested in game:** a player whose map loaded as a guest makes its own trips until the next load
(`map_loaded_as_guest`).
**Open:** the other events that end for a client stay ended too: m21_00 12100451, 12100452, 12100990, 12105064, 12105300 and
common 7300, 9110, 9191-9193, 9440. The other maps' files are not looked at yet. Loading the map again on taking over would
cover all of them.
**Reproduce:** two players in the Dream, close the host's game, wait until the guest hosts, use a headstone.
**Evidence:** `EVIDENCE/evidence/issues/headstone`.

## 24. Found by reading the code, not tested

- **Replaced game files are not noticed.** The launcher makes the co-op event files again only when the
  game's path or the patcher changes (`needs_prepare` in `bbport/launcher/bbport_coop.py`), not when
  the player removes a mod from the game folder. For now: delete `event-patch` in the co-op folder.
- **The check on joining misses most mods.** It compares the event files, the game program and the
  gameplay settings. Other changed files (maps, `gameparam`, scripts) go unnoticed.
- **An update replaces `server/shadnet.cfg`** with the release's, so a host's own server settings are lost.
- **`KeepLocalFlagsFromOthers` also refuses per-player flags that the player's own event script sets.**
  Only matters with mods that change event scripts.
