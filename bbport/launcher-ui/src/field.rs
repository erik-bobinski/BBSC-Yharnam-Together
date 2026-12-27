//! A one-line text field. The input handling (selection, clipboard, IME) follows GPUI's example `input.rs`
//! (Apache-2.0, Zed Industries); here with a field that scrolls sideways, words, and hidden passwords.

use gpui::{
    App, Bounds, ClipboardItem, Context, CursorStyle, Element, ElementId, ElementInputHandler, Entity,
    EntityInputHandler, EventEmitter, FocusHandle, Focusable, GlobalElementId, KeyBinding, LayoutId, MouseButton,
    MouseDownEvent, MouseMoveEvent, PaintQuad, Pixels, Point, ShapedLine, SharedString, Style, TextRun, UTF16Selection,
    UnderlineStyle, Window, actions, div, fill, point, prelude::*, px, relative, size,
};
use std::ops::Range;
use unicode_segmentation::UnicodeSegmentation;

use crate::theme;

actions!(
    field,
    [
        Backspace, BackspaceWord, Delete, DeleteWord, Left, Right, WordLeft, WordRight, SelectLeft, SelectRight,
        SelectWordLeft, SelectWordRight, SelectAll, Home, End, SelectHome, SelectEnd, Paste, Cut, Copy, Enter,
    ]
);

pub fn bind_keys(cx: &mut App) {
    let on = Some("Field");
    cx.bind_keys([
        KeyBinding::new("backspace", Backspace, on),
        KeyBinding::new("shift-backspace", Backspace, on),
        KeyBinding::new("ctrl-backspace", BackspaceWord, on),
        KeyBinding::new("delete", Delete, on),
        KeyBinding::new("ctrl-delete", DeleteWord, on),
        KeyBinding::new("left", Left, on),
        KeyBinding::new("right", Right, on),
        KeyBinding::new("ctrl-left", WordLeft, on),
        KeyBinding::new("ctrl-right", WordRight, on),
        KeyBinding::new("shift-left", SelectLeft, on),
        KeyBinding::new("shift-right", SelectRight, on),
        KeyBinding::new("ctrl-shift-left", SelectWordLeft, on),
        KeyBinding::new("ctrl-shift-right", SelectWordRight, on),
        KeyBinding::new("home", Home, on),
        KeyBinding::new("end", End, on),
        KeyBinding::new("shift-home", SelectHome, on),
        KeyBinding::new("shift-end", SelectEnd, on),
        KeyBinding::new("ctrl-a", SelectAll, on),
        KeyBinding::new("ctrl-v", Paste, on),
        KeyBinding::new("shift-insert", Paste, on),
        KeyBinding::new("ctrl-c", Copy, on),
        KeyBinding::new("ctrl-insert", Copy, on),
        KeyBinding::new("ctrl-x", Cut, on),
        KeyBinding::new("enter", Enter, on),
    ]);
}

pub enum FieldEvent {
    Changed(String),
    Enter,
}

pub struct Field {
    pub focus: FocusHandle,
    pub content: SharedString,
    pub hint: SharedString,
    pub secret: bool,
    pub read_only: bool,
    /// How many changes were sent, so an answer to an older one is known as such.
    pub count: u64,
    selected: Range<usize>,
    reversed: bool,
    marked: Option<Range<usize>>,
    line: Option<ShapedLine>,
    bounds: Option<Bounds<Pixels>>,
    scroll: Pixels,
    selecting: bool,
}

impl EventEmitter<FieldEvent> for Field {}

impl Field {
    pub fn new(content: &str, cx: &mut Context<Self>) -> Self {
        Self {
            focus: cx.focus_handle().tab_stop(true),
            content: SharedString::from(content.to_owned()),
            hint: SharedString::default(),
            secret: false,
            read_only: false,
            count: 0,
            selected: content.len()..content.len(),
            reversed: false,
            marked: None,
            line: None,
            bounds: None,
            scroll: px(0.),
            selecting: false,
        }
    }

    /// The launcher's own change of the text (a folder picked, a field emptied).
    pub fn set(&mut self, content: &str, cx: &mut Context<Self>) {
        if self.content.as_ref() != content {
            self.content = SharedString::from(content.to_owned());
            self.selected = content.len()..content.len();
            self.marked = None;
            cx.notify();
        }
    }

    fn cursor(&self) -> usize {
        if self.reversed { self.selected.start } else { self.selected.end }
    }

