// SPDX-FileCopyrightText: Copyright 2026 shadNet Project
// SPDX-License-Identifier: GPL-2.0-or-later

// Hunters' names as players see and type them (UTF-8). Both sides use these: the server's searches
// and invites by name, the game's lists.
#pragma once

#include <cstddef>
#include <string>
#include <string_view>

namespace BloodborneCoop {

// A hunter whose name nobody heard yet.
constexpr std::string_view UnknownHunter = "Hunter";

// Whether `name` is an id the launcher made for a player without an account ('p' and 14 hex
// digits, bbport_coop.py with_player_id): never a name to show or to find somebody by.
inline bool IsMadeUpId(std::string_view name) {
    if (name.size() != 15 || name.front() != 'p') {
        return false;
    }
    return name.substr(1).find_first_not_of("0123456789abcdef") == std::string_view::npos;
}

// `name` as the screens show it: a hunter without a name instead of a launcher's id.
inline std::string ShownHunterName(std::string_view name) {
    return std::string{name.empty() || IsMadeUpId(name) ? UnknownHunter : name};
}

// The first `most` bytes of `text` at most, never half a letter.
inline std::string_view CutText(std::string_view text, size_t most) {
    if (text.size() <= most) {
        return text;
    }
    while (most > 0 && (static_cast<unsigned char>(text[most]) & 0xC0) == 0x80) {
        --most;
    }
    return text.substr(0, most);
}

// The lower case of one letter: Latin (with accents), Greek, Cyrillic and full width Latin; any
// other as it is.
constexpr char32_t LowerLetter(char32_t c) {
    const auto in = [c](char32_t first, char32_t last) { return c >= first && c <= last; };
    if (in(U'A', U'Z') || (in(0xC0, 0xDE) && c != 0xD7) || (in(0x391, 0x3A9) && c != 0x3A2) ||
        in(0x410, 0x42F) || in(0xFF21, 0xFF3A)) {
        return c + 0x20;
    }
    if (in(0x400, 0x40F)) {
        return c + 0x50;
    }
    switch (c) {
    case 0x130:
        return U'i';
    case 0x178:
        return 0xFF;
    case 0x386:
        return 0x3AC;
    case 0x388:
    case 0x389:
    case 0x38A:
        return c + 0x25;
    case 0x38C:
        return 0x3CC;
    case 0x38E:
    case 0x38F:
        return c + 0x3F;
    case 0x3C2: // the sigma at a word's end
        return 0x3C3;
    case 0x4C0:
        return 0x4CF;
    default:
        break;
    }
    // Pairs, the capital first: at an odd number here, at an even one there.
    if (in(0x139, 0x148) || in(0x179, 0x17E) || in(0x4C1, 0x4CE)) {
        return c % 2 == 1 ? c + 1 : c;
    }
    if ((in(0x100, 0x177) && c != 0x131 && c != 0x138 && c != 0x149) || in(0x460, 0x481) ||
        in(0x48A, 0x4BF) || in(0x4D0, 0x52F)) {
        return c % 2 == 0 ? c + 1 : c;
    }
    return c;
}

// A name as names are compared: lower case, without the spaces around it. Bytes that are no UTF-8
// stay as they are.
inline std::string FoldName(std::string_view name) {
    while (!name.empty() && name.front() == ' ') {
        name.remove_prefix(1);
    }
    while (!name.empty() && name.back() == ' ') {
        name.remove_suffix(1);
    }
    std::string out;
    out.reserve(name.size());
    for (size_t at = 0; at < name.size();) {
        const auto byte = [&](size_t i) { return static_cast<unsigned char>(name[at + i]); };
        const auto more = [&](size_t i) {
            return at + i < name.size() && (byte(i) & 0xC0) == 0x80;
        };
        char32_t letter = byte(0);
        size_t length = 1;
        if (letter >= 0xC2 && letter < 0xE0 && more(1)) {
            letter = (letter & 0x1F) << 6 | (byte(1) & 0x3F);
            length = 2;
        } else if (letter >= 0xE0 && letter < 0xF0 && more(1) && more(2)) {
            letter = (letter & 0x0F) << 12 | char32_t(byte(1) & 0x3F) << 6 | (byte(2) & 0x3F);
            length = 3;
        } else if (letter >= 0x80) {
            out += name[at++]; // four bytes (no letter with a case we fold), or no UTF-8
            continue;
        }
        const char32_t lower = LowerLetter(letter);
        if (lower == letter) {
            out += name.substr(at, length);
        } else if (lower < 0x80) {
            out += static_cast<char>(lower);
        } else if (lower < 0x800) {
            out += static_cast<char>(0xC0 | lower >> 6);
            out += static_cast<char>(0x80 | (lower & 0x3F));
        } else {
            out += static_cast<char>(0xE0 | lower >> 12);
            out += static_cast<char>(0x80 | (lower >> 6 & 0x3F));
            out += static_cast<char>(0x80 | (lower & 0x3F));
        }
        at += length;
    }
    return out;
}

} // namespace BloodborneCoop
