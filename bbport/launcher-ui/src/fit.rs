//! How the launcher gives way in a small window. From FULL on nothing changes; below it the side column, the
//! margins and PLAY shrink with the window, and what no longer fits beside something goes under it.

use gpui::{Pixels, Size, px, size};

use crate::view::CAPTION;

/// The size the layout was made for.
const FULL: (f32, f32) = (1040., 640.);
/// The smallest a window can be made.
const SMALLEST: (f32, f32) = (720., 540.);
/// The side column's width in a window of the full size.
const SIDE: f32 = 300.;
/// Less room than this for a page (the window without the side column), and each of these gives way.
const TABLE: f32 = FULL.0 - SIDE;
const FORM: f32 = 640.;
const PAIR: f32 = 560.;

pub fn smallest() -> Size<Pixels> {
    size(px(SMALLEST.0), px(SMALLEST.1))
}

#[derive(Clone, Copy)]
pub struct Fit {
    width: f32,
    height: f32,
    /// What is drawn covers the whole window: the side column takes nothing from it.
    over_all: bool,
}

impl Default for Fit {
    fn default() -> Self {
        Self { width: FULL.0, height: FULL.1, over_all: false }
    }
}

impl Fit {
    pub fn new(window: Size<Pixels>) -> Self {
        Self { width: window.width.into(), height: window.height.into(), over_all: false }
    }

    pub fn over_all(self) -> Self {
        Self { over_all: true, ..self }
    }

    /// From SMALL in the narrowest window to FULL in one of the full width.
    pub fn wide(&self, small: f32, full: f32) -> f32 {
        small + (full - small) * ((self.width - SMALLEST.0) / (FULL.0 - SMALLEST.0)).clamp(0., 1.)
    }

    /// The same by the window's height.
    pub fn tall(&self, small: f32, full: f32) -> f32 {
        small + (full - small) * ((self.height - SMALLEST.1) / (FULL.1 - SMALLEST.1)).clamp(0., 1.)
    }

    /// A margin at the sides: the wide ones shrink, the gaps between controls stay.
    pub fn margin(&self, margin: f32) -> f32 {
        if margin < 16. { margin } else { (margin * self.wide(0.5, 1.)).round() }
    }

    /// A margin above or below something, the same way; the one under the window's own buttons stays.
    pub fn gap(&self, gap: f32) -> f32 {
        if gap < 14. || gap == CAPTION { gap } else { (gap * self.tall(0.6, 1.)).round() }
    }

    pub fn side(&self) -> f32 {
        self.wide(204., SIDE).round()
    }

    fn room(&self) -> f32 {
        if self.over_all { self.width } else { self.width - self.side() }
    }

    /// A form's names go above their controls.
    pub fn stacks_forms(&self) -> bool {
        self.room() < FORM
    }

    /// Two equal columns go under each other.
    pub fn stacks_pairs(&self) -> bool {
        self.room() < PAIR
    }

    /// The rows of a table, and of the bar at the bottom, may take a second line.
    pub fn wraps(&self) -> bool {
        self.room() < TABLE
    }

    pub fn low(&self) -> bool {
        self.height < FULL.1
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn fit(width: f32, height: f32) -> Fit {
        Fit::new(size(px(width), px(height)))
    }

    #[test]
    fn the_full_size_and_more_change_nothing() {
        for fit in [fit(1040., 640.), fit(1240., 820.), fit(3840., 2160.)] {
            assert_eq!((fit.side(), fit.margin(32.), fit.gap(20.), fit.wide(1., 2.)), (300., 32., 20., 2.));
            assert!(!fit.stacks_forms() && !fit.stacks_pairs() && !fit.wraps() && !fit.low());
        }
    }

    #[test]
    fn the_smallest_window_gives_way_everywhere() {
        let fit = Fit::new(smallest());
        assert_eq!((fit.side(), fit.margin(32.), fit.margin(8.)), (204., 16., 8.));
        assert_eq!((fit.gap(20.), fit.gap(CAPTION)), (12., CAPTION));
        assert!(fit.stacks_forms() && fit.stacks_pairs() && fit.wraps() && fit.low());
        // The co-op settings lie over the side column and have its room too.
        assert!(!fit.over_all().stacks_forms() && !fit.over_all().stacks_pairs());
    }

    #[test]
    fn a_page_never_gets_less_room_from_a_wider_window() {
        let rooms: Vec<f32> = (720..=1240).map(|width| fit(width as f32, 640.).room()).collect();
        assert!(rooms.windows(2).all(|pair| pair[0] <= pair[1]));
    }
}