    fn move_to(&mut self, offset: usize, window: &Window, cx: &mut Context<Self>) {
        self.selected = offset..offset;
        self.reversed = false;
        window.notify_text_selection_changed(&self.focus);
        cx.notify();
    }

    fn select_to(&mut self, offset: usize, window: &Window, cx: &mut Context<Self>) {
        if self.reversed {
            self.selected.start = offset;
        } else {
            self.selected.end = offset;
        }
        if self.selected.end < self.selected.start {
            self.reversed = !self.reversed;
            self.selected = self.selected.end..self.selected.start;
        }
        window.notify_text_selection_changed(&self.focus);
        cx.notify();
    }

    fn before(&self, offset: usize) -> usize {
        let mut found = self.content.grapheme_indices(true).rev();
        found.find_map(|(at, _)| (at < offset).then_some(at)).unwrap_or(0)
    }

    fn after(&self, offset: usize) -> usize {
        let mut found = self.content.grapheme_indices(true);
        found.find_map(|(at, _)| (at > offset).then_some(at)).unwrap_or(self.content.len())
    }

    fn word_before(&self, offset: usize) -> usize {
        if self.secret {
            return 0; // where a password's words end is nobody's business
        }
        let mut words = self.content.unicode_word_indices().rev();
        words.find_map(|(at, _)| (at < offset).then_some(at)).unwrap_or(0)
    }

    fn word_after(&self, offset: usize) -> usize {
        if self.secret {
            return self.content.len();
        }
        let mut words = self.content.unicode_word_indices();
        words.find_map(|(at, word)| (at + word.len() > offset).then_some(at + word.len())).unwrap_or(self.content.len())
    }

    /// What is on show: the text, or a dot for each of a password's characters.
    fn shown(&self) -> SharedString {
        if self.secret { "•".repeat(self.content.chars().count()).into() } else { self.content.clone() }
    }

    fn to_shown(&self, offset: usize) -> usize {
        if self.secret { self.content[..offset].chars().count() * "•".len() } else { offset }
    }

    fn from_shown(&self, offset: usize) -> usize {
        if !self.secret {
            return offset;
        }
        let mut starts = self.content.char_indices().skip(offset / "•".len());
        starts.next().map_or(self.content.len(), |(at, _)| at)
    }

    fn at(&self, position: Point<Pixels>) -> usize {
        match (&self.bounds, &self.line) {
            (Some(bounds), Some(line)) if !self.content.is_empty() => {
                self.from_shown(line.closest_index_for_x(position.x - bounds.left() + self.scroll))
            }
            _ => 0,
        }
    }

    fn insert(&mut self, text: &str, window: &mut Window, cx: &mut Context<Self>) {
        self.replace_text_in_range(None, text, window, cx);
    }

    fn delete_to(&mut self, offset: usize, window: &mut Window, cx: &mut Context<Self>) {
        if self.selected.is_empty() {
            self.select_to(offset, window, cx);
        }
        self.insert("", window, cx);
    }

    fn copy(&self, cx: &mut Context<Self>) {
        if !self.selected.is_empty() && !self.secret {
            cx.write_to_clipboard(ClipboardItem::new_string(self.content[self.selected.clone()].to_string()));
        }
    }

    fn on_mouse_down(&mut self, event: &MouseDownEvent, window: &mut Window, cx: &mut Context<Self>) {
        self.selecting = true;
        let at = self.at(event.position);
        match event.click_count {
            2 if !self.secret => {
                self.move_to(self.word_before(at + 1), window, cx);
                self.select_to(self.word_after(at), window, cx);
            }
            2.. => {
                self.move_to(0, window, cx);
                self.select_to(self.content.len(), window, cx);
            }
            _ if event.modifiers.shift => self.select_to(at, window, cx),
            _ => self.move_to(at, window, cx),
        }
    }

    fn on_mouse_move(&mut self, event: &MouseMoveEvent, window: &mut Window, cx: &mut Context<Self>) {
        if self.selecting && event.pressed_button == Some(MouseButton::Left) {
            self.select_to(self.at(event.position), window, cx);
        }
    }

    fn from_utf16(&self, offset: usize) -> usize {
        let mut units = 0;
        for (at, character) in self.content.char_indices() {
            if units >= offset {
                return at;
            }
            units += character.len_utf16();
        }
        self.content.len()
    }

