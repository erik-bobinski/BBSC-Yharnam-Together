#!/usr/bin/env bash
# SPDX-FileCopyrightText: Copyright 2026 shadPS4 Emulator Project
# SPDX-License-Identifier: GPL-2.0-or-later
# The co-op rules' unit tests (emulator/tests/bloodborne) that need no game, built in MSYS2 CLANG64
# without the rest of the emulator: coop-unit-tests.sh [output folder] [jobs]
set -euo pipefail
cd -- "$(dirname -- "$0")/../../emulator"
out=${1:-/tmp/coop-unit-tests}
jobs=${2:-$(nproc)}
mkdir -p "$out"
protoc --proto_path=../server/coop --cpp_out="$out" ../server/coop/coop.proto
read -r -a protobuf_flags <<< "$(pkg-config --cflags protobuf)"
flags=(-std=c++23 -O0 -Isrc -I../server "-I$out" -DFMT_HEADER_ONLY -w "${protobuf_flags[@]}"
       "-DBLOODBORNE_FLAG_RULES=\"$(cygpath -m "$PWD/tests/bloodborne/flag_rules_expected.txt")\"")
sources=(src/core/bloodborne_altar.cpp src/core/bloodborne_party.cpp src/core/bloodborne_team.cpp
         ../server/coop/world_log.cpp "$out/coop.pb.cc"
         tests/bloodborne/test_bloodborne_{flag_rules,place,team,altar,enemy_owner,lamp_rest,sound_log,remote_turn,steady_wind,copy_steps}.cpp)
printf '%s\n' "${sources[@]}" | xargs -P "$jobs" -I{} bash -c '
    source=$1; out=$2; shift 2
    clang++ "$@" -c "$source" -o "$out/$(basename "${source%.*}").o"' _ {} "$out" "${flags[@]}"
read -r -a protobuf <<< "$(pkg-config --libs protobuf)"
clang++ "$out"/*.o -lgtest -lgtest_main -lfmt "${protobuf[@]}" -o "$out/coop-unit-tests.exe"
"$out/coop-unit-tests.exe" --gtest_brief=1
