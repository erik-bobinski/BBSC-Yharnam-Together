// SPDX-License-Identifier: GPL-2.0-or-later
// bbport: what a bug report's texts must not tell: who plays, from where, and what they sign in
// with. A name or id becomes <player 1a2b>, the same in every player's report of one session (two
// reports can be laid side by side), an address <ip 3c4d>, an e-mail <e-mail>, the user's folder
// %USERPROFILE%, a password <secret>. Pictures keep what they show.
#pragma once

#include <algorithm>
#include <cctype>
#include <cstdint>
#include <cstdio>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace BbReport {
class Scrub {
public:
    void Player(std::string_view name) {
        if (name.size() < 2 || name == "Hunter") { // the game's word for a player of unknown name
            return;
        }
        // The boards know a member by its online id's bytes in hex, zeros after it: the lobby lists
        // the others by that alone, and the log has both.
        const std::string id = OnlineId(name);
        if (!id.empty()) {
            name = id;
        }
        const std::string tag = Tag("player", name);
        Add(std::string(name), tag);
        std::string hex;
        for (const unsigned char c : name) {
            hex += "0123456789abcdef"[c >> 4];
            hex += "0123456789abcdef"[c & 15];
        }
        if (name.size() >= 4) {
            hexes_.emplace_back(std::move(hex), tag);
        }
    }
    void Secret(std::string_view text) {
        if (text.size() >= 4) {
            Add(std::string(text), "<secret>");
        }
    }
    void Folder(std::string path) {
        if (path.size() < 4) {
            return;
        }
        folders_.push_back(path);
        std::ranges::replace(path, '\\', '/');
        folders_.push_back(std::move(path));
    }

