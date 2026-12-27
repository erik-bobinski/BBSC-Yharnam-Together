// SPDX-License-Identifier: GPL-2.0-or-later
// bbport: the game's event flags for a bug report: every door, lamp, boss, item and altar it
// remembers. Read from any thread through a copy that does not fault (`read`: address, to, size,
// whether it was all there): the game goes on changing them meanwhile. tools/re/glitch_state.py
// reads flags.bin and compares two players' reports.
#pragma once

#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <map>
#include <set>
#include <string>
#include <vector>

namespace BbReport {
/// The store (1.09's, at `Manager`): blocks of `per_block` flags in a red-black tree by id, a
/// flag's bit the top one of its byte first (EventFlagBits, bloodborne_flags_store.cpp).
struct Flags {
    static constexpr uint64_t Manager = 0x800000000 + 0x0553B100;
    uint32_t per_block = 0;
    std::map<uint32_t, std::vector<uint8_t>> blocks;

    template <typename Read>
    static Flags Take(const Read& read, uint64_t manager_at = Manager) {
        Flags flags;
        const auto word = [&](uint64_t at) {
            uint64_t value = 0;
            return at >= 0x10000 && read(at, &value, sizeof(value)) ? value : 0;
        };
        const uint64_t manager = word(manager_at);
        const uint64_t sizes = word(manager + 0x1C), pool = word(manager + 0x28), head = word(manager + 0x38);
        const auto per_block = uint32_t(sizes), bytes = uint32_t(sizes >> 32);
        if (manager == 0 || head == 0 || per_block == 0 || bytes == 0 || bytes > (1u << 16) || per_block > bytes * 8) {
            return flags;
        }
        flags.per_block = per_block;
        std::vector<uint64_t> todo{word(head + 8)};
        std::set<uint64_t> seen;
        while (!todo.empty() && seen.size() < 20000) {
            const uint64_t at = todo.back();
            todo.pop_back();
            uint8_t node[0x38];
            if (at < 0x10000 || !seen.insert(at).second || !read(at, node, sizeof(node)) || node[0x19] != 0) {
                continue; // node[0x19]: the tree's end
            }
            const auto field = [&](size_t offset, auto value) {
                std::memcpy(&value, node + offset, sizeof(value));
                return value;
            };
            todo.push_back(field(0, uint64_t{}));
            todo.push_back(field(0x10, uint64_t{}));
            const auto kind = field(0x28, uint32_t{});
            const uint64_t bits = kind == 2   ? field(0x30, uint64_t{})
                                  : kind == 1 ? pool + uint64_t(bytes) * field(0x30, uint32_t{})
                                              : 0;
            std::vector<uint8_t> block(bytes);
            if (bits != 0 && read(bits, block.data(), block.size())) {
                flags.blocks.emplace(field(0x20, uint32_t{}), std::move(block));
            }
        }
        return flags;
    }

    bool On(int flag) const {
        const auto block = blocks.find(uint32_t(flag) / std::max(per_block, 1u));
        const uint32_t bit = uint32_t(flag) % std::max(per_block, 1u);
        return per_block != 0 && block != blocks.end() && bit / 8 < block->second.size() &&
               (block->second[bit / 8] & (0x80 >> bit % 8)) != 0;
    }
    std::vector<int> OnIn(int from, int to) const {
        std::vector<int> on;
        for (int flag = from; flag < to; ++flag) {
            if (On(flag)) {
                on.push_back(flag);
            }
        }
        return on;
    }
    size_t Count() const {
        size_t count = 0;
        for (const auto& [id, block] : blocks) {
            for (const uint8_t byte : block) {
                count += size_t(__builtin_popcount(byte));
            }
        }
        return count;
    }

    /// "BBFLAGS1", flags per block, bytes per block, blocks, then each block's id and bytes.
    std::string File() const {
        std::string out = "BBFLAGS1";
        const auto put = [&](uint32_t value) { out.append(reinterpret_cast<const char*>(&value), sizeof(value)); };
        put(per_block);
        put(blocks.empty() ? 0 : uint32_t(blocks.begin()->second.size()));
        put(uint32_t(blocks.size()));
        for (const auto& [id, block] : blocks) {
            put(id);
            out.append(reinterpret_cast<const char*>(block.data()), block.size());
        }
        return out;
    }

    /// The seven altars (bloodborne_altar.h): each one's record starts with the dungeon its
    /// chalice opened; its lanterns are among its own copy of that dungeon's flags.
    std::string Altars() const {
        std::string out;
        char text[64];
        for (int altar = 0; altar < 7; ++altar) {
            const int base = 94000000 + altar * 100000, copy = 14000000 + altar * 100000;
            uint8_t record[8]{};
            for (int bit = 0; bit < 64; ++bit) {
                record[bit / 8] |= uint8_t(On(base + bit) ? 0x80 >> bit % 8 : 0);
            }
            std::snprintf(text, sizeof(text), "altar %d: ", altar + 1);
            out += text;
            if (record[0] == 0x1D) {
                std::snprintf(text, sizeof(text), "dungeon m29_%02d_%02x_%02x, ", record[1], record[2], record[3]);
                out += text;
            } else {
                out += record[0] == 0xFF ? "empty, " : "no dungeon's record, ";
            }
            std::string lanterns;
            for (const int flag : OnIn(copy + 7810, copy + 8192)) {
                lanterns += (lanterns.empty() ? "" : " ") + std::to_string(flag % 100000);
            }
            out += "lanterns " + (lanterns.empty() ? std::string{"none"} : lanterns) + ", " +
                   std::to_string(OnIn(copy, copy + 10000).size()) + " flags of its dungeon on\n";
        }
        return out;
    }
};
} // namespace BbReport
