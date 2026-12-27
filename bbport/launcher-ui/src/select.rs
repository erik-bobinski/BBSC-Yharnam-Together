//! Text to mark with the mouse and to copy, as on a web page: every text that is not on a control.

use gpui::{
    AnyElement, HighlightStyle, Pixels, Point, SharedString, StyledText, TextLayout, canvas, combine_highlights, prelude::*, px,
};
use std::{cell::RefCell, collections::HashMap, ops::Range, rc::Rc};
use unicode_segmentation::UnicodeSegmentation as _;

use crate::{
    theme::{self, fade},
    tree::Id,
};

/// A text: its widget, and which of the widget's texts it is (in a log, the line).
pub type Key = (Id, usize);
/// The region of a question's texts: it is no widget.
pub const QUESTION: Id = Id::MAX;

/// A text as it was drawn last. A mark stays in its REGION: the page, the side column, a dialog, the log.
struct Block {
    region: Id,
    key: Key,
    text: SharedString,
    layout: TextLayout,
}

#[derive(Clone, Copy, Debug, PartialEq)]
struct Spot {
    key: Key,
    at: usize,
}

#[derive(Default)]
struct State {
    /// In reading order.
    blocks: Vec<Block>,
    region: Id,
    /// Where the mark was begun and where it is now.
    mark: Option<(Spot, Spot)>,
    held: bool,
    /// For the frame being drawn: the mark's ends in reading order, and the widgets' places in it.
    ends: Option<(Spot, Spot)>,
    order: HashMap<Id, usize>,
}

#[derive(Clone, Default)]
pub struct Texts(Rc<RefCell<State>>);

impl State {
    fn order(&self) -> HashMap<Id, usize> {
        let mut order = HashMap::new();
        for (at, block) in self.blocks.iter().enumerate().filter(|(_, block)| block.region == self.region) {
            order.entry(block.key.0).or_insert(at);
        }
        order
    }

    /// The mark's ends in reading order; None once one of them is gone. A log draws only the lines in view, so
    /// an end in it needs no line that is drawn.
    fn ends(&self, order: &HashMap<Id, usize>) -> Option<(Spot, Spot)> {
        let (from, to) = self.mark?;
        let place = |spot: Spot| Some((*order.get(&spot.key.0)?, spot.key.1, spot.at));
        Some(if place(from)? <= place(to)? { (from, to) } else { (to, from) })
    }
}

/// How much of TEXT lies between the ENDS; both are in ORDER.
fn part(key: Key, text: &str, (first, last): (Spot, Spot), order: &HashMap<Id, usize>) -> Option<Range<usize>> {
    let place = |key: Key| Some((*order.get(&key.0)?, key.1));
    let here = place(key)?;
    if here < place(first.key)? || here > place(last.key)? {
        return None;
    }
    let start = if key == first.key { text.floor_char_boundary(first.at) } else { 0 };
    let end = if key == last.key { text.floor_char_boundary(last.at) } else { text.len() };
    (start < end).then_some(start..end)
}

/// The place in the text nearest to POSITION.
fn index(block: &Block, position: Point<Pixels>) -> usize {
    let bounds = block.layout.bounds();
    if position.y > bounds.bottom() {
        return block.text.len();
    }
    let (Ok(at) | Err(at)) = block.layout.index_for_position(position);
    block.text.floor_char_boundary(at)
}

impl Texts {
    /// A new frame: what is marked is worked out from the texts as they were drawn last.
    pub fn begin(&self) {
        let mut state = self.0.borrow_mut();
        state.order = if state.mark.is_some() { state.order() } else { HashMap::new() };
        state.ends = state.ends(&state.order);
        if state.ends.is_none() {
            state.mark = None;
        }
        state.blocks.clear();
    }

