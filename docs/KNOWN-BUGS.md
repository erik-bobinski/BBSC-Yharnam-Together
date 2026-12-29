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
| 1 | [Green beams across the screen](#1-green-beams-across-the-screen) | not yet, seen once | a little, 7 seconds |
| 2 | [A guest who comes back quickly waits 31 seconds longer](#2-a-guest-who-comes-back-quickly-waits-31-seconds-longer) | yes, within 25 s | a little, a longer loading screen |
| 3 | [A shared flag is lost while a neighbouring map loads](#3-a-shared-flag-is-lost-while-a-neighbouring-map-loads) | the lost message yes, harm no | no harm seen |
| 4 | [Two hunters slide together](#4-two-hunters-slide-together) | sometimes | no |
| 5 | [Small difference in boss echoes](#5-small-difference-in-boss-echoes) | not tried, seen once | no |
| 6 | [Freeze right after loading in, tests only](#6-freeze-right-after-loading-in-tests-only) | 2 of 15 drawn test starts | not seen in real play |
| 7 | [A door throws a teammate up for a moment](#7-a-door-throws-a-teammate-up-for-a-moment) | not tried yet, seen once | no, it only looks odd |
| 8 | [Found by reading the code, not tested](#8-found-by-reading-the-code-not-tested) | - | - |
| 9 | [A character's clothes hang stiff](#9-a-characters-clothes-hang-stiff) | only by making it fail | no, it only looks odd |
| 10 | [Fire sounds odd](#10-fire-sounds-odd) | not tried yet | a little |

## 1. Green beams across the screen

**What the player sees:** bright green beams, for a moment the whole screen green. Goes away by itself.

**Seen:** once, 2026-12-26 18:28, 20 minutes before a freeze by scrambled drawing commands (fixed, at the end), in a chalice dungeon, about 4 seconds after both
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

## 2. A guest who comes back quickly waits 31 seconds longer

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

## 3. A shared flag is lost while a neighbouring map loads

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

## 4. Two hunters slide together

Two hunters who arrive on the same spot sometimes slide the same way (15 m seen) until one of them
moves. Each game pushes its own hunter away from where it sees the other, a moment late. Players find
it harmless. A fix must not move anybody who stands on an elevator.

## 5. Small difference in boss echoes

2026-12-26, Amygdala in Cursed Pthumerian Defilement: the host got 132,502 echoes, the guest 132,210.

The boss reward is the same sum for both (function at `0x1335400`), and our patch "boss reward echo
rate" (`bloodborne_patch_sites.h`) gives the guest all of it instead of the game's 50 %. Runes add 10 % or more and overkill 20 %, so neither
makes 292. *Guess:* a second small reward that only the host got.
**Next:** press F9 within about 20 minutes of a boss on both PCs and compare the
`Bloodborne echoes:` lines in `detail.txt`.

## 6. Freeze right after loading in, tests only

2 of 15 test games with a picture froze for good right after loading into the world. The main thread
was stuck in `NtDxgkSubmitPresentToHwQueue` inside the NVIDIA driver, with the window in the background
and four games running. None of the players' 12 freeze dumps look like this.
2026-12-27: two more, both at 30 FPS with the window hidden (`BB_WINDOW_HIDDEN=1`), out of 4 such starts; none in about 25
at 90 FPS that night. The driver never let go of one of the processes: it could not be ended and kept 5 GB until the PC
restarts. So test at 30 FPS without a picture where that is enough.
**Evidence:** `EVIDENCE/evidence/issues/world-freeze`.

## 7. A door throws a teammate up for a moment

2026-12-26, build `80cbfc5c` (1.6.0-test.8), Research Hall (m35_00, door o351002_0002 near -336 1557 -801). The host
opened a door that swings towards the one who opens it. The guest saw the host jump to the top of the door and drop back.

**Measured, both players' `moves.txt`:** in the guest's game the host's copy went up to 2.8 m too high and was back
after about 0.6 s. In the host's own game the host stood on the floor all the time. In the guest's pictures the copy is on top of
the opening door's edge.
**Likely:** the moving door's collision pushes the copy up. The player who opens it is not pushed in their own game. It is
not known whether the original game's co-op does this too.
**Reproduce:** the host opens that door while the guest watches; compare the two heights in `moves.txt`.
**Maybe gone:** the cause of a boss on its arena's ceiling is fixed in 1.6.9 (`bloodborne_step_up.h`: above 30 FPS a body
stuck in something was lifted 0.3 m every frame). A copy in a moving door is such a body. Not tested with this door.
**Fix idea, if not:** no collision between a teammate's copy and the door while the copy plays the door's animation.
**Evidence:** `EVIDENCE/evidence/issues/clocktower-jump` (`sheet.jpg`).

## 8. Found by reading the code, not tested

- **The check on joining misses most mods.** It compares the event files, the game program and the
  gameplay settings. Other changed files (maps, `gameparam`, scripts) go unnoticed.
- **`KeepLocalFlagsFromOthers` refuses every per-player flag an event script sets,** this game's own events too: the game
  carries them all out in one place. The ones the game's own scripts need are marked `FlagSetByOwnEvent`. Only matters
  with mods that change event scripts.

## 9. A character's clothes hang stiff

2026-12-27, on one of two PCs only, in Lady Maria's cutscene and in the fight after it: her clothes had no cloth physics. What
showed were two straight strips across the room, her hair ribbon: 513 of its 541 corners have no bone weight, because the physics
always place them, and without the physics they were drawn at the world's zero point. *Proven*: with the cutscene's two calls that
create the cloth answering "no" (`0x1CE23A2`, `0x1CE4CD5`), the same strips are in the same place. They cannot show any more
(`weightless_corners.h`); such a character now only looks stiff, and a piece without weights is missing.

Open is why the physics were missing. The game looks once, when it makes a character (`0x1C973F0`; for a cutscene `0x1CE0240`),
whether the cloth files are registered. If one is not, it goes on without cloth, says nothing and never tries again. *Guess*: a
quick reload, with the old copy of the files still being deleted. Ruled out: the number of characters with cloth (10) and the
distance (40 m), both hunters stood next to her; a full memory heap; the CPU's make.
Next: note in the log which of the three files was missing (`+0xE8`, `+0x108`, `+0x88` of the character's file entry).
Evidence: `EVIDENCE/friend-maria-1227`, pictures `EVIDENCE/glyph/ev/proof.png` and `ribbon.png`.

## 10. Fire sounds odd

2026-12-27, two bug reports: a teammate's burning weapon (Fire Paper) and hits with it (`s000000500` four times in the same
instant, `s000000800` up to 10 in a tenth of a second), and Laurence's fight (`z006000002` with `s921000000`, up to 7 at once).
**Known:** these are many single sparks and drops, each with its own sound as it lands. It is not one sound started twice by
mistake, as the menu sounds and the wind of chalice rooms were (both fixed in 1.6.7), and the recordings hold no clear copy.
Lighting one's own hand starts `s000000500` once, at 30 and at 90 FPS. The hits were not compared (the rig's hunter has no weapon).
**Not known:** whether the original game sounds the same.
**Evidence:** `EVIDENCE/laurence-sound-1227`, `EVIDENCE/firepaper-sound-1227`.

## Fixed, watch for them

The cause is found and fixed, but these came up too rarely to see them gone in play. If one comes back, move it up again.

| Bug | How it looked | How to tell | Evidence |
|---|---|---|---|
| Scrambled drawing commands (fixed in 1.6.7) | a loading screen that never ends, a crash as a map loads, or "Device lost" in the log | `Bad PM4 packet` in the console. The game's main thread cleared new textures into the list its render thread was writing (`bloodborne_render_wait`): 10 of 122 test starts before, 0 of 62 after; `BB_RENDER_WAIT=0` turns the wait off. That it was also behind the "Device lost" of 2026-12-26 is likely, not proven: that report has no console log | `EVIDENCE/evidence/scrambled-1228`, `EVIDENCE/evidence/freeze-1226`, `EVIDENCE/evidence/crash-guest-1226-2315` |
| Crash on a trip after hours of play | the game closed after about 4 hours, on arrival | the blocks in the console's `GX heaps` line grow all the time (11,000 at the start, 100,000 at the crash). In a test of the same places all 453 visibility queries were answered, 0 of 126 before | `EVIDENCE/evidence/crash-1226-2244` |
| Shapes torn into streaks, lines or flickering sheets (more of it fixed in 1.6.8) | small shapes stretched across the picture, strong flashing | `tools/re/glitch_draws.py REPORT` prints "indices past"; `shapes.txt` in a report names the model. The GPU kept an old model's bytes inside a new one: where a new word equalled the old one (`twin_runs.h`, marks in guest memory), and where the game wrote next to a copy in progress (`PrepareCopyTarget`). `BB_GPU_WRITE_TWINS=0` turns the comparison off | `EVIDENCE/evidence/issues/streaks`, `EVIDENCE/glyph/shape-check-dev.patch` (counters and a check of the GPU's bytes, for the next such bug) |
| Crash after a wipe in a chalice dungeon | the guest's game closed 13 s after both died | the log has the line about an oversized command: it came up and was survived | `EVIDENCE/friend-crash-1225` |
| Crash or freeze before the title screen | 8 of 366 test starts | the stack ends in `IrqController` | `EVIDENCE/evidence/issues/startup-crash` |

## By design

- **A lost connection.** The server keeps a guest's place for 60 seconds and a host's for 2; after that the player joins again from the
  co-op menu, without restarting the game. After a restart of the server the leader makes a new team there.
