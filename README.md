# syan's Better Co-op

Seamless co-op for **Bloodborne** on PC: up to five hunters make a team, share one world, join each
other without bells, signs or Insight, and keep playing together through lamp trips, deaths, boss
fights and chalice dungeons.

**This is a fork of [Yharnam Together: Bloodborne Seamless Co-op](https://github.com/Amanises-Yharnam-Together/BBSC-Yharnam-Together) 1.5.0** by Yharnam Together,
AMANISES and Supermedo. It is made on its own, with a focus on long sessions: fixing crashes, broken
graphics and things only one of two players sees. The two do not play together, so everyone in a
team needs this one. Please report its bugs here, not to them.

It runs on **Bloodborne PC**, the native Windows port of the PS4 game (the game's own code runs on
your CPU, its graphics go through Vulkan; there is no emulator in between). The co-op server and
everything else it needs run on the players' own PCs.

> [!IMPORTANT]
> **No game files are included.** You need your own copy of Bloodborne for PS4, version **1.09**:
> a decrypted dump of the game folder with the 1.09 update, or the PS4 `.pkg` files (the launcher
> installs them). This project is not affiliated with Sony Interactive Entertainment or
> FromSoftware.

**Status: experimental, playable.** It is played regularly by two and checked with an automated
multi-game test rig, but it is a fan project: expect rough edges and keep backups of your saves. The
launcher updates itself from this repository's releases.

## Contents

1. [What it does](#what-it-does)
2. [Getting started](#getting-started)
3. [How it works](#how-it-works)
4. [Repository layout](#repository-layout)
5. [Build from source](#build-from-source)
6. [Make a release](#make-a-release)
7. [Credits and forks](#credits-and-forks)
8. [License](#license)

## What it does

- **One shared world, no summoning.** Enemies, bosses, lamps and progress count for the whole team.
- **Go where you like.** Fight side by side or explore different areas at the same time. Lamps,
  deaths and boss kills never split the team up.
- **A co-op menu.** Add friends, invite them, make a team or join one, before you load your save or
  in the middle of the game.
- **Your own rules.** The team's leader sets them in the co-op menu's team settings: how much
  stronger enemies get with more hunters, how aggressive bosses are, friendly fire and more.
- **Going down instead of dying**, as in Elden Ring Nightreign: while a teammate is near, a killing
  blow only knocks you down, and they revive you by hitting you. If you prefer, the team can
  spectate until the next lamp or the boss's death instead.

## Getting started

For now, co-op is **self-hosted**: one of you runs the server on their own PC while you play. The
launcher does that with one button. There is no public server yet.

You need Windows 10 (1903 or later) or 11, a graphics card with Vulkan 1.3 and a current driver, and
your own copy of Bloodborne 1.09. It is tested with CUSA03173, the European Game of the Year
edition; everyone in a team should use the same edition.

### 1. Install (everyone)

1. Download the setup `.exe` from the
   [newest release](https://github.com/erik-bobinski/syans-Better-Co-op/releases/latest) and run it.
   Everyone needs the same version.
2. Open the launcher and go to **Co-op**, then **Game and host**. Choose your Bloodborne folder:
   **Find it for me**, **Browse…**, or **Install from PKG…**.

### 2. Connect to each other (everyone)

One of you is the **host**: the server runs on their PC, and everyone else has to reach that PC. A free
VPN does this without touching anyone's router. Pick **one** of these two, the same for everyone, and
click it to see the steps. You only do this once.

<details>
<summary><b>Radmin VPN</b> (quickest, no account needed)</summary>

**Everyone**

1. Go to [radmin-vpn.com](https://www.radmin-vpn.com), press **Free Download** and install it.
2. Open Radmin VPN and turn it on with the power button at the top.

**The host**

1. In Radmin VPN, choose **Create network**. Think of a network name and a password, and send both to
   your friends.
2. In the launcher, open **Co-op**, then **Game and host**, then **How to connect**. It shows your
   Radmin VPN address, which starts with `26.`
3. Press **I'm the host: use it**, and send that address to your friends.

**Everyone else**

1. In Radmin VPN, choose **Join network** and type the name and password the host sent you. The host
   shows up in the list.
2. In the launcher, open **Co-op**, then **Game and host**, and type the host's address (`26.…`) into
   **Host's IP address**. Press **Done**.

</details>

<details>
<summary><b>Tailscale</b> (everyone makes a free account)</summary>

**Everyone**

1. Go to [tailscale.com/download](https://tailscale.com/download), download it for Windows and install
   it.
2. A Tailscale icon appears at the bottom right of your screen, next to the clock. If you don't see it,
   click the small arrow there. Right-click the icon and choose **Log in**.
3. Your browser opens. Sign in with a Google, Microsoft, GitHub or Apple account: that makes your free
   Tailscale account. Everyone uses their own, don't share one.

**The host**

1. Open your [list of machines](https://login.tailscale.com/admin/machines) and find the PC you play
   on. Open its **⋯** menu and choose **Share**.
2. Under **Copy invite link**, turn on **Reusable link** if you invite more than one friend. Press
   **Copy share link** and send it to your friends, and to nobody else. They can only reach this one
   PC with it, not your other devices.
3. In the launcher, open **Co-op**, then **Game and host**, then **How to connect**. It shows your
   Tailscale address, which starts with `100.`
4. Press **I'm the host: use it**, and send that address to your friends.

**Everyone else**

1. Open the link the host sent you and accept it.
2. In the launcher, open **Co-op**, then **Game and host**, and type the host's address (`100.…`) into
   **Host's IP address**. Press **Done**.

</details>

<details>
<summary><b>Without a VPN</b> (for people who know their router)</summary>

1. The host types their PC's own address in the home network into **Host's IP address**. It usually
   starts with `192.168.`
2. The host presses **Start server**. The launcher then asks the router to open the ports by itself. If
   the router refuses, forward them to that PC by hand: TCP 31313, 31315 and 20443, and UDP 31314.
3. Everyone else types the host's **public** IP address. Once the ports are open, the host finds it in
   the launcher under **How to connect**.

</details>

<details>
<summary><b>It doesn't connect?</b></summary>

- The host has to press **Start server** first (step 3), and the launcher has to stay open.
- The VPN has to be on for everyone. Turn other VPNs, such as NordVPN, off.
- Everyone types the **host's** address, not their own.
- Somebody may have said No when Windows asked about the firewall. Press **Start server** or **PLAY**
  again: it asks once more, then say Yes.
- Everyone needs the same version. It is shown at the top left of the launcher.

</details>

### 3. Start the server (host only)

1. Press **Start server** at the bottom of the launcher. The line under it turns green:
   "Co-op Server: Running".
2. The first time, Windows asks whether to let co-op through its firewall. Say yes.

Keep the launcher open while you play: the server stops when you close it. Your team's world is kept
on the host's PC, so the same person should host each time.

### 4. Play

1. Press **PLAY** and choose **Continue**, **Load Game** or **New Game**. The co-op menu opens.
2. Make a team and invite the others, or accept an invitation.
3. The leader presses **Begin the hunt**.

In the game, **Insert** (or L3 + R3) opens the menu with **Co-op Team**, to invite someone or join a
running hunt.

If something breaks, press **F9** right away: it saves a report of the last half minute. The
launcher's **Support bundle** button packs it up for an
[issue](https://github.com/erik-bobinski/syans-Better-Co-op/issues). It contains pictures of your
game screen.

## How it works

```text
 Player's PC (each player)                          Host's PC (also plays)
 ┌──────────────────────────────────────────┐       ┌────────────────────────────────────┐
 │ Bloodborne PC (bbport): the 1.09 eboot   │ TCP   │ shadnet (server/): accounts, rooms │
 │ runs natively, renderer from shadPS4     │◄─────►│ and signaling                      │
 │  + co-op code (emulator/src/core/        │ UDP   │  + the co-op server: the team      │
 │    bloodborne_*): hooks and patches in   │◄─────►│    lobby, the teams' worlds, enemy │
 │    the game, team join, world sync       │ 31314 │    owners, and the relay of every  │
 │  + co-op map events (made by setup from  │       │    game's packets                  │
 │    the player's own event files)         │ HTTP  ├────────────────────────────────────┤
 │                                          │◄─────►│ the game's own online services     │
 └──────────────────────────────────────────┘       └────────────────────────────────────┘
   every game talks only to the server: one UDP link each, no peer-to-peer
```

- **The game runs itself.** Bloodborne PC loads the PS4 game's own x86-64 code and runs it on a
  small runtime with shadPS4's renderer. The co-op code is compiled into it (`bbport/gpu/bbcoop`
  wires it in) and changes the game at known places in the 1.09 eboot: about 125 patch sites and
  hooks, listed in one table (`emulator/src/core/bloodborne_patch_sites.h`); the launcher warns
  when another game patch writes over one of them.
- **Joining uses the game's own multiplayer, without summoning.** The team's host opens its game
  session itself (the game's own call) and sends its join data to the server; each member's game
  joins that session directly as soon as it stands in its world. Both games then run a normal
  Bloodborne session; the co-op code removes the limits that would end it (boss kills, lamp
  trips, deaths, map changes, the area restrictions) and puts players back together after loads.
- **The server in the middle.** Every game packet and co-op message goes through the server over
  one UDP link with its own resend and ordering (`docs/SERVER_COOP_PLAN.md`). The server keeps the
  team's world (kills, event flags, map state, enemy HP) as an ordered log, names one owner per
  map who runs its enemies, and keeps the teams and their worlds on disk across restarts. Who owns
  each event flag (host, per player, shared) is one table (`docs/FLAGS.md`).
- **Map events.** Some of the game's event scripts end early for a summoned player (boss rewards,
  boss fog, the first visit to the Dream). Setup patches copies of the player's own event files
  (`tools/re/party_boss_events.py`, which checks that only the intended instructions changed);
  the release only carries their expected hashes.
- **Self-hosted services.** `server/` is a shadNet server with the co-op server added (`server/coop`:
  the protobuf messages, the world log, the team lobby, trading). The game's own online requests (JSON over HTTP, as the PS4 game sends them)
  are answered by shadnet itself (`BloodborneBackend`, on by default) or the Python `backend/`, so
  the game goes online without the official or community servers.

More detail: [docs/BBPORT.md](docs/BBPORT.md) (the port and its co-op wiring),
[docs/SEAMLESS_COOP_PLAN.md](docs/SEAMLESS_COOP_PLAN.md) (the original plan),
[docs/WORLD_SYNC.md](docs/WORLD_SYNC.md), [docs/FLAGS.md](docs/FLAGS.md), and the handover notes
[docs/HANDOFF-PORT.md](docs/HANDOFF-PORT.md) and [docs/HANDOFF.md](docs/HANDOFF.md).

## Repository layout

| Folder | What it is | Upstream |
|---|---|---|
| `bbport/` | Bloodborne PC, the native port, with the launcher and the Windows packaging | [deadinside28/bloodborne_pc](https://github.com/deadinside28/bloodborne_pc), [Supermedo/bloodborne_pc](https://github.com/Supermedo/bloodborne_pc), [AdrianCsT/bloodborne_pc](https://github.com/0xCydral/bloodborne_pc) |
| `emulator/` | shadPS4 with the original P2P networking; `src/core/bloodborne_*` is the co-op code the port compiles in | [Wozzardman/shadp2p](https://github.com/Wozzardman/shadp2p) (from [shadPS4](https://github.com/shadps4-emu/shadPS4)) |
| `server/` | shadNet server: accounts, rooms, signaling, and the co-op server (team lobby, team worlds, the relay) | [Wozzardman/shadnet-p2p](https://github.com/Wozzardman/shadnet-p2p) |
| `backend/` | stand-in for the game's online services | the LocalServer of the Bloodborne PC Online community package |
| `tools/` | build, local CI, the co-op kits and releases, the test rig (`tools/rig`), RE helpers (`tools/re`) | |
| `docs/` | design notes and handovers | |
| `website/` | the original project's website (Next.js); this fork does not use it | |

All upstreams are imported with their full history (subtree merges), so `git log` shows their
authors. The shadPS4 build of the co-op (`emulator/`) still works but the port is the main target;
port and shadPS4 players cannot be in one party.

## Build from source

Windows only for now. Prerequisites:

- the port: [MSYS2](https://www.msys2.org) with the CLANG64 packages listed in
  [bbport/packaging/windows/README.md](bbport/packaging/windows/README.md), and a python.org
  Python 3.10+ (it freezes the launcher);
- the server and emulator: VS 2022 Build Tools (C++ workload, Windows SDK), LLVM **20.1.8**
  (clang-cl; 23 breaks googletest), CMake, Ninja, Qt 6.8.3 `msvc2022_64` in `C:\Qt` (via `aqt`);
- checks: Python 3.12 with `clang-format==19.1.7` and `reuse`; [jj](https://jj-vcs.github.io/jj/)
  for the local CI script.

```powershell
git clone https://github.com/erik-bobinski/syans-Better-Co-op.git C:\bb\bloodborne-server
cd C:\bb\bloodborne-server
git config submodule.emulator/externals/mesa-kosmickrisp.update none   # macOS-only
git submodule update --init --recursive
```

`BB_ROOT` (default `C:\bb`) holds the checkout. Build output goes to `C:\bb\out`, outside the tree.

| Script | What it does |
|---|---|
| `tools/build-bbport.ps1 [-Test]` | builds the port (`bbport/build.sh` in MSYS2 CLANG64) and, with `-Test`, its co-op tests |
| `tools/env.ps1` | dot-source it for an MSVC x64 dev shell with LLVM and Qt on PATH |
| `tools/build-emu.ps1` | builds the emulator (`out\emulator\build`) and its unit tests (`out\emulator\tests`) |
| `tools/build-server.ps1` | builds shadnet and its tests (`out\server`) |
| `tools/ci-check.ps1 -Component emulator\|server\|bbport\|backend\|tools [-All]` | local CI: clang-format 19, trailing whitespace, REUSE, build, tests |
| `tools/release-src.ps1` | prepares the reused release checkout `C:\bb\release-src` (see below) |
| `tools/make-release.ps1 -Version x.y.z` | builds the release setup `.exe` (see below) |
| `tools/make-port-kit.ps1` | the developers' test kit for a Bloodborne.PC.Online install |
| `tools/rig/run_scenario.py` | the automated multi-game test rig (two or three games on one PC) |

To play a build of your own, run `bash build.sh` and `bash packaging/windows/package.sh` in
`bbport/` (MSYS2 CLANG64 shell) and use `tools/make-release.ps1 -SkipPortBuild -AllowDirty`.

The website builds on its own with Node 22: `npm ci` and `npm run check` in `website/` (format,
lint, type check, tests and the production build); `tools/ci-check.ps1 -Component website` runs
the same. Deploying it is described in [website/README.md](website/README.md).

## Make a release

Every change merged into `main` is built and published as the next version by itself
(`.github/workflows/windows.yml`), with its notes from `docs/release-notes/v<version>.md`. Changes to
documentation alone publish nothing. The scripts below build a release by hand.

Releases build in one reused checkout, `C:\bb\release-src`, so everything builds incrementally:

```powershell
tools\release-src.ps1                     # moves C:\bb\release-src to main@origin (makes it the first time)
                                          # and says whether the emulator tests must run
```

It prints the build folders to use: they stay between releases, so the port, the server and the
account tool rebuild only what changed, and the emulator tests (the release ships no emulator) run
only when `emulator/` changed since they last passed (`tools\release-src.ps1 -MarkEmulatorTested`
after they pass). Never delete the checkout or its build folders after a release.

```powershell
tools\make-release.ps1 -Version 0.4.0 -DlssDir C:\bb\dlss-abi2                   # build the setup .exe
tools\make-release.ps1 -Version 0.4.0 -DlssDir C:\bb\dlss-abi2 -Publish -Prerelease  # ... and a draft pre-release
```

It builds the port and packages it, builds shadnet with its Qt DLLs and the account tool, adds the
release's texts (`tools/release/kit`), the backend and the event patcher, checks the result
(`tools/release/check_release.py`: everything a player needs is there, and no game file, save, log
or setting is), builds one setup `.exe` with Inno Setup (`tools/release/setup.iss`) with its
SHA-256 and, with `-Publish`, creates a **draft** release `v<version>` at the build's commit with
the setup attached (`gh`, or the GitHub API with `GITHUB_TOKEN` or git's stored credential). Check
the draft on GitHub and press Publish. The launcher updates itself from pre-releases (`-Prerelease`)
too.

- Build from a clean, pushed commit: the script refuses uncommitted changes unless `-AllowDirty`
  (test builds only; those cannot be published).
- `-GameDir <game folder with the 1.09 update>` names the game whose event files the release is
  tested with (default: the rig's game, `C:\bb\rig\port\game\CUSA03173`). Only their hashes go into
  the release (`event-reference.json`); each player's setup compares its own files against them.
- `-DlssDir <folder with bbport_dlss.dll and nvngx_dlss.dll>` or `-DlssSdk <checkout of
  github.com/NVIDIA/DLSS>` brings DLSS and frame generation; without either the build stops
  unless `-NoDlss`.
- `-SkipPortBuild` / `-SkipServerBuild` reuse the builds that are there.

## Credits and forks

**The co-op this is a fork of was made together by** [Yharnam Together](https://github.com/Amanises-Yharnam-Together/BBSC-Yharnam-Together) (Kaniel),
[AMANISES](https://github.com/CLSAMG22/BBSC) (CLS_AMG) and
[Supermedo](https://github.com/Supermedo/bloodborne_pc).

**Its supporters:** Fett750, abood, Kotori长尺, Prohorov Ilja, and one supporter who stayed anonymous.
Thank you.

**Its testers:** fra98_ (framilano), Hardwater, Onesadeye, aboood888848, Fahad, Mob, lelial, J2mF,
Kukar3x, Kaniel, Prohorov Ilja, .ζ͜长𐌏𐌕𐌏ᚱ𐌆, Lisara. **Special thanks** to framilano (fra98_) for the
[Bloodborne Nucleus Co-op Handler](https://github.com/framilano/BloodborneNucleusCoopHandler) and
Fahad (fhody125) for [No Dream For The Hunter](https://github.com/Mob100percent/NoDreamForTheHunterBB).

This project stands on the work of many people. Each part keeps its authors' history and license.

| Project | What it brings |
|---|---|
| [shadPS4](https://github.com/shadps4-emu/shadPS4) | The PS4 emulator: the renderer and shader recompiler the port draws with, and the network and NP libraries the online play uses |
| [Wozzardman/shadp2p](https://github.com/Wozzardman/shadp2p) | shadPS4 with peer-to-peer networking and Bloodborne online play: where this co-op started (`emulator/`) |
| [Wozzardman/shadnet-p2p](https://github.com/Wozzardman/shadnet-p2p) | The shadNet server (by the shadPS4 team) with P2P support (`server/`) |
| [deadinside28/bloodborne_pc](https://github.com/deadinside28/bloodborne_pc) | Bloodborne PC, the native port (releases 0.4 to 0.51 merged) |
| [Supermedo/bloodborne_pc](https://github.com/Supermedo/bloodborne_pc) | The port on Windows, the launcher in 13 languages, DLSS, FSR 3.1 and FSR 4 |
| [AdrianCsT/bloodborne_pc](https://github.com/0xCydral/bloodborne_pc) (now 0xCydral) | Windows releases 1.6 and 1.7: the redesigned launcher, Install from PKG, frame generation, XeSS, ReShade, the mouse camera and many fixes |
| Bloodborne PC Online community package | The LocalServer stand-in for the game's online services that `backend/` started from |
| [BB.Chalices.Reborn](https://github.com/LL4nc33/BB.Chalices.Reborn) by LL4nc33 | The list of chalice dungeons our server finds by glyph, from the Tomb Prospectors' research |
| [Noxde's dungeon list](https://gist.github.com/Noxde/a29f699f4175bf315d9bd4baeebefb66) | The community's best known chalice dungeons in that list, with their offerings |
| [The Hunter's Dream](https://thehuntersdream.com) by droogie | The community server for Bloodborne's online content, whose service layout the backend follows |
| Kyo, Lance McDonald, auser1337, illusion, emoose and others | The community game patches for 1.09 (`bbport/patches/Bloodborne.xml`): frame rate, resolution, effects |
| [LukeYui's Elden Ring Seamless Co-op](https://www.nexusmods.com/eldenring/mods/510), Elden Ring Nightreign | The ideas: seamless co-op and party death (no code) |

Bundled in the release, unmodified unless noted: Intel XeSS (Intel license), NVIDIA DLSS
(`nvngx_dlss.dll`, NVIDIA's license; the bridge is adapted from
[IFreemz/shadPS4-Bloodborne-DLSS-FSR](https://github.com/IFreemz/shadPS4-Bloodborne-DLSS-FSR), MIT),
the AMD FidelityFX SDK and [FireBurn's FSR-Vulkan](https://github.com/FireBurn/FSR-Vulkan) (MIT),
[PkgTool / LibOrbisPkg](https://github.com/maxton/LibOrbisPkg) (LGPL-3.0),
[ReShade](https://reshade.me) (BSD-3-Clause) with effects by CeeJay.dk, AMD and haasn/JPulowski
(MIT), Qt 6 (LGPL-3.0, next to shadnet), and the libraries listed in
[bbport/README.md](bbport/README.md#credits-and-licenses). The release's `CREDITS.txt` and
`licenses\` folder carry them all.

## License

GNU General Public License v2.0 or later, like shadPS4 and the port it is built on
(`emulator/LICENSES/GPL-2.0-or-later.txt`, `bbport/LICENSE`). Third-party components keep their own
licenses (`emulator/LICENSES`, `server/LICENSES`, `bbport/packaging/windows/licenses`).

Bloodborne is a trademark of Sony Interactive Entertainment. This project contains no game code or
assets and is not affiliated with, endorsed or sponsored by Sony Interactive Entertainment,
FromSoftware, AMD, Intel or NVIDIA.
