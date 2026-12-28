# Chalice dungeons by glyph

A glyph is only a name. The dungeon behind it was kept on Sony's server, so our server can find a
glyph only when somebody has saved its data. It knows 2,362 (`backend/chalice_glyphs.txt`).

How the search works in co-op: [SERVER_COOP_PLAN.md](SERVER_COOP_PLAN.md), "Chalice dungeons".

## To do: more dungeons

**Goal:** the glyphs players look up most, from
[The Bloodborne Sheets](https://docs.google.com/spreadsheets/d/1syKnSKflHbFiGY4pXkfIeXoMa2Lp9X1aXyme2qaTen4/htmlview),
tab "Chalice Dungeon Goodies". 38 are in the list, 86 are missing (below).

**The plan: a PS4 that is not jailbroken.** Joining a dungeon by glyph puts its data in the save.

1. Search `by68zgaj` at an altar first. Not found there: Sony's server no longer has it, and the rest
   is not worth doing. The search needs PS Plus and a character who has already made that kind of
   chalice, with all three offerings.
2. Join up to six glyphs with one character, one for each altar. Start with the first group below.
3. Copy the save to a USB stick and
   [decrypt it](https://github.com/Noxde/Bloodborne-save-editor/wiki/How-to-decrypt-a-save): with Save
   Wizard (paid), or a Discord bot (free, but the save and the account id go to strangers).
4. Read the altars' records from `userdata0000`. **Not written yet:** a tool for it. An altar's record is
   750 bytes of event flags (`emulator/src/core/bloodborne_altar.h`);
   [BB.Chalices.Reborn](https://github.com/LL4nc33/BB.Chalices.Reborn) (MIT) finds them in a save.
5. Try them first as lines in `backend/chalice_glyphs_own.txt`, in the game. Then let
   `tools/chalice_glyphs.py` read them as a third source, without the creators' names.

Nothing goes back to the PS4. Never put a save in this repository.

**Another way:** ask the owners of [The Hunter's Dream](https://thehuntersdream.com/about) (about 16,900
dungeons) whether they have these and would share them. Not without their yes.

**Looked at, without the missing ones** (2026-12-27): the lists of BB.Chalices.Reborn and Noxde, the Tomb
Prospectors' glyph and hex research sheets, the Bloodborne Wiki's glyph pages, public code on GitHub.

**Does not work:** finding a dungeon by its loot. The sheets name too little (2 to 99 layouts fit), and
none has the code of the rotted offering, which decides some of the enemies. Do not put in a dungeon
that is only similar: a player would get another one than the glyph promises.

## Missing glyphs

**First, asked for by players:**
`by68zgaj` `swjteujh` `73gjetqt` `2pa7idw2` `rpkipbdn` `5wagd6c4` `yzb3qrhr` `w59u9ugr` `zgv6ezxi` `qjpktusu`

**The others:**
`28nt7p5z` `2ngjkg5g` `2ngzep3u` `2yrgyfp4` `34qut93f` `42t2cns6` `4a29jxce` `4jgecv28` `55t52tg5`
`5f7nv9uy` `68nqfbsq` `6rxwxu3e` `6ydwhcyd` `7fwgga2i` `7hqg2h9a` `86en47tc` `8bk4dtfk` `8dc7g5bt`
`8jvepg2q` `8y2wes5u` `9dsqke9r` `9fvuy2us` `9hdhpcqv` `9q9dz93u` `abbbxezk` `aecve32n` `as5k238p`
`axtnxr6v` `b93rm6yp` `ba362b97` `bigkr99w` `casu4dqm` `cdwkecyw` `cps9thzn` `cr7sp9kc` `d4x2d43d`
`df235ysm` `dkxnrfsf` `dry39ytc` `e2ts7vub` `e99tdh9f` `fmkivi7n` `fp23u5nc` `fyxw5jxq` `ghgvhb2d`
`gt4qx4dp` `hephqvpe` `jmph3q6e` `jqcqey6p` `jrwffkyp` `jtjuh8gc` `jvz8469j` `kjbcxzma` `nkuwf5gh`
`ns9pen64` `p5fcgnw5` `p6fndphh` `pd5scth3` `px9b3dcg` `q8t8943a` `r6t2n466` `rm9skkef` `u37b5h48`
`u42p96tx` `uttn6um5` `vbi6yvxf` `vxtm2uu4` `wbgypzky` `wc3x5v4n` `wq8kgsbp` `wtxu2x2p` `xtbdb2qg`
`xy8abwm9` `z6pcddik` `zaxss2vc` `zjk8q952`
