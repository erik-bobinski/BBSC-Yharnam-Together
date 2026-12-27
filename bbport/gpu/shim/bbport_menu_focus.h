// SPDX-License-Identifier: GPL-2.0-or-later
// bbport co-op: where the focus goes on our button screens (bbport_overlay.cpp Team::), apart from
// ImGui so a test can hold it to the screen's grid. Kaniel 2026-10-29: on the team screen Up went to
// the button on the left and Left from a row's first button to the row above ("when you press up you
// expect to go to the higher row"); the mouse lost to the old focus when it pointed at a button drawn
// before it. The buttons are their rectangles on screen, in the order they are drawn.

#pragma once

#include <cmath>
#include <span>

namespace BbMenuFocus {

/// A button on screen: its corners, and whether it can be pressed (one that cannot is passed over).
struct Item {
    float x0 = 0.0f, y0 = 0.0f, x1 = 0.0f, y1 = 0.0f;
    bool enabled = true;
    int list = 0;      // the list on the screen it is in (0: none)
    bool harm = false; // it takes something away: Remove, Decline, Leave
    bool box = false;  // a box to type in
};

/// A move: the d-pad's four ways, Next (the next button as drawn), or none.
enum class Dir { None, Up, Down, Left, Right, Next };

namespace Detail {

inline float CentreX(const Item& i) {
    return (i.x0 + i.x1) * 0.5f;
}
inline float CentreY(const Item& i) {
    return (i.y0 + i.y1) * 0.5f;
}

/// One row: their middles closer than half the lower button's height.
inline bool SameRow(const Item& a, const Item& b) {
    const float h = std::fmin(a.y1 - a.y0, b.y1 - b.y0);
    return std::fabs(CentreY(a) - CentreY(b)) < h * 0.5f;
}

/// How far apart two buttons are side to side: 0 when they overlap, else the gap between them.
inline float Apart(const Item& a, const Item& b) {
    return std::fmax(0.0f, std::fmax(a.x0 - b.x1, b.x0 - a.x1));
}

} // namespace Detail

/// The button the focus goes to from `from` (an index into `items`) moving `dir`. Left and Right
/// stay in the row (past its end to a list beside it, else round to its other end); Up and Down go to
/// the nearest row above or below, to its button nearest under or over this one (past the top or the
/// bottom, round to the other end). A focus on no button goes to the first one that can be pressed.
/// Without `wrap` an end is an end: the focus stays there.
inline int Step(std::span<const Item> items, int from, Dir dir, bool wrap = true) {
    using namespace Detail;
    const int n = static_cast<int>(items.size());
    if (n == 0) {
        return -1;
    }
    if (from < 0 || from >= n) {
        for (int i = 0; i < n; ++i) {
            if (items[static_cast<size_t>(i)].enabled) {
                return i;
            }
        }
        return 0;
    }
    const Item& here = items[static_cast<size_t>(from)];
    const auto at = [&](int i) -> const Item& { return items[static_cast<size_t>(i)]; };
    switch (dir) {
    case Dir::None:
        return from;
    case Dir::Next:
        for (int k = 1; k < n; ++k) {
            const int i = (from + k) % n;
            if (at(i).enabled) {
                return i;
            }
        }
        return from;
    case Dir::Left:
    case Dir::Right: {
        const float sign = dir == Dir::Right ? 1.0f : -1.0f;
        int best = -1, far = -1;
        float best_d = 0.0f, far_d = 0.0f;
        for (int i = 0; i < n; ++i) {
            if (i == from || !at(i).enabled || !SameRow(here, at(i))) {
                continue;
            }
            const float d = (CentreX(at(i)) - CentreX(here)) * sign;
            if (d > 0.0f && (best < 0 || d < best_d)) {
                best = i;
                best_d = d;
            }
            if (d < 0.0f && (far < 0 || d < far_d)) {
                far = i; // the row's other end
                far_d = d;
            }
        }
        if (best >= 0) {
            return best;
        }
        // Lists side by side: past a row's end to the nearest row of the list there, level with it or
        // not (an invitation beside the search box was out of reach from the hunters under it).
        float list_y = 0.0f, list_x = 0.0f;
        for (int i = 0; i < n && here.list != 0; ++i) {
            const bool beside = at(i).list != 0 && at(i).list != here.list && Apart(here, at(i)) > 0.0f;
            const float x = (CentreX(at(i)) - CentreX(here)) * sign;
            if (!at(i).enabled || !beside || x <= 0.0f) {
                continue;
            }
            const float y = std::fabs(CentreY(at(i)) - CentreY(here));
            if (best < 0 || y < list_y - 1.0f || (y < list_y + 1.0f && x < list_x)) {
                best = i;
                list_y = y;
                list_x = x;
            }
        }
        return best >= 0 ? best : wrap && far >= 0 ? far : from;
    }
    case Dir::Up:
    case Dir::Down: {
        const float sign = dir == Dir::Down ? 1.0f : -1.0f;
        // The nearest row that way, else (round) the farthest the other way.
        int row = -1, round = -1;
        float row_d = 0.0f, round_d = 0.0f;
        for (int i = 0; i < n; ++i) {
            if (i == from || !at(i).enabled || SameRow(here, at(i))) {
                continue;
            }
            const float d = (CentreY(at(i)) - CentreY(here)) * sign;
            if (d > 0.0f && (row < 0 || d < row_d)) {
                row = i;
                row_d = d;
            }
            if (d < 0.0f && (round < 0 || d < round_d)) {
                round = i;
                round_d = d;
            }
        }
        const int anchor = row >= 0 ? row : wrap ? round : -1;
        if (anchor < 0) {
            return from;
        }
        // In that row: the button nearest side to side (overlapping first, then the closest middle).
        int best = -1;
        float best_apart = 0.0f, best_mid = 0.0f;
        for (int i = 0; i < n; ++i) {
            if (!at(i).enabled || !SameRow(at(anchor), at(i))) {
                continue;
            }
            const float apart = Apart(here, at(i)), mid = std::fabs(CentreX(at(i)) - CentreX(here));
            if (best < 0 || apart < best_apart || (apart == best_apart && mid < best_mid)) {
                best = i;
                best_apart = apart;
                best_mid = mid;
            }
        }
        return best;
    }
    }
    return from;
}

/// Straight to the next part of the screen under (`dir` Down) or over (Up) the one with `from`, round the ends:
/// out of a long list without a press for each of its rows. A list is a part (one beside another: the one
/// nearer to `from`), and so is a row of buttons in no list. In a list it goes to the first row that
/// shows, not to the box over it.
inline int Jump(std::span<const Item> items, int from, Dir dir) {
    using namespace Detail;
    const int n = static_cast<int>(items.size());
    if (from < 0 || from >= n || (dir != Dir::Up && dir != Dir::Down)) {
        return from;
    }
    const Item& here = items[static_cast<size_t>(from)];
    const auto at = [&](int i) -> const Item& { return items[static_cast<size_t>(i)]; };
    const auto same = [](const Item& a, const Item& b) {
        return a.list != 0 ? a.list == b.list : b.list == 0 && SameRow(a, b);
    };
    // A part's place on screen: the corners of all its buttons.
    const auto place = [&](const Item& a) {
        Item whole = a;
        for (const Item& b : items) {
            if (same(a, b)) {
                whole.x0 = std::fmin(whole.x0, b.x0);
                whole.y0 = std::fmin(whole.y0, b.y0);
                whole.x1 = std::fmax(whole.x1, b.x1);
                whole.y1 = std::fmax(whole.y1, b.y1);
            }
        }
        return whole;
    };
    const Item mine = place(here);
    const auto beside = [](const Item& a, const Item& b) { return a.y0 < b.y1 - 1.0f && b.y0 < a.y1 - 1.0f; };
    // The nearest part that way, else (round) the farthest the other way.
    int part = -1, round = -1;
    float part_d = 0.0f, round_d = 0.0f;
    for (int i = 0; i < n; ++i) {
        if (!at(i).enabled || same(here, at(i))) {
            continue;
        }
        const Item there = place(at(i));
        if (beside(mine, there)) {
            continue;
        }
        const float d = dir == Dir::Down ? there.y0 - mine.y0 : mine.y0 - there.y0;
        if (d > 0.0f && (part < 0 || d < part_d)) {
            part = i;
            part_d = d;
        }
        if (d < 0.0f && (round < 0 || d < round_d)) {
            round = i;
            round_d = d;
        }
    }
    int found = part >= 0 ? part : round;
    if (found < 0) {
        return from;
    }
    const Item first = place(at(found));
    for (int i = 0; i < n; ++i) {
        if (at(i).enabled && at(i).list != 0 && beside(first, place(at(i))) &&
            Apart(here, place(at(i))) < Apart(here, place(at(found)))) {
            found = i;
        }
    }
    // In a list its first row, in a row the button nearest side to side (overlapping, then the closest middle).
    int best = -1;
    for (int i = 0; i < n; ++i) {
        const Item& item = at(i);
        if (!item.enabled || !same(at(found), item)) {
            continue;
        }
        const auto row = [](const Item& a) { return CentreY(a) + (a.box ? 100000.0f : 0.0f); };
        const auto side = [&](const Item& a) { return Apart(here, a) * 100.0f + std::fabs(CentreX(a) - CentreX(here)); };
        if (best < 0 || row(item) < row(at(best)) - 1.0f ||
            (row(item) < row(at(best)) + 1.0f && side(item) < side(at(best)))) {
            best = i;
        }
    }
    return best;
}

/// The focus at the end of a frame: the button the mouse moved onto or clicked (`pointed`, -1 for
/// none) whatever its place in the order, else `current` moved `dir`.
inline int Settle(std::span<const Item> items, int current, int pointed, Dir dir, bool wrap = true) {
    if (pointed >= 0 && pointed < static_cast<int>(items.size())) {
        return pointed;
    }
    return Step(items, current, dir, wrap);
}

/// Where the focus goes when its button went (a row answered, a list that moved up): the one that can
/// be pressed nearest to where it stood, its own row first; -1 when none can. One that takes something
/// away only when there is no other: a press meant for the button that went must not remove a hunter.
inline int Nearest(std::span<const Item> items, const Item& was) {
    using namespace Detail;
    int best = -1;
    float best_d = 0.0f;
    bool best_harm = false;
    for (int i = 0; i < static_cast<int>(items.size()); ++i) {
        const Item& item = items[static_cast<size_t>(i)];
        if (!item.enabled || (best >= 0 && item.harm && !best_harm)) {
            continue;
        }
        const float dx = CentreX(item) - CentreX(was), dy = CentreY(item) - CentreY(was);
        // A row away counts as much as four buttons to the side.
        const float d = std::fabs(dx) + (SameRow(item, was) ? 0.0f : std::fabs(dy) * 4.0f);
        if (best < 0 || (best_harm && !item.harm) || d < best_d) {
            best = i;
            best_d = d;
            best_harm = item.harm;
        }
    }
    return best;
}

/// The stick as the d-pad: past half its way it points (the longer way of the two), and it points on
/// until it is back under a third, so a stick held near the edge, or one that never rests quite in
/// the middle, does not run through the buttons. `was`: what this gave the last time.
inline Dir StickDir(float x, float y, Dir was) {
    const float ax = std::fabs(x), ay = std::fabs(y);
    const float way = std::fmax(ax, ay);
    if (way < (was == Dir::None ? 0.5f : 0.35f)) {
        return Dir::None;
    }
    if (was != Dir::None && way < 0.5f) {
        return was;
    }
    return ax > ay ? (x > 0.0f ? Dir::Right : Dir::Left) : (y > 0.0f ? Dir::Down : Dir::Up);
}

/// A direction held down: a move at once, the next after a rest, then steadily, at the pace of the
/// game's own lists (measured by their ticks; ImGui's own repeat went twenty rows a second).
struct Repeat {
    static constexpr double First = 0.235, Every = 0.1;
    struct Move {
        Dir dir = Dir::None;
        bool held = false; // not the press itself: it stops at an end instead of going round
    };