    fn to_utf16(&self, offset: usize) -> usize {
        self.content[..offset].encode_utf16().count()
    }

    fn range_from(&self, range: &Range<usize>) -> Range<usize> {
        self.from_utf16(range.start)..self.from_utf16(range.end)
    }

    fn range_to(&self, range: &Range<usize>) -> Range<usize> {
        self.to_utf16(range.start)..self.to_utf16(range.end)
    }

    /// Puts TEXT in RANGE's place (UTF-16, as Windows counts), or the marked text's, or the selection's.
    fn put(&mut self, range: Option<Range<usize>>, text: &str, cx: &mut Context<Self>) -> Range<usize> {
        let range = range
            .map(|range| self.range_from(&range))
            .or(self.marked.clone())
            .unwrap_or(self.selected.clone());
        self.content = [&self.content[..range.start], text, &self.content[range.end..]].concat().into();
        self.reversed = false;
        self.count += 1;
        cx.emit(FieldEvent::Changed(self.content.to_string()));
        cx.notify();
        range.start..range.start + text.len()
    }
}

impl EntityInputHandler for Field {
    fn text_for_range(
        &mut self,
        range: Range<usize>,
        actual: &mut Option<Range<usize>>,
        _window: &mut Window,
        _cx: &mut Context<Self>,
    ) -> Option<String> {
        let range = self.range_from(&range);
        actual.replace(self.range_to(&range));
        Some(self.content[range].to_string())
    }

    fn selected_text_range(&mut self, _: bool, _: &mut Window, _: &mut Context<Self>) -> Option<UTF16Selection> {
        Some(UTF16Selection { range: self.range_to(&self.selected), reversed: self.reversed })
    }

    fn set_selected_text_range(&mut self, range: Range<usize>, window: &mut Window, cx: &mut Context<Self>) {
        self.selected = self.range_from(&range);
        self.reversed = false;
        window.notify_text_selection_changed(&self.focus);
        cx.notify();
    }

    fn text_length_utf16(&mut self, _: &mut Window, _: &mut Context<Self>) -> Option<usize> {
        Some(self.to_utf16(self.content.len()))
    }

    fn marked_text_range(&self, _: &mut Window, _: &mut Context<Self>) -> Option<Range<usize>> {
        self.marked.as_ref().map(|range| self.range_to(range))
    }

    fn unmark_text(&mut self, window: &mut Window, cx: &mut Context<Self>) {
        self.marked = None;
        window.notify_text_input_changed(&self.focus);
        cx.notify();
    }

    fn replace_text_in_range(
        &mut self,
        range: Option<Range<usize>>,
        text: &str,
        window: &mut Window,
        cx: &mut Context<Self>,
    ) {
        if self.read_only {
            return;
        }
        let put = self.put(range, text, cx);
        self.selected = put.end..put.end;
        self.marked = None;
        window.notify_text_input_changed(&self.focus);
    }

    fn replace_and_mark_text_in_range(
        &mut self,
        range: Option<Range<usize>>,
        text: &str,
        selected: Option<Range<usize>>,
        window: &mut Window,
        cx: &mut Context<Self>,
    ) {
        if self.read_only {
            return;
        }
        let put = self.put(range, text, cx);
        self.marked = (!text.is_empty()).then_some(put.clone());
        let (first, length) = (self.to_utf16(put.start), text.encode_utf16().count());
        self.selected = selected.map_or(put.end..put.end, |chosen| {
            self.range_from(&(first + chosen.start.min(length)..first + chosen.end.min(length)))
        });
        window.notify_text_input_changed(&self.focus);
    }

    fn bounds_for_range(
        &mut self,
        range: Range<usize>,
        bounds: Bounds<Pixels>,
        _window: &mut Window,
        _cx: &mut Context<Self>,
    ) -> Option<Bounds<Pixels>> {
        let line = self.line.as_ref()?;
        let range = self.range_from(&range);
        let x = |offset| bounds.left() + line.x_for_index(self.to_shown(offset)) - self.scroll;
        Some(Bounds::from_corners(point(x(range.start), bounds.top()), point(x(range.end), bounds.bottom())))
    }

    fn character_index_for_point(
        &mut self,
        position: Point<Pixels>,
        _window: &mut Window,
        _cx: &mut Context<Self>,
    ) -> Option<usize> {
        self.bounds?.contains(&position).then(|| self.to_utf16(self.at(position)))
    }
}