    /// TEXT with its LOOK and its marked part, and what notes where it was drawn (for the same parent).
    pub fn draw(&self, region: Id, key: Key, text: SharedString, look: Vec<(Range<usize>, HighlightStyle)>) -> [AnyElement; 2] {
        let state = self.0.borrow();
        let marked = state.ends.filter(|_| state.region == region).and_then(|ends| part(key, &text, ends, &state.order));
        let marked = marked.map(|range| {
            let style = HighlightStyle { background_color: Some(fade(theme::LANTERN, 0.42)), ..Default::default() };
            (range, style)
        });
        let styled = StyledText::new(text.clone()).with_highlights(combine_highlights(look, marked).collect::<Vec<_>>());
        let (layout, texts) = (styled.layout().clone(), self.clone());
        let note = canvas(
            move |_, _, _| texts.0.borrow_mut().blocks.push(Block { region, key, text, layout }),
            |_, _, _, _| {},
        );
        [styled.into_any_element(), note.absolute().size_0().into_any_element()]
    }

    /// The mouse went down on the text KEY: a click begins a mark (with SHIFT it moves the end of the one there
    /// is), a second one takes the word, a third the whole text.
    pub fn press(&self, key: Key, position: Point<Pixels>, clicks: usize, shift: bool) {
        let mut state = self.0.borrow_mut();
        let Some(block) = state.blocks.iter().find(|block| block.key == key) else { return };
        let (region, at) = (block.region, index(block, position));
        let (from, to) = match clicks {
            0 | 1 => (at, at),
            2 => block.text.split_word_bound_indices().map(|(start, word)| (start, start + word.len()))
                .find(|(_, end)| at < *end).unwrap_or((at, at)),
            _ => (0, block.text.len()),
        };
        let from = match state.mark {
            Some((from, _)) if shift && clicks <= 1 && state.region == region => from,
            _ => Spot { key, at: from },
        };
        state.region = region;
        state.mark = Some((from, Spot { key, at: to }));
        state.held = true;
    }

    /// The mark now goes to the text nearest to POSITION.
    pub fn reach(&self, position: Point<Pixels>) {
        let mut state = self.0.borrow_mut();
        let away = |from: Pixels, to: Pixels, at: Pixels| (from - at).max(at - to).max(px(0.));
        let near = state.blocks.iter().filter(|block| block.region == state.region).min_by_key(|block| {
            let bounds = block.layout.bounds();
            (away(bounds.top(), bounds.bottom(), position.y), away(bounds.left(), bounds.right(), position.x))
        });
        let Some(to) = near.map(|block| Spot { key: block.key, at: index(block, position) }) else { return };
        if let Some(mark) = &mut state.mark {
            mark.1 = to;
        }
    }

    /// The region the mouse is marking in, while it is held.
    pub fn held(&self) -> Option<Id> {
        let state = self.0.borrow();
        state.held.then_some(state.region)
    }

    pub fn release(&self) {
        let mut state = self.0.borrow_mut();
        state.held = false;
        if state.mark.is_some_and(|(from, to)| from == to) {
            state.mark = None;
        }
    }

    /// Whether there was a mark to take away.
    pub fn clear(&self) -> bool {
        self.0.borrow_mut().mark.take().is_some()
    }

    /// Marks everything where the mouse was last, else in the region with the most text.
    pub fn all(&self, log: impl Fn(Id) -> Option<Vec<SharedString>>) {
        let mut state = self.0.borrow_mut();
        let mut most: HashMap<Id, usize> = HashMap::new();
        for block in &state.blocks {
            *most.entry(block.region).or_default() += block.text.len();
        }
        let Some(region) = Some(state.region).filter(|region| most.contains_key(region))
            .or(most.iter().max_by_key(|(_, count)| **count).map(|(region, _)| *region)) else { return };
        let mut inside = state.blocks.iter().filter(|block| block.region == region);
        let Some(first) = inside.next() else { return };
        let last = inside.next_back().unwrap_or(first);
        let ends = match log(region) {
            Some(lines) => ((region, 0), ((region, lines.len().saturating_sub(1)), lines.last().map_or(0, |line| line.len()))),
            None => (first.key, (last.key, last.text.len())),
        };
        state.region = region;
        state.mark = Some((Spot { key: ends.0, at: 0 }, Spot { key: ends.1.0, at: ends.1.1 }));
    }

