// SPDX-License-Identifier: GPL-2.0-or-later
// bbport co-op: the focus on our button screens follows their grid (bbport_menu_focus.h). Kaniel
// 2026-10-29, the team screen: Up went to the button on the left, Left from a row's first button to
// the row above, and the mouse lost to the old focus when it pointed at a button drawn before it.
#include <cassert>
#include <cstdio>
#include <vector>
#include "gpu/shim/bbport_menu_focus.h"

using namespace BbMenuFocus;

namespace {

/// The team screen at 1080p as in Kaniel's picture (2026-10-29), in the order it draws them:
/// the lists' buttons, the two over the row, then the row.
enum : int { Friends, ByName, NewCode, Join, Invaders, Leave, Begin, World, Deaths };
const std::vector<Item> Picture{
    {521, 479, 707, 517}, {723, 479, 963, 517}, {1580, 479, 1821, 517}, // Friends, by name, new code
    {365, 794, 649, 851}, {836, 794, 1120, 851},                        // Join, Invaders
    {365, 869, 649, 926}, {679, 869, 963, 926}, {992, 869, 1277, 926}, {1306, 869, 1591, 926},
};

void UpAndDownChangeRows() {
    // Up from Begin: the button over it (Invaders), not Leave on its left.
    assert(Step(Picture, Begin, Dir::Up) == Invaders);
    assert(Step(Picture, Leave, Dir::Up) == Join);
    assert(Step(Picture, Deaths, Dir::Up) == Invaders); // the nearest over the row's right end
    // Invaders sits over the gap between Begin and the world: one of the two under it.
    assert(Step(Picture, Invaders, Dir::Down) == Begin || Step(Picture, Invaders, Dir::Down) == World);
    assert(Step(Picture, Join, Dir::Down) == Leave);
    // From the lists' buttons down to the buttons over the row, and on up from there.
    assert(Step(Picture, ByName, Dir::Down) == Invaders);
    assert(Step(Picture, Join, Dir::Up) == Friends);
    // Past the bottom round to the top, past the top round to the bottom.
    assert(Step(Picture, Begin, Dir::Down) == ByName);
    assert(Step(Picture, Friends, Dir::Up) == Leave);
}

void LeftAndRightStayInTheRow() {
    assert(Step(Picture, Begin, Dir::Left) == Leave);
    assert(Step(Picture, Begin, Dir::Right) == World);
    // From the row's first button Left goes round to its last, not to the row above.
    assert(Step(Picture, Leave, Dir::Left) == Deaths);
    assert(Step(Picture, Deaths, Dir::Right) == Leave);
    assert(Step(Picture, Join, Dir::Right) == Invaders);
    assert(Step(Picture, Invaders, Dir::Right) == Join);
    assert(Step(Picture, NewCode, Dir::Left) == ByName);
}

void ButtonsThatCannotBePressedArePassedOver() {
    std::vector<Item> items = Picture;
    items[Begin].enabled = false; // a member's Begin: only the leader begins
    assert(Step(items, Leave, Dir::Right) == World);
    assert(Step(items, Invaders, Dir::Down) == World); // the one under it that can be pressed
    assert(Step(items, Leave, Dir::Next) == World);
    // A button alone in its row stays where it is.
    const std::vector<Item> one{{0, 0, 100, 40}};
    assert(Step(one, 0, Dir::Left) == 0 && Step(one, 0, Dir::Up) == 0);
    assert(Step(one, -1, Dir::Down) == 0);
    assert(Step({}, 0, Dir::Down) == -1);
}

void TheMouseWinsWhereverItsButtonIsDrawn() {
    // The focus on Begin, the mouse moved onto Friends (drawn before it): Friends.
    assert(Settle(Picture, Begin, Friends, Dir::None) == Friends);
    assert(Settle(Picture, Friends, Deaths, Dir::None) == Deaths);
    assert(Settle(Picture, Begin, -1, Dir::None) == Begin);
    assert(Settle(Picture, Begin, -1, Dir::Up) == Invaders);
}

/// The new team screen (2026-10-29): the settings button in the top right corner, the lists'
/// buttons, a remove button on a card, the row of three.
void TheNewScreen() {
    enum : int { Settings, Remove, Friends2, ByName2, NewCode2, Leave2, Begin2, World2 };
    const std::vector<Item> items{
        {1716, 26, 1776, 86},                                                      // settings
        {700, 360, 870, 398},                                                      // remove (card 2)
        {521, 479, 707, 517},  {723, 479, 963, 517},  {1580, 479, 1821, 517},       // lists
        {528, 869, 812, 926},  {836, 869, 1120, 926}, {1144, 869, 1428, 926},      // the row
    };
    assert(Step(items, Begin2, Dir::Up) == ByName2);
    assert(Step(items, World2, Dir::Up) == NewCode2);
    assert(Step(items, NewCode2, Dir::Up) == Remove);
    assert(Step(items, Remove, Dir::Up) == Settings);
    assert(Step(items, Settings, Dir::Down) == Remove);
    assert(Step(items, Settings, Dir::Up) == World2); // round to the bottom row, nearest under it
    assert(Step(items, Leave2, Dir::Left) == World2);
}

/// The team screen in no team with an invitation waiting, and the friends page as it opens over it:
/// the focus is by what a button does and where it stood, not by its number in the order.
void AButtonThatWentLeavesTheFocusNearby() {
    enum : int { Box, Add, Invite, Join, Decline, Create, Begin3, World3 };
    std::vector<Item> items{
        {194, 588, 952, 612},                                                       // the search box
        {702, 625, 812, 661, false}, {820, 625, 946, 661},                          // a hunter online
        {1456, 582, 1586, 618}, {1594, 582, 1724, 618},                             // an invitation
        {547, 881, 805, 935}, {831, 881, 1089, 935}, {1115, 881, 1373, 935},        // the row
    };
    // Add went out once it was pressed: the button beside it, not the box over it.
    assert(Nearest(items, items[Add]) == Invite);
    // Leave the team became Create a team in the same place.
    assert(Nearest(items, {547, 881, 805, 935}) == Create);
    // An invitation's row answered and gone: the row's other neighbour, else the nearest under it.
    assert(Nearest(items, items[Join]) == Join);
    // Never on a button that takes something away while there is another: a second press meant for the
    // one that went would decline. With nothing else left it is that one.
    items[Decline].harm = true;
    assert(Nearest(items, items[Decline]) == Join);
    std::vector<Item> only = items;
    for (Item& item : only) {
        item.enabled = item.harm;
    }
    assert(Nearest(only, items[Create]) == Decline);
    items.erase(items.begin() + Join, items.begin() + Decline + 1);
    const int near = Nearest(items, {1594, 582, 1724, 618});
    assert(near >= 0 && items[static_cast<size_t>(near)].enabled);
    for (Item& item : items) {
        item.enabled = false;
    }
    assert(Nearest(items, items[Add]) == -1 && Nearest({}, {}) == -1);
}

/// The lists side by side: the hunters online start lower than the invitations (the search box is over
/// them), so their rows are not level.
void SidewaysGoesToTheListBeside() {
    enum : int { Box, Add1, Invite1, Add2, Invite2, Join, Decline, Create, Begin4 };
    std::vector<Item> items{
        {194, 582, 952, 618, true, 1},
        {702, 625, 812, 661, true, 1},   {820, 625, 946, 661, true, 1},
        {702, 709, 812, 745, true, 1},   {820, 709, 946, 745, true, 1},
        {1456, 582, 1586, 618, true, 2}, {1594, 582, 1724, 618, true, 2},
        {547, 881, 805, 935},            {831, 881, 1089, 935},
    };
    assert(Step(items, Invite1, Dir::Right) == Join);
    assert(Step(items, Invite2, Dir::Right) == Join);
    assert(Step(items, Box, Dir::Right) == Join); // level: as ever
    assert(Step(items, Add1, Dir::Right) == Invite1);
    assert(Step(items, Join, Dir::Left) == Box);
    assert(Step(items, Decline, Dir::Left) == Join);
    // The outer ends go round their own row, the buttons under the lists stay in theirs.
    assert(Step(items, Decline, Dir::Right) == Box);
    assert(Step(items, Add2, Dir::Left) == Invite2);
    assert(Step(items, Begin4, Dir::Right) == Create);
    items[Join].enabled = items[Decline].enabled = false;
    assert(Step(items, Invite1, Dir::Right) == Add1);
}

void AHeldDirectionGoesSteadilyAndStopsAtTheEnd() {
    Repeat repeat;
    int moves = 0, rounds = 0;
    // Held for two seconds at 60 frames a second: one move at once, then a rest, then ten a second as
    // the game's own lists (ImGui's repeat made it twenty).
    for (int frame = 0; frame < 120; ++frame) {
        const Repeat::Move move = repeat.Tick(Dir::Down, 100.0 + frame / 60.0);
        moves += move.dir == Dir::Down;
        rounds += move.dir == Dir::Down && !move.held;
    }
    assert(rounds == 1);
    assert(moves >= 16 && moves <= 19);
    assert(repeat.Tick(Dir::None, 102.1).dir == Dir::None);
    // Tapped fast: every tap counts.
    assert(repeat.Tick(Dir::Down, 102.2).dir == Dir::Down);
    assert(repeat.Tick(Dir::None, 102.25).dir == Dir::None);
    const Repeat::Move tap = repeat.Tick(Dir::Down, 102.3);
    assert(tap.dir == Dir::Down && !tap.held);
    // Another page opened under it: nothing until it is let go.
    repeat.Swallow();
    assert(repeat.Tick(Dir::Down, 110.0).dir == Dir::None);
    assert(repeat.Tick(Dir::Right, 111.0).dir == Dir::None);
    assert(repeat.Tick(Dir::None, 111.1).dir == Dir::None);
    assert(repeat.Tick(Dir::Down, 111.2).dir == Dir::Down);
    // Held at the row's or the screen's end it stays there; pressed, it goes round.
    assert(Step(Picture, Deaths, Dir::Right, false) == Deaths);
    assert(Step(Picture, Begin, Dir::Down, false) == Begin);
    assert(Step(Picture, Friends, Dir::Up, false) == Friends);
    assert(Step(Picture, Leave, Dir::Right, false) == Begin);
    assert(Settle(Picture, Deaths, -1, Dir::Right, false) == Deaths);
}

void TheStickIsTheDpad() {
    assert(StickDir(0.0f, 0.0f, Dir::None) == Dir::None);
    assert(StickDir(0.3f, -0.2f, Dir::None) == Dir::None); // a stick that does not rest in the middle
    assert(StickDir(0.0f, 0.8f, Dir::None) == Dir::Down);
    assert(StickDir(-0.9f, 0.4f, Dir::None) == Dir::Left); // the longer way
    // Around the edge it holds: no second press from a trembling thumb.
    assert(StickDir(0.0f, 0.45f, Dir::Down) == Dir::Down);
    assert(StickDir(0.0f, 0.45f, Dir::None) == Dir::None);
    assert(StickDir(0.0f, 0.3f, Dir::Down) == Dir::None);
}

void ALongListScrollsWithTheFocus() {
    ListView view;
    const auto all = [](int) { return true; };
    // Four of ten rows show: Down inside them is the screen's own move, past the last one a scroll.
    assert(view.Past(1, Dir::Down, 10, 4, all) == -1);
    assert(view.Past(3, Dir::Down, 10, 4, all) == 4);
    view.Reveal(4, 10, 4);
    assert(view.top == 1);
    assert(view.Past(1, Dir::Up, 10, 4, all) == 0);
    assert(view.Past(2, Dir::Left, 10, 4, all) == -1);
    // The list's ends hand the move to the screen (the buttons over and under the list).
    view.Reveal(9, 10, 4);
    assert(view.top == 6 && view.Past(9, Dir::Down, 10, 4, all) == -1);
    view.Reveal(0, 10, 4);
    assert(view.top == 0 && view.Past(0, Dir::Up, 10, 4, all) == -1);
    // Rows with nothing to press (hunters in other teams) are passed over.
    assert(view.Past(3, Dir::Down, 10, 4, [](int i) { return i == 7; }) == 7);
    assert(view.Past(3, Dir::Down, 10, 4, [](int i) { return i < 4; }) == -1);
    // Rows that went: the list never stands past its end.
    view.top = 6;
    view.Clamp(5, 4);
    assert(view.top == 1);
    view.Clamp(3, 4);
    assert(view.top == 0);
    // The focus is in another list, or on a row that does not show.
    assert(view.Past(-1, Dir::Down, 10, 4, all) == -1 && view.Past(8, Dir::Down, 10, 4, all) == -1);
}

void AJumpGoesFromPartToPart() {
    // The team's page: the cog, a row of buttons, the hunters (a search box over them) beside the invitations,
    // and the three buttons under both. Before, there was a press for every hunter between the last two.
    const std::vector<Item> items{
        {900, 0, 950, 40},                          // 0: the cog
        {200, 100, 300, 130},                       // 1: Friends
        {310, 100, 450, 130},                       // 2: Invite by name
        {800, 100, 950, 130},                       // 3: Join by code
        {0, 150, 450, 180, true, 1, false, true},   // 4: the search box
        {300, 190, 370, 220, false, 1},             // 5: a row that cannot be pressed
        {380, 190, 450, 220, false, 1},             // 6
        {300, 230, 370, 260, true, 1},              // 7: the first hunter to press
        {380, 230, 450, 260, true, 1},              // 8
        {300, 310, 370, 340, true, 1},              // 9: the last that shows
        {380, 310, 450, 340, true, 1},              // 10
        {700, 150, 800, 180, true, 2},              // 11: an invitation
        {810, 150, 950, 180, true, 2, true},        // 12
        {100, 400, 280, 450},                       // 13: Create a team
        {350, 400, 600, 450},                       // 14: Begin
        {650, 400, 900, 450},                       // 15: the world
    };
    // From anywhere in the list one press to the buttons under it, and one back to its first hunter.
    assert(Jump(items, 7, Dir::Down) == 14 && Jump(items, 10, Dir::Down) == 14);
    assert(Jump(items, 14, Dir::Up) == 8);
    assert(Jump(items, 15, Dir::Up) == 11); // under the invitations: to them
    assert(Jump(items, 11, Dir::Down) == 15);
    assert(Jump(items, 10, Dir::Up) == 2 && Jump(items, 2, Dir::Down) == 8);
    assert(Jump(items, 4, Dir::Up) == 1 || Jump(items, 4, Dir::Up) == 2);
    assert(Jump(items, 1, Dir::Up) == 0);
    // Round the ends, as the d-pad goes.
    assert(Jump(items, 14, Dir::Down) == 0 && Jump(items, 0, Dir::Up) == 15);
    // A list with nothing but its box: the box. Nothing else on the page: it stays.
    const std::vector<Item> empty{{0, 0, 100, 30, true, 1, false, true}, {0, 100, 100, 130}};
    assert(Jump(empty, 1, Dir::Up) == 0 && Jump(empty, 0, Dir::Down) == 1);
    assert(Jump(std::vector<Item>{{0, 0, 10, 10}}, 0, Dir::Down) == 0);
}

void ValuesGoRoundBothWays() {
    static_assert(Cycle(0, 3, 1) == 1 && Cycle(2, 3, 1) == 0);
    static_assert(Cycle(0, 3, -1) == 2 && Cycle(1, 3, -1) == 0);
    static_assert(Cycle(0, 6, -1) == 5);
}

} // namespace

int main() {
    UpAndDownChangeRows();
    LeftAndRightStayInTheRow();
    ButtonsThatCannotBePressedArePassedOver();
    TheMouseWinsWhereverItsButtonIsDrawn();
    TheNewScreen();
    AButtonThatWentLeavesTheFocusNearby();
    SidewaysGoesToTheListBeside();
    AHeldDirectionGoesSteadilyAndStopsAtTheEnd();
    TheStickIsTheDpad();
    ALongListScrollsWithTheFocus();
    AJumpGoesFromPartToPart();
    ValuesGoRoundBothWays();
    std::puts("Menu focus: PASS (rows, columns, round the ends, passed-over buttons, mouse first, held "
              "directions, the stick, long lists, buttons that went)");
}