impl Focusable for Field {
    fn focus_handle(&self, _: &App) -> FocusHandle {
        self.focus.clone()
    }
}

impl Render for Field {
    fn render(&mut self, _window: &mut Window, cx: &mut Context<Self>) -> impl IntoElement {
        div()
            .key_context("Field")
            .track_focus(&self.focus)
            .cursor(CursorStyle::IBeam)
            .on_action(cx.listener(|field, _: &Backspace, window, cx| field.delete_to(field.before(field.cursor()), window, cx)))
            .on_action(cx.listener(|field, _: &BackspaceWord, window, cx| {
                field.delete_to(field.word_before(field.cursor()), window, cx)
            }))
            .on_action(cx.listener(|field, _: &Delete, window, cx| field.delete_to(field.after(field.cursor()), window, cx)))
            .on_action(cx.listener(|field, _: &DeleteWord, window, cx| {
                field.delete_to(field.word_after(field.cursor()), window, cx)
            }))
            .on_action(cx.listener(|field, _: &Left, window, cx| {
                let to = if field.selected.is_empty() { field.before(field.cursor()) } else { field.selected.start };
                field.move_to(to, window, cx)
            }))
            .on_action(cx.listener(|field, _: &Right, window, cx| {
                let to = if field.selected.is_empty() { field.after(field.cursor()) } else { field.selected.end };
                field.move_to(to, window, cx)
            }))
            .on_action(cx.listener(|field, _: &WordLeft, window, cx| field.move_to(field.word_before(field.cursor()), window, cx)))
            .on_action(cx.listener(|field, _: &WordRight, window, cx| field.move_to(field.word_after(field.cursor()), window, cx)))
            .on_action(cx.listener(|field, _: &SelectLeft, window, cx| field.select_to(field.before(field.cursor()), window, cx)))
            .on_action(cx.listener(|field, _: &SelectRight, window, cx| field.select_to(field.after(field.cursor()), window, cx)))
            .on_action(cx.listener(|field, _: &SelectWordLeft, window, cx| {
                field.select_to(field.word_before(field.cursor()), window, cx)
            }))
            .on_action(cx.listener(|field, _: &SelectWordRight, window, cx| {
                field.select_to(field.word_after(field.cursor()), window, cx)
            }))
            .on_action(cx.listener(|field, _: &Home, window, cx| field.move_to(0, window, cx)))
            .on_action(cx.listener(|field, _: &End, window, cx| field.move_to(field.content.len(), window, cx)))
            .on_action(cx.listener(|field, _: &SelectHome, window, cx| field.select_to(0, window, cx)))
            .on_action(cx.listener(|field, _: &SelectEnd, window, cx| field.select_to(field.content.len(), window, cx)))
            .on_action(cx.listener(|field, _: &SelectAll, window, cx| {
                field.move_to(0, window, cx);
                field.select_to(field.content.len(), window, cx)
            }))
            .on_action(cx.listener(|field, _: &Paste, window, cx| {
                if let Some(text) = cx.read_from_clipboard().and_then(|item| item.text()) {
                    field.insert(text.trim_end_matches(['\r', '\n']).replace(['\r', '\n'], " ").as_str(), window, cx);
                }
            }))
            .on_action(cx.listener(|field, _: &Copy, _, cx| field.copy(cx)))
            .on_action(cx.listener(|field, _: &Cut, window, cx| {
                field.copy(cx);
                if !field.secret && !field.selected.is_empty() {
                    field.insert("", window, cx);
                }
            }))
            .on_action(cx.listener(|_, _: &Enter, _, cx| cx.emit(FieldEvent::Enter)))
            .on_mouse_down(MouseButton::Left, cx.listener(Self::on_mouse_down))
            .on_mouse_up(MouseButton::Left, cx.listener(|field, _, _, _| field.selecting = false))
            .on_mouse_up_out(MouseButton::Left, cx.listener(|field, _, _, _| field.selecting = false))
            .on_mouse_move(cx.listener(Self::on_mouse_move))
            .w_full()
            .h_full()
            .flex()
            .items_center()
            .child(Line { field: cx.entity() })
    }
}

/// The text itself, its selection and its cursor.
struct Line {
    field: Entity<Field>,
}

struct Prepared {
    line: ShapedLine,
    cursor: Option<PaintQuad>,
    selection: Option<PaintQuad>,
    scroll: Pixels,
}