    /// What is marked, a line for each text. LOG: the lines of a log, of which only those in view are drawn.
    pub fn marked(&self, log: impl Fn(Id) -> Option<Vec<SharedString>>) -> Option<String> {
        let state = self.0.borrow();
        let order = state.order();
        let ends = state.ends(&order)?;
        let texts: Vec<(Key, SharedString)> = match log(state.region) {
            Some(lines) => lines.into_iter().enumerate().map(|(line, text)| ((state.region, line), text)).collect(),
            None => state.blocks.iter().filter(|block| block.region == state.region).map(|block| (block.key, block.text.clone())).collect(),
        };
        let parts: Vec<&str> = texts.iter().filter_map(|(key, text)| part(*key, text, ends, &order).map(|range| &text[range])).collect();
        (!parts.is_empty()).then(|| parts.join("\n"))
    }
}

#[cfg(all(test, feature = "pictures"))]
mod tests {
    use super::*;
    use gpui::{Context, Render, TestAppContext, Window, div, point, size};

    const PAGE: Id = 1;
    const LOG: Id = 9;

    struct Page(Texts);

    impl Render for Page {
        fn render(&mut self, _: &mut Window, _: &mut Context<Self>) -> impl IntoElement {
            self.0.begin();
            let row = |region, key, text: &'static str| div().h(px(30.)).children(self.0.draw(region, key, text.into(), vec![]));
            div().size_full().flex().flex_col()
                .child(row(PAGE, (2, 0), "The first text."))
                .child(row(PAGE, (3, 0), "Ünd a second"))
                .child(row(LOG, (LOG, 40), "line 40"))
                .child(row(LOG, (LOG, 41), "line 41"))
        }
    }

    fn page(cx: &mut TestAppContext) -> Texts {
        let texts = Texts::default();
        let shown = texts.clone();
        cx.open_window(size(px(600.), px(200.)), move |_, _| Page(shown));
        cx.run_until_parked();
        texts
    }

    fn lines(id: Id) -> Option<Vec<SharedString>> {
        (id == LOG).then(|| (0..100).map(|line| format!("line {line}").into()).collect())
    }

    #[gpui::test]
    fn a_mark_goes_over_the_texts_of_its_region(cx: &mut TestAppContext) {
        let texts = page(cx);
        texts.press((2, 0), point(px(0.), px(5.)), 1, false);
        assert_eq!(texts.held(), Some(PAGE));
        texts.reach(point(px(599.), px(190.))); // the log below is another region
        assert_eq!(texts.marked(lines).as_deref(), Some("The first text.\nÜnd a second"));
        texts.release();
        assert_eq!(texts.held(), None);
        assert!(texts.clear());
        assert_eq!(texts.marked(lines), None);
    }

    #[gpui::test]
    fn clicks_take_a_word_and_a_text(cx: &mut TestAppContext) {
        let texts = page(cx);
        texts.press((3, 0), point(px(1.), px(35.)), 2, false);
        assert_eq!(texts.marked(lines).as_deref(), Some("Ünd"));
        texts.press((3, 0), point(px(1.), px(35.)), 3, false);
        assert_eq!(texts.marked(lines).as_deref(), Some("Ünd a second"));
        texts.press((3, 0), point(px(1.), px(35.)), 1, false);
        texts.release();
        assert_eq!(texts.marked(lines), None, "a plain click marks nothing");
    }

    #[gpui::test]
    fn a_log_is_copied_with_the_lines_that_are_not_drawn(cx: &mut TestAppContext) {
        let texts = page(cx);
        texts.press((LOG, 40), point(px(0.), px(65.)), 1, false);
        texts.0.borrow_mut().mark.as_mut().unwrap().1 = Spot { key: (LOG, 38), at: 5 };
        assert_eq!(texts.marked(lines).as_deref(), Some("38\nline 39"), "backwards, over lines above the view");
        texts.all(lines);
        assert_eq!(texts.marked(lines).unwrap().lines().count(), 100);
    }
}