    std::string operator()(std::string text) const {
        for (const auto& folder : folders_) {
            ReplaceAll(text, folder, "%USERPROFILE%", false, true);
        }
        for (const auto& [hex, tag] : hexes_) {
            for (size_t at = 0; (at = text.find(hex, at)) != std::string::npos; at += tag.size()) {
                size_t end = at + hex.size();
                while (end + 1 < text.size() && text[end] == '0' && text[end + 1] == '0') {
                    end += 2;
                }
                text.replace(at, end - at, tag);
            }
        }
        for (const auto& [word, tag] : words_) {
            ReplaceAll(text, word, tag, true, false);
        }
        return Addresses(std::move(text));
    }

private:
    /// The online id a board's name is the hex of, "" when it is not one.
    static std::string OnlineId(std::string_view hex) {
        std::string id;
        if (hex.size() < 6 || hex.size() % 2 != 0 || hex.find_first_not_of("0123456789abcdef") != std::string_view::npos) {
            return {};
        }
        for (size_t i = 0; i < hex.size(); i += 2) {
            id += char(std::stoi(std::string(hex.substr(i, 2)), nullptr, 16));
        }
        id.erase(id.find_last_not_of('\0') + 1);
        const bool written = id.size() >= 3 && std::ranges::all_of(id, [](unsigned char c) {
            return std::isalnum(c) || c == '_' || c == '-' || c == '.' || c == '@';
        });
        return written ? id : std::string{};
    }
    static std::string Tag(const char* kind, std::string_view text) {
        uint32_t hash = 2166136261u;
        for (const unsigned char c : text) {
            hash = (hash ^ c) * 16777619u;
        }
        char tag[32];
        std::snprintf(tag, sizeof(tag), "<%s %04x>", kind, (hash >> 16 ^ hash) & 0xFFFF);
        return tag;
    }
    void Add(std::string word, std::string tag) {
        if (std::ranges::none_of(words_, [&](const auto& known) { return known.first == word; })) {
            words_.emplace_back(std::move(word), std::move(tag));
            // "Erik the Bold" before "Erik".
            std::ranges::stable_sort(words_, [](const auto& a, const auto& b) { return a.first.size() > b.first.size(); });
        }
    }
    static bool IsWord(char c) {
        return std::isalnum(static_cast<unsigned char>(c)) || c == '_' || static_cast<unsigned char>(c) >= 0x80;
    }
    static void ReplaceAll(std::string& text, const std::string& from, const std::string& to, bool whole, bool any_case) {
        const auto same = [&](char a, char b) {
            return a == b || (any_case && std::tolower(static_cast<unsigned char>(a)) == std::tolower(static_cast<unsigned char>(b)));
        };
        for (auto at = text.begin();;) {
            at = std::search(at, text.end(), from.begin(), from.end(), same);
            if (at == text.end()) {
                return;
            }
            const auto end = at + std::ptrdiff_t(from.size());
            if (whole && ((at != text.begin() && IsWord(*(at - 1)) && IsWord(from.front())) ||
                          (end != text.end() && IsWord(*end) && IsWord(from.back())))) {
                ++at; // inside a longer word
                continue;
            }
            const auto offset = at - text.begin();
            text.replace(at, end, to);
            at = text.begin() + offset + std::ptrdiff_t(to.size());
        }
    }
    /// IPv4 addresses but this PC's own and none (127.*, 0.0.0.0), also as the network code writes
    /// them (0a1da3a6:3658, 0xa1da3a6:3658), and e-mail addresses.
    static std::string Addresses(std::string text) {
        std::string out;
        out.reserve(text.size());
        const auto digit = [&](size_t i) { return i < text.size() && text[i] >= '0' && text[i] <= '9'; };
        const auto mail = [&](size_t i) {
            return i < text.size() && (std::isalnum(static_cast<unsigned char>(text[i])) || std::string_view("._%+-").contains(text[i]));
        };
        for (size_t i = 0; i < text.size();) {
            if (digit(i) && (i == 0 || (!digit(i - 1) && text[i - 1] != '.' && !IsWord(text[i - 1])))) {
                size_t end = i;
                int parts = 0;
                for (bool fits = true; fits && parts < 4; ++parts) {
                    size_t from = end;
                    int value = 0;
                    while (digit(end) && end - from < 4) {
                        value = value * 10 + (text[end++] - '0');
                    }
                    if (end == from || end - from > 3 || value > 255) {
                        break;
                    }
                    if (parts < 3) {
                        fits = end < text.size() && text[end] == '.';
                        if (!fits) {
                            break;
                        }
                        ++end;
                    }
                }
                const std::string_view address(text.data() + i, end - i);
                if (parts == 4 && !digit(end) && !(end < text.size() && text[end] == '.' && digit(end + 1)) &&
                    !address.starts_with("127.") && address != "0.0.0.0") {
                    out += Tag("ip", address);
                    i = end;
                    continue;
                }
            }
            const auto hex_digit = [&](size_t at) {
                return digit(at) || (at < text.size() && text[at] >= 'a' && text[at] <= 'f');
            };
            if (hex_digit(i) && (i == 0 || !IsWord(text[i - 1]) || (i > 1 && text[i - 1] == 'x' && text[i - 2] == '0'))) {
                size_t end = i, port = 0;
                while (hex_digit(end)) {
                    ++end;
                }
                while (end < text.size() && text[end] == ':' && digit(end + 1 + port)) {
                    ++port;
                }
                const std::string number = text.substr(i, end - i);
                if ((number.size() == 7 || number.size() == 8) && port >= 1 && port <= 5 && !number.starts_with("7f0000") &&
                    number != "00000000" && number != "0100007f") {
                    out += Tag("ip", number);
                    i = end;
                    continue;
                }
            }
            if (text[i] == '@' && mail(i + 1)) {
                size_t from = out.size();
                while (from > 0 && (std::isalnum(static_cast<unsigned char>(out[from - 1])) || std::string_view("._%+-").contains(out[from - 1]))) {
                    --from;
                }
                size_t end = i + 1;
                while (mail(end)) {
                    ++end;
                }
                if (from < out.size() && std::string_view(text).substr(i, end - i).contains('.')) {
                    out.resize(from);
                    out += "<e-mail>";
                    i = end;
                    continue;
                }
            }
            out += text[i++];
        }
        return out;
    }

    std::vector<std::pair<std::string, std::string>> words_, hexes_;
    std::vector<std::string> folders_;
};
} // namespace BbReport