impl Element for Line {
    type RequestLayoutState = ();
    type PrepaintState = Prepared;

    fn id(&self) -> Option<ElementId> {
        None
    }

    fn source_location(&self) -> Option<&'static core::panic::Location<'static>> {
        None
    }

    fn request_layout(
        &mut self,
        _: Option<&GlobalElementId>,
        _: Option<&gpui::InspectorElementId>,
        window: &mut Window,
        cx: &mut App,
    ) -> (LayoutId, ()) {
        let mut style = Style::default();
        style.size.width = relative(1.).into();
        style.size.height = window.line_height().into();
        (window.request_layout(style, [], cx), ())
    }

    fn prepaint(
        &mut self,
        _: Option<&GlobalElementId>,
        _: Option<&gpui::InspectorElementId>,
        bounds: Bounds<Pixels>,
        _: &mut (),
        window: &mut Window,
        cx: &mut App,
    ) -> Prepared {
        let field = self.field.read(cx);
        let style = window.text_style();
        let (text, colour) = if field.content.is_empty() {
            (field.hint.clone(), theme::DIM.into())
        } else {
            (field.shown(), style.color)
        };
        let run = TextRun {
            len: text.len(),
            font: style.font(),
            color: colour,
            background_color: None,
            underline: None,
            strikethrough: None,
        };
        let runs = match field.marked.as_ref().filter(|_| !field.content.is_empty()) {
            Some(marked) => {
                let (first, last) = (field.to_shown(marked.start), field.to_shown(marked.end));
                let line = UnderlineStyle { color: Some(run.color), thickness: px(1.), wavy: false };
                vec![
                    TextRun { len: first, ..run.clone() },
                    TextRun { len: last - first, underline: Some(line), ..run.clone() },
                    TextRun { len: text.len() - last, ..run },
                ]
                .into_iter()
                .filter(|run| run.len > 0)
                .collect()
            }
            None => vec![run],
        };
        let line = window.text_system().shape_line(text, style.font_size.to_pixels(window.rem_size()), &runs, None);
        let x = |offset| if field.content.is_empty() { px(0.) } else { line.x_for_index(field.to_shown(offset)) };
        // The text moves sideways so that the cursor stays in sight.
        let (cursor, room) = (x(field.cursor()), bounds.size.width - px(2.));
        let last = (x(field.content.len()) - room).max(px(0.));
        let scroll = field.scroll.min(cursor).max(cursor - room).min(last).max(px(0.));
        let place = |offset| bounds.left() + x(offset) - scroll;
        let selection = (!field.selected.is_empty()).then(|| {
            fill(
                Bounds::from_corners(
                    point(place(field.selected.start), bounds.top()),
                    point(place(field.selected.end), bounds.bottom()),
                ),
                theme::fade(theme::LANTERN, 0.32),
            )
        });
        let cursor = (selection.is_none() && !field.read_only).then(|| {
            fill(
                Bounds::new(point(place(field.cursor()), bounds.top() + px(1.)), size(px(1.5), bounds.size.height - px(2.))),
                theme::LANTERN,
            )
        });
        Prepared { line, cursor, selection, scroll }
    }

    fn paint(
        &mut self,
        _: Option<&GlobalElementId>,
        _: Option<&gpui::InspectorElementId>,
        bounds: Bounds<Pixels>,
        _: &mut (),
        prepared: &mut Prepared,
        window: &mut Window,
        cx: &mut App,
    ) {
        let focus = self.field.read(cx).focus.clone();
        window.handle_input(&focus, ElementInputHandler::new(bounds, self.field.clone()), cx);
        let mask = gpui::ContentMask { bounds };
        window.with_content_mask(Some(mask), |window| {
            let focused = focus.is_focused(window);
            if let Some(selection) = prepared.selection.take().filter(|_| focused) {
                window.paint_quad(selection);
            }
            let origin = point(bounds.left() - prepared.scroll, bounds.top());
            prepared.line.paint(origin, window.line_height(), gpui::TextAlign::Left, None, window, cx).ok();
            if let Some(cursor) = prepared.cursor.take().filter(|_| focused) {
                window.paint_quad(cursor);
            }
        });
        let (line, scroll) = (prepared.line.clone(), prepared.scroll);
        self.field.update(cx, |field, _| {
            field.line = Some(line);
            field.bounds = Some(bounds);
            field.scroll = scroll;
        });
    }
}