    Move Tick(Dir now_held, double now) {
        if (swallowed) {
            swallowed = now_held != Dir::None;
            held = now_held;
            return {};
        }
        if (now_held != held) {
            held = now_held;
            next = now + First;
            return {held, false};
        }
        if (held == Dir::None || now < next) {
            return {};
        }
        next = now + Every;
        return {held, true};
    }
    /// Nothing until every direction is let go (a page opened while one was held).
    void Swallow() {
        swallowed = true;
    }

    Dir held = Dir::None;
    double next = 0.0;
    bool swallowed = false;
};

/// The value `by` steps from `at` among `count`, round the ends.
constexpr int Cycle(int at, int count, int by) {
    return ((at + by) % count + count) % count;
}

/// A list longer than its room: which row is the first shown, `rows` of `count` at a time.
struct ListView {
    int top = 0;

    void Clamp(int count, int rows) {
        top = top > count - rows ? count - rows : top;
        top = top < 0 ? 0 : top;
    }
    /// Scrolls just far enough that row `row` shows.
    void Reveal(int row, int count, int rows) {
        if (row < top) {
            top = row;
        } else if (row >= top + rows) {
            top = row - rows + 1;
        }
        Clamp(count, rows);
    }
    /// The row a move goes to from the shown row `row` when the list has to scroll for it, -1 when
    /// it does not (the move is the screen's grid's). `can(i)`: row i has a button to stand on.
    template <typename Can>
    int Past(int row, Dir dir, int count, int rows, Can&& can) const {
        if (row < top || row >= top + rows || (dir != Dir::Up && dir != Dir::Down)) {
            return -1;
        }
        const int by = dir == Dir::Down ? 1 : -1;
        for (int i = row + by; i >= 0 && i < count; i += by) {
            if (can(i)) {
                return i >= top && i < top + rows ? -1 : i;
            }
        }
        return -1;
    }
};

} // namespace BbMenuFocus
