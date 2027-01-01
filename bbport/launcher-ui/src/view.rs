//! Draws the launcher's widgets (tree.rs) and sends back what the player does with them.

use gpui::{
    Animation, AnimationExt as _, AnyElement, App, Bounds, BoxShadow, ClickEvent, ClipboardItem, Context, Div, Entity,
    FocusHandle, FontWeight, HighlightStyle, Hsla, Image, ImageFormat, KeyDownEvent, MouseButton, MouseDownEvent, MouseMoveEvent,
    MouseUpEvent, ObjectFit, PathPromptOptions, Pixels, Point, SharedString, Stateful, StyledText, TimedTransformation, Transformation, UniformListScrollHandle, Window, anchored,
    canvas, deferred, div, ease_out_quint, img, linear_color_stop, linear_gradient, percentage, point, prelude::*, px, svg,
    uniform_list,
};
use serde_json::json;
use std::{
    cell::{Cell, RefCell},
    collections::HashMap,
    ops::Range,
    rc::Rc,
    sync::Arc,
    time::{Duration, Instant},
};

use crate::{
    field::{Field, FieldEvent},
    link::Link,
    fit::Fit,
    night::Stage,
    scroll::{Scroller, glide, scroller},
    select::{Key, QUESTION, Texts},
    theme::{self, colour, fade, text_style, veil},
    tree::{Id, Message, Node, Nodes, Order, Place, Props, Spot, Value},
};

/// The height of the strip the window is dragged by, with its buttons.
pub const CAPTION: f32 = 34.;

struct Question {
    id: u64,
    look: String,
    title: SharedString,
    text: SharedString,
    buttons: Vec<SharedString>,
    focus: FocusHandle,
    scroll: Scroller,
}

struct LogText {
    lines: Rc<RefCell<Vec<SharedString>>>,
    scroll: UniformListScrollHandle,
    wheel: Scroller,
}

pub struct Launcher {
    link: Link,
    stage: Stage,
    nodes: Nodes,
    fields: HashMap<Id, Entity<Field>>,
    focus: HashMap<Id, FocusHandle>,
    scrolls: HashMap<Id, Scroller>,
    logs: HashMap<Id, LogText>,
    /// Where the dropdowns, PLAY and (for pictures) everything clickable were drawn last.
    places: Rc<RefCell<HashMap<Id, Bounds<Pixels>>>>,
    /// The open dropdown and the choice the keyboard is on.
    open: Option<(Id, usize)>,
    open_scroll: Scroller,
    /// When a switch was last flipped: only then its knob slides.
    flipped: HashMap<Id, Instant>,
    /// What a slider being dragged sends, and how many it sent.
    slides: HashMap<Id, (f32, u64)>,
    dragging: Option<Id>,
    questions: Vec<Question>,
    capture: bool,
    animate: bool,
    focused_field: Option<Id>,
    /// The launcher as a whole: it has the keyboard while nothing in it does (Tab, Escape, Ctrl+C).
    keys: FocusHandle,
    texts: Texts,
    /// While drawing: the region of the texts (select.rs); None on a control, whose text cannot be marked.
    region: Cell<Option<Id>>,
    /// While drawing: the room there is, for the page or over the whole window (fit.rs).
    fit: Cell<Fit>,
    /// The page follows a mark that is pulled over its edge: when it last moved.
    pulled: Option<Instant>,
    banner: Arc<Image>,
    emblem: Arc<Image>,
}

#[cfg(feature = "pictures")]
fn film(mut file: std::fs::File, frames: u32, start: Instant, window: &mut Window) {
    use std::io::Write as _;
    window.on_next_frame(move |window, cx| {
        match window.render_to_image() {
            Ok(picture) => drop(file.write_all(picture.as_raw())),
            Err(error) => return eprintln!("no film: {error:#}"),
        }
        if frames > 1 {
            window.refresh();
            film(file, frames - 1, start, window);
        } else {
            eprintln!("film ended after {:.2} s, {:?}", start.elapsed().as_secs_f32(), window.viewport_size());
        }
        let _ = cx;
    });
}

fn styled<E: Styled>(element: E, name: &str) -> E {
    let style = text_style(name);
    let element = if style.family == theme::SERIF { element.font_features(theme::level_digits()) } else { element };
    element.font_family(style.family).text_size(px(style.size)).line_height(px(style.line)).font_weight(FontWeight(style.weight))
}

fn icon(name: &str, size: f32, colour: impl Into<Hsla>) -> gpui::Svg {
    svg().data(&theme::icon(name)).size(px(size)).flex_none().text_color(colour)
}

fn turning(size: f32, colour: impl Into<Hsla>) -> gpui::Svg {
    icon("ring", size, colour).with_timed_transformation(TimedTransformation::rotation(
        Duration::from_millis(900),
        Transformation::rotate(percentage(0.)),
    ))
}

pub fn shadow(colour: Hsla, y: f32, blur: f32) -> BoxShadow {
    BoxShadow { color: colour, offset: point(px(0.), px(y)), blur_radius: px(blur), spread_radius: px(0.), inset: false }
}

/// The note over a control the pointer rests on.
struct Tip(SharedString);

impl Render for Tip {
    fn render(&mut self, _: &mut Window, _: &mut Context<Self>) -> impl IntoElement {
        styled(div(), "small")
            .max_w(px(360.))
            .m(px(6.))
            .px(px(12.))
            .py(px(8.))
            .rounded(px(8.))
            .bg(theme::CARD_HIGH)
            .border_1()
            .border_color(veil(0.14))
            .shadow(vec![shadow(fade(theme::INK, 0.6), 6., 18.)])
            .text_color(theme::TEXT)
            .child(self.0.clone())
    }
}

fn tip<E: StatefulInteractiveElement>(element: E, text: &SharedString) -> E {
    if text.is_empty() {
        return element;
    }
    let text = text.clone();
    element.tooltip(move |_, cx| cx.new(|_| Tip(text.clone())).into())
}

impl Launcher {
    pub fn new(link: Link, stage: Stage, window: &mut Window, cx: &mut Context<Self>) -> Self {
        let keys = cx.focus_handle();
        window.focus(&keys, cx);
        cx.on_focus_lost(window, |this, window, cx| window.focus(&this.keys.clone(), cx)).detach();
        let picture = |format, bytes: &[u8]| Arc::new(Image::from_bytes(format, bytes.to_vec()));
        Self {
            link,
            stage,
            nodes: Nodes::new(),
            fields: HashMap::new(),
            focus: HashMap::new(),
            scrolls: HashMap::new(),
            logs: HashMap::new(),
            places: Rc::default(),
            open: None,
            open_scroll: Scroller::default(),
            flipped: HashMap::new(),
            slides: HashMap::new(),
            dragging: None,
            questions: Vec::new(),
            capture: false,
            animate: true,
            focused_field: None,
            keys,
            texts: Texts::default(),
            region: Cell::new(Some(0)),
            fit: Cell::default(),
            pulled: None,
            banner: picture(ImageFormat::Jpeg, include_bytes!("../../launcher/art/home-banner.jpg")),
            emblem: picture(ImageFormat::Png, include_bytes!("../../launcher/bloodborne.png")),
        }
    }

    // ---- messages --------------------------------------------------------------------------------

    pub fn apply(&mut self, message: Message, window: &mut Window, cx: &mut Context<Self>) {
        for id in message.gone {
            self.nodes.remove(&id);
            self.fields.remove(&id);
            self.focus.remove(&id);
            self.scrolls.remove(&id);
            self.logs.remove(&id);
            self.flipped.remove(&id);
            self.places.borrow_mut().remove(&id);
            if self.open.is_some_and(|(open, _)| open == id) {
                self.open = None;
            }
        }
        for node in message.widgets {
            self.take(node, cx);
        }
        for order in message.orders {
            self.obey(order, window, cx);
        }
        cx.notify();
    }

    fn take(&mut self, node: Node, cx: &mut Context<Self>) {
        let (id, props) = (node.id, &node.props);
        match node.kind.as_str() {
            "entry" => {
                let field = self.fields.entry(id).or_insert_with(|| {
                    let field = cx.new(|cx| Field::new(props.v.text(), cx));
                    let sent = field.clone();
                    cx.subscribe(&field, move |this, _, event, cx| match event {
                        FieldEvent::Changed(text) => {
                            let count = sent.read(cx).count;
                            this.link.send(json!({"ev": "value", "id": id, "v": text, "n": count}));
                        }
                        FieldEvent::Enter => this.link.send(json!({"ev": "key", "id": id, "key": "Return"})),
                    })
                    .detach();
                    field
                });
                field.update(cx, |field, cx| {
                    field.secret = !props.secret.is_empty();
                    field.read_only = props.state == "readonly";
                    field.hint = props.hint.clone();
                    if props.n >= field.count {
                        field.set(props.v.text(), cx);
                    }
                    cx.notify();
                });
            }
            "log" => {
                let log = self.logs.entry(id).or_insert_with(|| {
                    let scroll = UniformListScrollHandle::new();
                    let wheel = Scroller::of(scroll.0.borrow().base_handle.clone());
                    LogText { lines: Rc::new(RefCell::new(vec![SharedString::default()])), scroll, wheel }
                });
                let follows = props.clear || log.scroll.is_scrolled_to_end().unwrap_or(true);
                let mut lines = log.lines.borrow_mut();
                if props.clear {
                    *lines = vec![SharedString::default()];
                }
                let mut added = node.add.split('\n');
                if let (Some(first), Some(last)) = (added.next(), lines.last_mut()) {
                    *last = format!("{last}{first}").into();
                }
                lines.extend(added.map(|line| SharedString::from(line.trim_end_matches('\r').to_owned())));
                let extra = lines.len().saturating_sub(20_000);
                lines.drain(..extra);
                let last = lines.len() - 1;
                if follows && !node.add.is_empty() {
                    log.wheel.rest();
                    log.scroll.scroll_to_item(last, gpui::ScrollStrategy::Bottom);
                }
            }
            "button" | "play" | "switch" | "combo" | "slider" | "list" => {
                self.focus.entry(id).or_insert_with(|| cx.focus_handle().tab_stop(true));
                if let Some(old) = self.nodes.get(&id).filter(|old| node.kind == "switch" && old.props.on != props.on) {
                    self.flipped.insert(old.id, Instant::now());
                }
                if node.kind == "play" && props.off {
                    self.stage.calling.set(false);
                }
                if node.kind == "list" {
                    self.scrolls.entry(id).or_default();
                }
            }
            "scroll" => {
                self.scrolls.entry(id).or_default();
            }
            _ if props.look == "cover" => {
                self.scrolls.entry(id).or_default();
            }
            _ => {}
        }
        self.nodes.insert(id, node);
    }

    fn obey(&mut self, order: Order, window: &mut Window, cx: &mut Context<Self>) {
        match order {
            Order::Title { text } => window.set_window_title(&text),
            Order::Animate { on } => {
                self.animate = on;
                self.stage.animate.set(on);
                window.refresh();
            }
            Order::Focus { id } => {
                if let Some(focus) = self.focus.get(&id).cloned().or(self.fields.get(&id).map(|field| field.read(cx).focus.clone())) {
                    window.focus(&focus, cx);
                }
            }
            Order::Copy { text } => cx.write_to_clipboard(ClipboardItem::new_string(text)),
            Order::Capture { on } => {
                self.capture = on;
                if on {
                    window.blur(cx);
                }
            }
            Order::Message { id, look, title, text, buttons } => {
                let focus = cx.focus_handle();
                window.focus(&focus, cx);
                self.stage.calling.set(false); // PLAY is behind the question now
                self.questions.push(Question {
                    id,
                    look,
                    title: title.into(),
                    text: text.into(),
                    buttons: buttons.into_iter().map(SharedString::from).collect(),
                    focus,
                    scroll: Scroller::default(),
                });
            }
            Order::Folder { id, title } => self.ask_path(id, title, true, cx),
            Order::Files { id, title } => self.ask_path(id, title, false, cx),
            Order::Quit => cx.quit(),
            #[cfg(feature = "pictures")]
            Order::Shot { path } => window.on_next_frame(move |window, _| {
                window.on_next_frame(move |window, _| match window.render_to_image() {
                    Ok(picture) => drop(picture.save(&path)),
                    Err(error) => eprintln!("no picture: {error:#}"),
                });
            }),
            #[cfg(feature = "pictures")]
            Order::Hover { id } => self.point_at(id, false, window, cx),
            #[cfg(feature = "pictures")]
            Order::Click { id } => self.point_at(id, true, window, cx),
            #[cfg(feature = "pictures")]
            Order::Wheel { id, lines } => {
                self.point_at(id, false, window, cx);
                let position = self.places.borrow().get(&id).map_or(window.mouse_position(), |bounds| bounds.center());
                window.on_next_frame(move |window, cx| {
                    let delta = gpui::ScrollDelta::Lines(point(0., lines));
                    let event = gpui::ScrollEvent { position, delta, ..Default::default() };
                    window.dispatch_event(gpui::PlatformInput::Scroll(event), cx);
                });
            }
            #[cfg(feature = "pictures")]
            Order::Keys { keys } => window.on_next_frame(move |window, cx| {
                for key in keys.leak().split(' ') {
                    match gpui::Keystroke::parse(key) {
                        Ok(mut stroke) => {
                            stroke.key_char = (stroke.key.chars().count() == 1).then(|| stroke.key.clone());
                            window.dispatch_keystroke(stroke.clone(), cx);
                            window.dispatch_event(gpui::PlatformInput::KeyUp(gpui::KeyUpEvent { keystroke: stroke }), cx);
                        }
                        Err(error) => eprintln!("{key}: {error}"),
                    }
                }
            }),
            #[cfg(feature = "pictures")]
            Order::Film { path, frames } => match std::fs::File::create(&path) {
                Ok(file) => film(file, frames, Instant::now(), window),
                Err(error) => eprintln!("no film: {error}"),
            },
            #[cfg(not(feature = "pictures"))]
            Order::Film { .. } | Order::Shot { .. } | Order::Hover { .. } | Order::Click { .. } | Order::Wheel { .. } | Order::Keys { .. } => {}
        }
    }

    /// The pointer goes to a widget, as if the player had moved it there, and presses it.
    #[cfg(feature = "pictures")]
    fn point_at(&self, id: Id, press: bool, window: &mut Window, cx: &mut Context<Self>) {
        use gpui::{MouseDownEvent, MouseMoveEvent, MouseUpEvent, PlatformInput};
        let Some(position) = self.places.borrow().get(&id).map(|bounds| bounds.center()) else {
            return eprintln!("widget {id} is nowhere");
        };
        window.on_next_frame(move |window, cx| {
            window.dispatch_event(PlatformInput::MouseMove(MouseMoveEvent { position, ..Default::default() }), cx);
            if press {
                let (button, click_count) = (MouseButton::Left, 1);
                let down = MouseDownEvent { button, position, click_count, ..Default::default() };
                window.dispatch_event(PlatformInput::MouseDown(down), cx);
                let up = MouseUpEvent { button, position, click_count, ..Default::default() };
                window.dispatch_event(PlatformInput::MouseUp(up), cx);
            }
        });
        cx.notify();
    }

    fn ask_path(&mut self, id: u64, title: String, folder: bool, cx: &mut Context<Self>) {
        let answer = cx.prompt_for_paths(PathPromptOptions {
            files: !folder,
            directories: folder,
            multiple: !folder,
            prompt: (!title.is_empty()).then(|| title.into()),
        });
        let link = self.link.clone();
        cx.spawn(async move |_, _| {
            let paths = answer.await.ok().and_then(Result::ok).flatten().unwrap_or_default();
            link.send(json!({"ev": "answer", "id": id, "v": paths}));
        })
        .detach();
    }

    fn answer(&mut self, at: usize, window: &mut Window, cx: &mut Context<Self>) {
        if let Some(question) = self.questions.pop() {
            self.link.send(json!({"ev": "answer", "id": question.id, "v": at}));
        }
        match self.questions.last() {
            Some(next) => window.focus(&next.focus.clone(), cx),
            None => window.focus(&self.keys.clone(), cx),
        }
        cx.notify();
    }

    fn click(&self, id: Id) {
        self.link.send(json!({"ev": "click", "id": id}));
    }

    fn pick(&mut self, id: Id, at: usize, cx: &mut Context<Self>) {
        self.open = None;
        if let Some(node) = self.nodes.get_mut(&id).filter(|node| !node.props.grey.contains(&at)) {
            node.props.at = at as i64;
            self.link.send(json!({"ev": "pick", "id": id, "at": at}));
        }
        cx.notify();
    }

    // ---- text to mark and copy -------------------------------------------------------------------

    /// What DRAW draws has its texts in REGION.
    fn within<T>(&self, region: Option<Id>, draw: impl FnOnce() -> T) -> T {
        let around = self.region.replace(region);
        let drawn = draw();
        self.region.set(around);
        drawn
    }

    /// TEXT in ELEMENT, with parts of another LOOK; on a control it is only drawn.
    fn words<E: InteractiveElement + ParentElement + Styled>(
        &self, element: E, key: Key, text: SharedString, look: Vec<(Range<usize>, HighlightStyle)>, cx: &Context<Self>,
    ) -> E {
        let Some(region) = self.region.get().filter(|_| !text.is_empty()) else {
            return element.child(StyledText::new(text).with_highlights(look));
        };
        element.cursor_text().children(self.texts.draw(region, key, text, look))
            .on_mouse_down(MouseButton::Left, cx.listener(move |this, event, window, cx| this.mark(key, event, window, cx)))
    }

    fn mark(&mut self, key: Key, event: &MouseDownEvent, window: &mut Window, cx: &mut Context<Self>) {
        if self.focused_field.is_some() {
            window.focus(&self.keys.clone(), cx); // Ctrl+C is for the marked text now
        }
        self.texts.press(key, event.position, event.click_count, event.modifiers.shift);
        cx.stop_propagation();
        cx.notify();
    }

    fn log_lines(&self) -> impl Fn(Id) -> Option<Vec<SharedString>> {
        |id| self.logs.get(&id).map(|log| log.lines.borrow().clone())
    }

    /// Ctrl+C; whether something was marked.
    fn copy_marked(&self, cx: &mut Context<Self>) -> bool {
        let Some(text) = self.texts.marked(self.log_lines()) else { return false };
        if cfg!(feature = "pictures") {
            eprintln!("copied {text:?}"); // a test leaves the player's clipboard alone
        } else {
            cx.write_to_clipboard(ClipboardItem::new_string(text));
        }
        true
    }

    /// While the mouse is held: the mark goes along with it, wherever it is.
    fn marking(&self, cx: &Context<Self>) -> impl IntoElement + use<> {
        let (moved, up) = (cx.entity(), cx.entity());
        canvas(|_, _, _| (), move |_, _, window, _| {
            window.on_mouse_event(move |event: &MouseMoveEvent, phase, window, cx| {
                if phase == gpui::DispatchPhase::Capture {
                    moved.update(cx, |this, cx| {
                        if event.pressed_button != Some(MouseButton::Left) {
                            this.texts.release();
                        } else if this.pulled.is_none() {
                            this.pull(event.position, window, cx);
                        }
                        cx.notify();
                    });
                }
            });
            window.on_mouse_event(move |_: &MouseUpEvent, phase, _, cx| {
                if phase == gpui::DispatchPhase::Capture {
                    up.update(cx, |this, cx| {
                        this.texts.release();
                        cx.notify();
                    });
                }
            });
        }).absolute().size_0()
    }

    /// The mark goes to POSITION; over the page's edge the page moves on, the faster the further out.
    fn pull(&mut self, position: Point<Pixels>, window: &mut Window, cx: &mut Context<Self>) {
        let last = self.pulled.take();
        let Some(region) = self.texts.held() else { return };
        self.texts.reach(position);
        let page = match region {
            QUESTION => self.questions.last().map(|question| &question.scroll),
            _ => self.scrolls.get(&region).or(self.logs.get(&region).map(|log| &log.wheel)),
        };
        let past = page.map_or(px(0.), |page| page.past(position));
        if let Some(page) = page.filter(|_| past != px(0.)) {
            let now = Instant::now();
            page.push(past * 10. * last.map_or(0., |last| now.duration_since(last).as_secs_f32().min(0.05)));
            self.pulled = Some(now);
            cx.on_next_frame(window, |this, window, cx| {
                this.pull(window.mouse_position(), window, cx);
                cx.notify();
            });
        }
    }

    // ---- layout ----------------------------------------------------------------------------------

    /// A widget's children, laid out the way tkinter would.
    fn kids(&self, node: &Node, cx: &Context<Self>) -> Div {
        let kids: Vec<&Node> = node.kids.iter().filter_map(|id| self.nodes.get(id)).collect();
        let by = |kind: fn(&Place) -> bool| {
            kids.iter().copied().filter(|kid| kid.place.as_ref().is_some_and(kind)).collect::<Vec<_>>()
        };
        let packed = by(|place| matches!(place, Place::Pack { .. }));
        let grid = by(|place| matches!(place, Place::Grid { .. }));
        let placed = by(|place| matches!(place, Place::Place(_)));
        let mut element = if grid.is_empty() { self.packed(&packed, cx) } else { self.grid(&node.props.cols, &grid, cx) };
        if !placed.is_empty() {
            element = element.relative().children(placed.into_iter().map(|kid| self.placed(kid, cx)));
        }
        element
    }

    fn packed(&self, kids: &[&Node], cx: &Context<Self>) -> Div {
        let side = |kid: &Node| if let Some(Place::Pack { s, .. }) = kid.place { s } else { 't' };
        let Some(first) = kids.first().map(|kid| side(kid)) else { return div() };
        let run = kids.iter().take_while(|kid| side(kid) == first).count();
        let down = matches!(first, 't' | 'b');
        let mut items: Vec<AnyElement> = kids[..run].iter().map(|kid| self.in_pack(kid, down, cx)).collect();
        if matches!(first, 'r' | 'b') {
            items.reverse();
        }
        let element = if down { div().flex().flex_col().min_w_0() } else { div().flex().flex_row().items_center().min_w_0() };
        if !down && run == kids.len() {
            if let Some(element) = self.folded(kids, &mut items) {
                return element;
            }
        }
        let rest = &kids[run..];
        if rest.is_empty() {
            let element = if matches!(first, 'r' | 'b') { element.justify_end() } else { element };
            return element.children(items);
        }
        // What is left goes to the widgets of this run that expand, else to the rest.
        let taken = kids[..run].iter().any(|kid| matches!(kid.place, Some(Place::Pack { e: true, .. })));
        let rest = self.packed(rest, cx).min_w_0().min_h_0();
        let rest = if taken { rest.flex_none() } else { rest.flex_1() };
        let rest = if down { rest.w_full() } else { rest.h_full() };
        match first {
            't' | 'l' => element.children(items).child(rest),
            _ => element.child(rest).children(items),
        }
    }

    /// The two rows of the bar at the bottom: they fold where PLAY and its neighbours leave them too little room.
    fn folded(&self, kids: &[&Node], items: &mut Vec<AnyElement>) -> Option<Div> {
        let (first, last) = (kids.first()?, kids.last()?);
        let row = div().flex().flex_row().flex_wrap().items_center().min_w_0();
        if first.kind == "status" && last.kind == "frame" {
            // The server's button goes under the ready check, and starts where that starts.
            let button = items.pop()?;
            let checks = div().flex().flex_row().children(items.drain(..));
            return Some(row.gap(px(8.)).child(checks).child(div().ml(px(-8.)).child(button)));
        }
        if self.fit.get().wraps() && kids.len() > 1 && first.props.one && last.props.one && !last.props.t.is_empty() {
            // What is happening goes under the server's state.
            let state = items.remove(0);
            return Some(row.gap_y(px(4.)).child(div().w_full().child(state)).children(items.drain(..)));
        }
        None
    }

    fn in_pack(&self, kid: &Node, down: bool, cx: &Context<Self>) -> AnyElement {
        let Some(Place::Pack { f, e, a, x, y, .. }) = &kid.place else { return div().into_any_element() };
        let (wide, tall) = (f.contains('x'), f.contains('y'));
        let fit = self.fit.get();
        if kid.props.look == "line" && fit.wraps() {
            return div().into_any_element(); // between two parts of a row that may stand under each other
        }
        let holder = div().flex().min_w_0().pl(px(fit.margin(x.0))).pr(px(fit.margin(x.1)))
            .pt(px(fit.gap(y.0))).pb(px(fit.gap(y.1)));
        let element = self.draw(kid, wide, tall, cx);
        let holder = if down {
            let holder = if wide { holder.w_full() } else { holder.max_w_full() };
            match a.as_str() {
                _ if wide => holder,
                a if a.contains('w') => holder.self_start(),
                a if a.contains('e') => holder.self_end(),
                _ => holder.self_center(),
            }
        } else {
            match a.as_str() {
                _ if tall => holder.h_full().items_stretch(),
                a if a.contains('n') => holder.self_start(),
                _ => holder.self_center(),
            }
        };
        let holder = match (*e, down) {
            (true, true) => holder.flex_1().min_h_0(),
            (true, false) => holder.flex_1(),
            (false, true) => holder.flex_none(),
            // A control keeps its width; text and boxes give way in a narrow window.
            (false, false) if matches!(kid.kind.as_str(), "label" | "frame" | "entry" | "combo") => holder,
            (false, false) => holder.flex_none(),
        };
        holder.child(element).into_any_element()
    }

    fn grid(&self, cols: &[(f32, f32)], kids: &[&Node], cx: &Context<Self>) -> Div {
        let cell = |kid: &Node| match &kid.place {
            Some(Place::Grid { r, c, n, .. }) => (*r, *c, *n),
            _ => (0, 0, 1),
        };
        let count = kids.iter().map(|kid| cell(kid).1 + cell(kid).2).max().unwrap_or(0).max(cols.len());
        let column = |at: usize| cols.get(at).copied().unwrap_or((0., 0.));
        // A cell over columns FIRST.. takes their shares of the rest, or their widths when they have none.
        let sized = |element: Div, first: usize, span: usize| {
            let parts: Vec<(f32, f32)> = (first..first + span).map(column).collect();
            let (width, share) = parts.iter().fold((0., 0.), |sum, part| (sum.0 + part.0, sum.1 + part.1));
            if share > 0. {
                let mut element = element.min_w_0().flex_basis(px(width));
                element.style().flex_grow = Some(share);
                element
            } else if width > 0. {
                element.flex_none().w(px(width))
            } else {
                element.flex_none()
            }
        };
        let mut rows: Vec<Vec<&Node>> = Vec::new();
        for kid in kids {
            match rows.last_mut().filter(|row| cell(row[0]).0 == cell(kid).0) {
                Some(row) => row.push(kid),
                None => rows.push(vec![kid]),
            }
        }
        let fit = self.fit.get();
        let stacked = match cols {
            [(name, 0.), (_, share)] if *name > 100. && *share > 0. => fit.stacks_forms(),
            [(_, one), (_, other)] if *one > 0. && one == other => fit.stacks_pairs(),
            _ => false,
        };
        let folded = cols.len() > 2 && fit.wraps();
        div().flex().flex_col().w_full().min_w_0().children(rows.into_iter().map(|row| {
            if stacked {
                return div().flex().flex_col().w_full().min_w_0().children(row.into_iter().enumerate().filter_map(|(index, kid)| {
                    let Some(Place::Grid { st, y, .. }) = &kid.place else { return None };
                    let wide = st.contains('w') && st.contains('e');
                    // The control belongs to the name above it, a row's own distance is over the name.
                    let over = if index > 0 { y.0.min(6.) } else { y.0 };
                    Some(div().flex().w_full().min_w_0().pt(px(over)).pb(px(y.1)).child(self.draw(kid, wide, false, cx)))
                }));
            }
            let mut line = div().flex().flex_row().w_full().min_w_0();
            if folded {
                line = line.flex_wrap();
            }
            let mut at = 0;
            for kid in row {
                let (_, first, span) = cell(kid);
                if first > at {
                    line = line.child(sized(div(), at, first - at));
                }
                let whole = first == 0 && span >= count;
                let Some(Place::Grid { st, x, y, .. }) = &kid.place else { continue };
                let wide = st.contains('w') && st.contains('e');
                let holder = div().flex().pl(px(fit.margin(x.0))).pr(px(fit.margin(x.1))).pt(px(y.0)).pb(px(y.1));
                let holder = if whole { holder.flex_1().min_w_0() } else { sized(holder, first, span) };
                let holder = if st.contains('n') { holder.items_start() } else { holder.items_center() };
                let holder = match (st.contains('w'), st.contains('e')) {
                    (false, true) => holder.justify_end(),
                    (false, false) => holder.justify_center(),
                    _ => holder,
                };
                line = line.child(holder.child(self.draw(kid, wide, false, cx)));
                at = first + span;
            }
            // A row without its last cells keeps their room, or its columns would not line up with the others.
            line.when(at < count && cols.len() > 2, |line| line.child(sized(div(), at, count - at)))
        }))
    }

    fn placed(&self, kid: &Node, cx: &Context<Self>) -> AnyElement {
        let Some(Place::Place(spot)) = &kid.place else { return div().into_any_element() };
        if kid.kind == "dialog" {
            return self.dialog(kid, cx);
        }
        let Spot { x, y, relx, rely, relwidth, anchor, width } = spot;
        if *relwidth >= 1. {
            let page = div().absolute().inset_0().child(self.draw(kid, true, true, cx));
            return self.arrive(page, ("page", kid.id), 10.);
        }
        let element = self.draw(kid, *width > 0., false, cx);
        let holder = div().absolute().flex();
        let holder = match (*relx, *rely) {
            (at, _) if at >= 1. => holder.top(px(*y)).right(px(-x)),
            (_, at) if at >= 1. => holder.left_0().right_0().bottom(px(-y)).justify_center(),
            _ => holder.inset_0().items_center().justify_center(),
        };
        let inner = if *width > 0. { div().w(px(*width)).max_w_full() } else { div().max_w_full() };
        let key = SharedString::from(format!("placed-{}-{anchor}", kid.id));
        self.arrive(holder.child(inner.child(element)), key, 14.)
    }

    /// Lets something new fade in while it rises the last few pixels.
    fn arrive(&self, element: Div, key: impl Into<gpui::ElementId>, rise: f32) -> AnyElement {
        if !self.animate {
            return element.into_any_element();
        }
        let ease = Animation::new(Duration::from_millis(240)).with_easing(ease_out_quint());
        element.with_animation(key, ease, move |element, part| element.opacity(part).mt(px(rise * (1. - part)))).into_any_element()
    }

    // ---- the widgets -----------------------------------------------------------------------------

    /// Notes where an element was drawn: for the dropdowns, for PLAY's echoes, and for pictures.
    fn noted(&self, id: Id) -> impl IntoElement + use<> {
        let places = self.places.clone();
        let note = move |bounds, _: &mut Window, _: &mut App| {
            places.borrow_mut().insert(id, bounds);
        };
        canvas(note, |_, _, _, _| {}).absolute().size_full()
    }

    fn draw(&self, node: &Node, wide: bool, tall: bool, cx: &Context<Self>) -> AnyElement {
        let element = match node.kind.as_str() {
            "label" => self.label(node, wide, cx),
            "button" => self.button(node, wide, cx),
            "play" => self.play(node, cx),
            "switch" => self.switch(node, cx),
            "slider" => self.slider(node, cx),
            "entry" => self.entry(node, wide, cx),
            "combo" => self.combo(node, wide, cx),
            "list" => self.list(node, cx),
            "log" => self.log(node, cx),
            "tabs" => self.tabs(node, cx),
            "side" => self.side(node, cx),
            "banner" => self.banner(node, cx),
            "status" => self.status(node),
            "line" => self.line(node, cx),
            "gem" => self.gem(node, cx),
            "spinner" => turning(node.props.w.max(14.), theme::LANTERN).into_any_element(),
            "rule" => div().h(px(1.)).w_full().bg(linear_gradient(
                90.,
                linear_color_stop(fade(theme::GOLD, 0.45), 0.),
                linear_color_stop(fade(theme::GOLD, 0.), 0.72),
            )).into_any_element(),
            "bar" => self.bar(node),
            "scroll" => {
                let content = self.within(Some(node.id), || self.kids(node, cx)).w_full().pb(px(12.));
                scroller(&self.scrolls[&node.id], node.id, self.open.is_none(), content).into_any_element()
            }
            _ => return self.frame(node, wide, tall, cx),
        };
        element
    }

    fn frame(&self, node: &Node, wide: bool, tall: bool, cx: &Context<Self>) -> AnyElement {
        let props = &node.props;
        if props.look == "line" {
            return div().w(px(props.w)).h(px(props.h)).bg(veil(0.14)).into_any_element();
        }
        if props.look == "cover" {
            let page = self.fit.replace(self.fit.get().over_all());
            let kids: Vec<AnyElement> = node.kids.iter().filter_map(|id| self.nodes.get(id)).map(|kid| {
                let width = if let Some(Place::Place(spot)) = &kid.place { spot.width } else { 0. };
                let kid = self.within(Some(node.id), || self.draw(kid, true, false, cx));
                div().w(px(width)).max_w_full().child(kid).into_any_element()
            }).collect();
            self.fit.set(page);
            let content = div().w_full().min_h_full().flex().flex_col().items_center().justify_center()
                .px(px(24.)).pt(px(CAPTION + 6.)).pb(px(24.)).children(kids);
            // The night of the Home page's picture, far behind.
            let picture = img(self.banner.clone()).absolute().top_0().left_0().w_full().h(px(420.)).object_fit(ObjectFit::Cover);
            let dusk = div().absolute().top_0().left_0().w_full().h(px(421.)).bg(linear_gradient(
                180.,
                linear_color_stop(fade(theme::INK, 0.62), 0.),
                linear_color_stop(theme::INK, 1.),
            ));
            return div().size_full().occlude().relative().bg(theme::INK).child(picture).child(dusk).child(scroller(&self.scrolls[&node.id], node.id, self.open.is_none(), content)).into_any_element();
        }
        let region = match props.look.as_str() {
            _ if props.click => None,
            "footer" => Some(node.id),
            _ => self.region.get(),
        };
        let mut element = self.within(region, || self.kids(node, cx));
        if wide {
            element = element.w_full();
        }
        if tall {
            element = element.h_full().min_h_0();
        }
        let line = |quiet: f32| match props.line.as_str() {
            "" => veil(quiet),
            "gold" => fade(theme::LANTERN, 0.75),
            name => fade(colour(name), 0.7),
        };
        element = match props.look.as_str() {
            "card" => element.rounded(px(12.)).border_1().border_color(line(0.075)).bg(theme::CARD)
                .shadow(vec![shadow(fade(theme::INK, 0.35), 4., 16.)]),
            "box" => {
                let chosen = !props.line.is_empty();
                element.rounded(px(10.)).border_1().border_color(line(0.10))
                    .bg(if chosen { fade(theme::LANTERN, 0.07) } else { veil(0.022) })
            }
            "footer" => element.min_h(px(props.h)).flex_none().bg(theme::INK).border_t_1().border_color(veil(0.08)),
            _ => element,
        };
        if !props.click {
            return element.into_any_element();
        }
        let id = node.id;
        element.id(id).cursor_pointer().relative().child(self.noted(id))
            .on_click(cx.listener(move |this, _: &ClickEvent, _, _| this.click(id)))
            .into_any_element()
    }

    fn label(&self, node: &Node, wide: bool, cx: &Context<Self>) -> AnyElement {
        let (id, props) = (node.id, &node.props);
        let mut element = styled(div(), &props.st).text_color(colour(&props.fg)).min_w_0();
        if props.wrap > 0. {
            element = element.max_w(px(props.wrap));
        }
        if props.w > 0. {
            element = element.w(px(props.w * 7.6));
        }
        if wide {
            element = element.w_full();
        }
        if props.st == "notice" {
            element = element.px(px(14.)).py(px(10.)).rounded(px(8.)).bg(fade(theme::CAUTION, 0.10)).border_1()
                .border_color(fade(theme::CAUTION, 0.28)).text_color(theme::CAUTION);
        }
        if props.one {
            // Two lines at most, the rest in the note under the pointer.
            element = element.line_clamp(2);
        }
        let lead = props.t.char_indices().nth(props.lead).filter(|_| props.lead > 0).map(|(end, _)| {
            let bold = HighlightStyle { font_weight: Some(FontWeight::SEMIBOLD), color: Some(theme::BRIGHT.into()), ..Default::default() };
            (0..end, bold)
        });
        if lead.is_some() {
            element = element.text_color(theme::SOFT);
        }
        let region = self.region.get().filter(|_| !props.click);
        let element = self.within(region, || self.words(element, (id, 0), props.t.clone(), lead.into_iter().collect(), cx));
        if !props.click && !props.one && props.tip.is_empty() {
            return element.into_any_element();
        }
        let element = tip(element.id(id), if props.one { &props.t } else { &props.tip });
        if !props.click {
            return element.into_any_element();
        }
        element.cursor_pointer().relative().child(self.noted(id))
            .on_click(cx.listener(move |this, _: &ClickEvent, _, _| this.click(id)))
            .into_any_element()
    }

    /// The look every pressable control shares: the keyboard's ring, and its focus.
    fn pressable(&self, id: Id, element: Stateful<Div>) -> Stateful<Div> {
        let element = match self.focus.get(&id) {
            Some(focus) => element.track_focus(focus),
            None => element,
        };
        element.focus_visible(|style| style.border_color(fade(theme::LANTERN, 0.9)))
    }

    fn button(&self, node: &Node, wide: bool, cx: &Context<Self>) -> AnyElement {
        let (id, props) = (node.id, &node.props);
        let primary = props.look == "primary";
        let element = div().id(id).relative().flex().flex_none().items_center().justify_center().h(px(36.)).px(px(16.))
            .rounded(px(8.)).border_1().whitespace_nowrap();
        let element = styled(element, "tab");
        let element = if props.w > 0. { element.w(px(props.w)).px(px(4.)) } else { element };
        let element = if wide { element.w_full() } else { element };
        let element = tip(self.pressable(id, element), &props.tip).child(self.noted(id));
        if props.off {
            return element.border_color(veil(0.05)).bg(veil(0.02)).text_color(theme::DIM).child(props.t.clone())
                .into_any_element();
        }
        let element = if primary {
            element
                .bg(linear_gradient(
                    180.,
                    linear_color_stop(theme::hex(0x7d69dc), 0.),
                    linear_color_stop(theme::hex(0x5c4ab4), 1.),
                ))
                .border_color(fade(theme::hex(0xc5b8ff), 0.35))
                .text_color(theme::hex(0xfbf9ff))
                .hover(|style| style.bg(linear_gradient(
                    180.,
                    linear_color_stop(theme::hex(0x8f7bee), 0.),
                    linear_color_stop(theme::hex(0x6a57c8), 1.),
                )).shadow(vec![shadow(fade(theme::LANTERN, 0.35), 0., 18.)]))
                .active(|style| style.bg(theme::hex(0x5443a6)))
        } else {
            element.bg(veil(0.05)).border_color(veil(0.10)).text_color(theme::TEXT)
                .hover(|style| style.bg(veil(0.11)).border_color(veil(0.22)))
                .active(|style| style.bg(veil(0.03)))
        };
        element.cursor_pointer().child(props.t.clone())
            .on_click(cx.listener(move |this, _: &ClickEvent, _, _| this.click(id)))
            .into_any_element()
    }

    fn play(&self, node: &Node, cx: &Context<Self>) -> AnyElement {
        let (id, props) = (node.id, &node.props);
        let (place, stage) = (self.stage.play.clone(), self.stage.clone());
        let fit = self.fit.get();
        let element = styled(div().id(id), "h1").relative().flex().flex_none().items_center().justify_center()
            .h(px(fit.wide(54., 60.))).min_w(px(fit.wide(136., 190.))).px(px(fit.wide(18., 34.))).rounded(px(12.)).border_1()
            .text_size(px(fit.wide(23., 27.))).whitespace_nowrap()
            .child(canvas(move |bounds, _, _| place.set(bounds), |_, _, _, _| {}).absolute().size_full())
            .child(self.noted(id));
        let element = self.pressable(id, element);
        if props.off {
            return element.border_color(veil(0.07)).bg(veil(0.03)).text_color(theme::DIM).child(props.t.clone())
                .into_any_element();
        }
        element
            .bg(linear_gradient(160., linear_color_stop(theme::MOON, 0.), linear_color_stop(theme::MOON_DEEP, 1.)))
            .border_color(fade(theme::hex(0xffd9b0), 0.45))
            .text_color(theme::hex(0xfff6ea))
            .shadow(vec![shadow(fade(theme::MOON, 0.22), 0., 22.)])
            .hover(|style| style.border_color(fade(theme::hex(0xffe9cf), 0.9)).shadow(vec![shadow(fade(theme::MOON, 0.55), 0., 38.)]))
            .active(|style| style.bg(theme::MOON_DEEP))
            .cursor_pointer()
            .child(props.t.clone())
            .on_hover(cx.listener(move |_, over: &bool, _, cx| {
                stage.calling.set(*over);
                cx.emit(Called);
            }))
            .on_click(cx.listener(move |this, _: &ClickEvent, _, cx| {
                this.stage.pressed.set(Some(Instant::now()));
                cx.emit(Called);
                this.click(id)
            }))
            .into_any_element()
    }

    fn switch(&self, node: &Node, cx: &Context<Self>) -> AnyElement {
        let (id, props) = (node.id, &node.props);
        let on = props.on;
        let knob = div().absolute().top(px(3.)).size(px(16.)).rounded_full().bg(match (props.off, on) {
            (true, _) => theme::DIM,
            (false, true) => theme::hex(0xffffff),
            (false, false) => theme::MUTED,
        });
        let place = move |part: f32| px(3. + 18. * if on { part } else { 1. - part });
        let sliding = self.animate && self.flipped.get(&id).is_some_and(|when| when.elapsed() < Duration::from_millis(400));
        let knob = if sliding {
            let ease = Animation::new(Duration::from_millis(200)).with_easing(ease_out_quint());
            knob.with_animation((if on { "on" } else { "off" }, id), ease, move |knob, part| knob.left(place(part)))
                .into_any_element()
        } else {
            knob.left(place(1.)).into_any_element()
        };
        let element = div().id(id).relative().flex_none().w(px(42.)).h(px(24.)).rounded_full().border_1();
        let element = self.pressable(id, element).child(self.noted(id)).child(knob);
        if props.off {
            return element.border_color(veil(0.06)).bg(veil(0.03)).into_any_element();
        }
        let element = if on {
            element.bg(theme::LANTERN_DEEP).border_color(fade(theme::LANTERN, 0.7))
        } else {
            element.bg(veil(0.06)).border_color(veil(0.16)).hover(|style| style.border_color(veil(0.32)))
        };
        element.cursor_pointer().on_click(cx.listener(move |this, _: &ClickEvent, _, _| this.click(id))).into_any_element()
    }

    fn slide(&mut self, id: Id, x: Pixels, cx: &mut Context<Self>) {
        let (Some(bounds), Some(node)) = (self.places.borrow().get(&id).copied(), self.nodes.get_mut(&id)) else { return };
        let part = ((x - bounds.left() - px(8.)) / (bounds.size.width - px(16.))).clamp(0., 1.);
        let value = node.props.lo + part * (node.props.hi - node.props.lo);
        node.props.v = Value::Number(value);
        let sent = self.slides.entry(id).or_default();
        *sent = (value, sent.1 + 1);
        self.link.send(json!({"ev": "value", "id": id, "v": value, "n": sent.1}));
        cx.notify();
    }

    fn slider(&self, node: &Node, cx: &Context<Self>) -> AnyElement {
        let (id, props) = (node.id, &node.props);
        // While the player drags, an answer to an earlier place of the knob is not news.
        let value = match self.slides.get(&id) {
            Some((value, count)) if props.n < *count => *value,
            _ => props.v.number(),
        };
        let part = ((value - props.lo) / (props.hi - props.lo)).clamp(0., 1.);
        let track = props.w - 16.;
        let element = div().id(id).relative().flex_none().w(px(props.w)).h(px(26.)).cursor_pointer()
            .rounded(px(6.)).border_1().border_color(gpui::transparent_black());
        self.pressable(id, element)
            .child(self.noted(id))
            .child(div().absolute().left(px(8.)).top(px(10.)).w(px(track)).h(px(4.)).rounded_full().bg(veil(0.13)))
            .child(div().absolute().left(px(8.)).top(px(10.)).w(px(track * part)).h(px(4.)).rounded_full().bg(theme::LANTERN))
            .child(div().absolute().left(px(8. + track * part - 7.)).top(px(5.)).size(px(14.)).rounded_full().bg(theme::hex(0xffffff))
                .shadow(vec![shadow(fade(theme::LANTERN, 0.55), 0., 10.)]))
            .on_mouse_down(MouseButton::Left, cx.listener(move |this, event: &gpui::MouseDownEvent, _, cx| {
                this.dragging = Some(id); // the window's own handlers follow the pointer (render)
                this.slide(id, event.position.x, cx);
            }))
            .on_key_down(cx.listener(move |this, event: &KeyDownEvent, _, cx| {
                let step = match event.keystroke.key.as_str() {
                    "left" | "down" => -0.02,
                    "right" | "up" => 0.02,
                    _ => return,
                };
                let bounds = this.places.borrow().get(&id).copied();
                if let Some(bounds) = bounds {
                    let at = bounds.left() + px(8.) + (bounds.size.width - px(16.)) * (part + step).clamp(0., 1.);
                    cx.stop_propagation();
                    this.slide(id, at, cx);
                }
            }))
            .into_any_element()
    }

    fn entry(&self, node: &Node, wide: bool, cx: &Context<Self>) -> AnyElement {
        let (id, props) = (node.id, &node.props);
        let Some(field) = self.fields.get(&id).cloned() else { return div().into_any_element() };
        let read_only = props.state == "readonly";
        let element = styled(div(), if props.st.is_empty() { "body" } else { &props.st }).h(px(38.)).px(px(12.))
            .rounded(px(8.)).border_1().overflow_hidden().text_color(if read_only { theme::GOLD } else { theme::TEXT });
        let element = if wide { element.w_full() } else { element.w(px(props.w * 8.6 + 26.)).max_w_full() };
        let element = if read_only { element.bg(fade(theme::GOLD, 0.06)) } else { element.bg(theme::FIELD) };
        let ring = field.clone();
        element.border_color(veil(0.13)).hover(|style| style.border_color(veil(0.26)))
            .when(self.focused_field == Some(id), |element| element.border_color(fade(theme::LANTERN, 0.8)))
            .on_mouse_down(MouseButton::Left, cx.listener(move |_, _, window, cx| {
                let focus = ring.read(cx).focus.clone();
                window.focus(&focus, cx);
            }))
            .relative()
            .child(self.noted(id))
            .child(field)
            .into_any_element()
    }

    fn unfold(&mut self, id: Id, window: &mut Window, cx: &mut Context<Self>) {
        let at = self.nodes.get(&id).map_or(0, |node| node.props.at.max(0) as usize);
        self.open = Some((id, at));
        self.open_scroll = Scroller::default();
        self.open_scroll.handle().scroll_to_item(at);
        if let Some(focus) = self.focus.get(&id).cloned() {
            window.focus(&focus, cx);
        }
        cx.notify();
    }

    fn combo_key(&mut self, id: Id, event: &KeyDownEvent, window: &mut Window, cx: &mut Context<Self>) {
        let key = event.keystroke.key.as_str();
        let count = self.nodes.get(&id).map_or(0, |node| node.props.items.len());
        match (self.open, key) {
            (None, "down" | "up" | "space" | "enter") => self.unfold(id, window, cx),
            (Some((open, at)), "down" | "up") if open == id && count > 0 => {
                let at = if key == "down" { (at + 1).min(count - 1) } else { at.saturating_sub(1) };
                self.open = Some((id, at));
                self.open_scroll.rest();
                self.open_scroll.handle().scroll_to_item(at);
                cx.notify();
            }
            (Some((open, at)), "space" | "enter") if open == id => self.pick(id, at, cx),
            (Some(_), "escape" | "tab") => {
                self.open = None;
                cx.notify();
            }
            _ => return,
        }
        cx.stop_propagation();
    }

    fn combo(&self, node: &Node, wide: bool, cx: &Context<Self>) -> AnyElement {
        let (id, props) = (node.id, &node.props);
        let shown = usize::try_from(props.at).ok().and_then(|at| props.items.get(at)).unwrap_or(&props.t).clone();
        let open = self.open.filter(|(open, _)| *open == id);
        let element = styled(div().id(id), "body").relative().flex().items_center().gap(px(8.)).h(px(38.)).pl(px(12.))
            .pr(px(8.)).rounded(px(8.)).border_1().bg(theme::FIELD).cursor_pointer().text_color(theme::TEXT)
            .border_color(if open.is_some() { fade(theme::LANTERN, 0.8) } else { veil(0.13) });
        let element = if wide { element.w_full() } else { element.w(px(props.w * 7.4 + 44.)).max_w_full() };
        let element = self.pressable(id, element);
        let element = if open.is_some() { element } else { element.hover(|style| style.border_color(veil(0.26))) };
        element
            .child(self.noted(id))
            .child(div().flex_1().min_w_0().truncate().child(shown))
            .child(icon("down", 17., theme::MUTED))
            .on_mouse_down(MouseButton::Left, cx.listener(move |this, _, window, cx| {
                if this.open.is_none() {
                    this.unfold(id, window, cx);
                }
                cx.stop_propagation();
            }))
            .on_key_down(cx.listener(move |this, event: &KeyDownEvent, window, cx| this.combo_key(id, event, window, cx)))
            .when_some(open, |element, (_, at)| element.child(self.choices(node, at, cx)))
            .into_any_element()
    }

    /// The open list of a dropdown, over everything else.
    fn choices(&self, node: &Node, at: usize, cx: &Context<Self>) -> impl IntoElement + use<> {
        let (id, props) = (node.id, &node.props);
        let width = self.places.borrow().get(&id).map_or(px(200.), |bounds| bounds.size.width);
        let list = styled(div().id("choices"), "body").occlude().min_w(width).max_w(px(640.)).max_h(px(340.))
            .p(px(5.)).flex().flex_col().overflow_y_scroll().track_scroll(self.open_scroll.handle()).rounded(px(10.))
            .bg(theme::CARD_HIGH).border_1().border_color(veil(0.16))
            .shadow(vec![shadow(fade(theme::INK, 0.7), 10., 30.)])
            .on_mouse_down_out(cx.listener(|this, _, _, cx| {
                this.open = None;
                cx.notify();
            }))
            .children(props.items.iter().enumerate().map(|(index, item)| {
                let chosen = index as i64 == props.at;
                let row = div().id(index).flex().flex_none().items_center().gap(px(8.)).h(px(33.)).pl(px(8.)).pr(px(14.))
                    .rounded(px(6.)).whitespace_nowrap()
                    .child(div().w(px(16.)).flex_none().when(chosen, |mark| mark.child(icon("check", 15., theme::LANTERN))))
                    .child(item.clone());
                if props.grey.contains(&index) {
                    return row.text_color(theme::DIM);
                }
                row.cursor_pointer().text_color(if chosen { theme::hex(0xffffff) } else { theme::TEXT })
                    .when(index == at, |row| row.bg(fade(theme::LANTERN, 0.16)))
                    .hover(|style| style.bg(fade(theme::LANTERN, 0.22)))
                    .on_click(cx.listener(move |this, _: &ClickEvent, _, cx| this.pick(id, index, cx)))
            }));
        div().absolute().top_full().left(px(-1.)).child(deferred(anchored().snap_to_window_with_margin(px(8.)).child(
            div().relative().mt(px(6.)).child(list).child(glide(&self.open_scroll, true)),
        )).with_priority(3))
    }

    fn list(&self, node: &Node, cx: &Context<Self>) -> AnyElement {
        let (id, props) = (node.id, &node.props);
        let rows = (props.rows as f32 - self.fit.get().tall(3., 0.)).max(4.);
        let wheel = &self.scrolls[&id];
        let element = styled(div().id(id), "body").size_full().p(px(5.)).flex().flex_col()
            .overflow_y_scroll().track_scroll(wheel.handle()).rounded(px(10.)).border_1().border_color(veil(0.12)).bg(theme::FIELD);
        let element = self.pressable(id, element)
            .children(props.items.iter().enumerate().map(|(index, item)| {
                let chosen = index as i64 == props.at;
                div().id(index).flex().flex_none().items_center().h(px(32.)).px(px(10.)).rounded(px(6.)).cursor_pointer()
                    .text_color(if chosen { theme::hex(0xffffff) } else { theme::TEXT })
                    .bg(if chosen { fade(theme::LANTERN, 0.26) } else { gpui::transparent_black() })
                    .when(!chosen, |row| row.hover(|style| style.bg(veil(0.06))))
                    .child(SharedString::from(item.trim().to_owned()))
                    .on_click(cx.listener(move |this, _: &ClickEvent, _, cx| this.pick(id, index, cx)))
            }))
            .on_key_down(cx.listener(move |this, event: &KeyDownEvent, _, cx| {
                let Some(props) = this.nodes.get(&id).map(|node| &node.props) else { return };
                let at = match event.keystroke.key.as_str() {
                    "down" => props.at + 1,
                    "up" => props.at - 1,
                    _ => return,
                };
                if at >= 0 && (at as usize) < props.items.len() {
                    this.pick(id, at as usize, cx);
                }
            }));
        div().relative().w_full().h(px(rows * 32. + 12.)).child(element).child(glide(wheel, self.open.is_none())).into_any_element()
    }

    fn log(&self, node: &Node, cx: &Context<Self>) -> AnyElement {
        let id = node.id;
        let Some(log) = self.logs.get(&id) else { return div().into_any_element() };
        let count = log.lines.borrow().len();
        let list = uniform_list(("log", id), count, cx.processor(move |this, range: Range<usize>, _, cx| {
            let Some(lines) = this.logs.get(&id).map(|log| log.lines.borrow()[range.clone()].to_vec()) else { return vec![] };
            range.zip(lines).map(|(at, line)| {
                this.within(Some(id), || this.words(div().relative().whitespace_nowrap(), (id, at), line, vec![], cx))
            }).collect()
        }));
        styled(div(), "mono").size_full().p(px(14.)).rounded(px(12.)).border_1().border_color(veil(0.08)).bg(theme::FIELD)
            .text_color(theme::hex(0xcac4d2)).child(
                div().relative().size_full().child(list.track_scroll(&log.scroll).size_full()).child(glide(&log.wheel, self.open.is_none())),
            ).into_any_element()
    }

    fn tabs(&self, node: &Node, cx: &Context<Self>) -> AnyElement {
        let (id, props) = (node.id, &node.props);
        let steps = props.look == "steps";
        let element = styled(div(), "tab").flex().flex_row().flex_wrap().items_center().w_full();
        let fit = self.fit.get();
        let element = if steps { element.gap(px(6.)) } else { element.gap(px(2.)).px(px(fit.margin(24.))).pt(px(8.)) };
        let (tall, side) = if steps { (34., 12.) } else { (fit.wide(30., 34.), fit.wide(8., 12.)) };
        element.children(props.items.iter().enumerate().map(|(index, title)| {
            let (chosen, grey) = (index as i64 == props.at, props.grey.contains(&index));
            let tab = div().id(("tab", index)).relative().flex().items_center().gap(px(9.)).h(px(tall)).px(px(side))
                .rounded(px(8.)).border_1().border_color(gpui::transparent_black()).whitespace_nowrap()
                .when(steps, |tab| tab.child(
                    styled(div(), "small_bold").flex().items_center().justify_center().size(px(20.)).rounded_full()
                        .bg(if chosen { theme::LANTERN_DEEP.into() } else { veil(0.09) })
                        .child(SharedString::from((index + 1).to_string())),
                ))
                .child(title.clone());
            if chosen {
                return tab.bg(fade(theme::LANTERN, 0.13)).border_color(fade(theme::LANTERN, 0.28)).text_color(theme::hex(0xf5f1ff));
            }
            if grey {
                return tab.text_color(theme::DIM);
            }
            tab.text_color(theme::MUTED).cursor_pointer().hover(|style| style.text_color(theme::TEXT).bg(veil(0.05)))
                .on_click(cx.listener(move |this, _: &ClickEvent, _, cx| this.pick(id, index, cx)))
        }))
        .into_any_element()
    }

    fn side(&self, node: &Node, cx: &Context<Self>) -> AnyElement {
        let (id, props) = (node.id, &node.props);
        let words = |element, part, text: &str| {
            self.within(Some(id), || self.words(element, (id, part), SharedString::from(text.to_owned()), vec![], cx))
        };
        let fit = self.fit.get();
        div().w(px(fit.side())).flex_none().h_full().flex().flex_col().items_center().pt(px(fit.tall(18., 26.)))
            .child(img(self.emblem.clone()).size(px(fit.wide(62., 86.))))
            .child(words(styled(div(), "h1").mt(px(8.)).text_size(px(fit.wide(23., 31.))).text_color(theme::hex(0xf6efe2)), 0, "BLOODBORNE"))
            .child(words(styled(div(), "small").mt(px(1.)).text_color(theme::GOLD), 1, "syan’s Better Co-op"))
            .child(self.version(id, props, cx))
            .child(words(self.under_version(props), 2, if props.hint.is_empty() { &props.info } else { &props.hint }))
            .child(div().w_full().mt(px(fit.tall(14., 20.))).px(px(fit.wide(12., 18.))).flex().flex_col().gap(px(4.)).children(
                props.items.iter().enumerate().map(|(index, title)| {
                    let chosen = index as i64 == props.at;
                    let entry = styled(div(), "h2").id(("menu", index)).relative().flex().items_center().h(px(fit.tall(38., 42.)))
                        .pl(px(fit.wide(16., 20.))).rounded(px(9.)).text_size(px(20.)).child(title.clone());
                    if chosen {
                        return entry.text_color(theme::hex(0xffffff))
                            .bg(linear_gradient(
                                90.,
                                linear_color_stop(fade(theme::LANTERN, 0.30), 0.),
                                linear_color_stop(fade(theme::LANTERN, 0.03), 1.),
                            ))
                            .child(div().absolute().left_0().top(px(10.)).bottom(px(10.)).w(px(3.)).rounded_full().bg(theme::LANTERN)
                                .shadow(vec![shadow(fade(theme::LANTERN, 0.9), 0., 10.)]));
                    }
                    entry.text_color(theme::hex(0xc9c1d6)).cursor_pointer()
                        .hover(|style| style.text_color(theme::hex(0xffffff)).bg(veil(0.07)))
                        .on_click(cx.listener(move |this, _: &ClickEvent, _, _| {
                            this.link.send(json!({"ev": "pick", "id": id, "at": index}));
                        }))
                }),
            ))
            .into_any_element()
    }

    /// The version under the name; a press looks for a newer one.
    fn version(&self, id: Id, props: &Props, cx: &Context<Self>) -> AnyElement {
        let pill = styled(div(), "small").id("version").mt(px(10.)).flex().items_center().gap(px(6.)).h(px(22.)).px(px(9.))
            .rounded_full().bg(veil(0.09)).text_size(px(11.5)).text_color(theme::TEXT).child(props.t.clone());
        if props.tip.is_empty() {
            return pill.into_any_element();
        }
        let mark = if props.busy { turning(12., theme::LANTERN) } else { icon("refresh", 12., theme::MUTED) };
        tip(pill, &props.tip).cursor_pointer().hover(|style| style.bg(veil(0.18))).child(mark)
            .on_click(cx.listener(move |this, _: &ClickEvent, _, _| this.click(id)))
            .into_any_element()
    }

    /// The look of the game's version; while the update has something to say, that is there instead: the menu
    /// stays where it is.
    fn under_version(&self, props: &Props) -> Div {
        let fit = self.fit.get();
        let line = styled(div(), "small").mt(px(6.)).max_w(px(fit.side() - fit.wide(20., 36.))).text_center();
        if props.hint.is_empty() {
            return line.text_size(px(11.)).text_color(theme::MUTED);
        }
        line.text_size(px(12.)).text_color(colour(&props.fg)).line_clamp(3)
    }

    fn banner(&self, node: &Node, cx: &Context<Self>) -> AnyElement {
        let words = |element, part, text: &SharedString| self.words(element, (node.id, part), text.clone(), vec![], cx);
        let fit = self.fit.get();
        let side = px(fit.margin(34.));
        div().relative().w_full().h(px(fit.tall(160., 236.))).overflow_hidden().rounded_t(px(12.))
            .child(img(self.banner.clone()).absolute().size_full().object_fit(ObjectFit::Cover).rounded_t(px(11.)))
            .child(div().absolute().size_full().rounded_t(px(11.)).bg(linear_gradient(
                90.,
                linear_color_stop(fade(theme::INK, 0.78), 0.),
                linear_color_stop(fade(theme::INK, 0.), 0.62),
            )))
            .child(div().absolute().left_0().right_0().bottom_0().h(px(110.)).bg(linear_gradient(
                0.,
                linear_color_stop(theme::CARD, 0.),
                linear_color_stop(fade(theme::CARD, 0.), 1.),
            )))
            .child(
                div().absolute().left(side).right(side).bottom(px(22.)).flex().flex_col().gap(px(4.))
                    .child(words(styled(div(), "small_bold").text_color(theme::GOLD), 0, &node.props.info))
                    .child(words(styled(div(), "banner").text_color(theme::hex(0xfaf5ec)), 1, &node.props.t)),
            )
            .into_any_element()
    }

    fn status(&self, node: &Node) -> AnyElement {
        let (id, props) = (node.id, &node.props);
        let state = colour(&props.state);
        let element = div().id(id).relative().flex().flex_none().items_center().justify_center().size(px(36.)).rounded(px(9.))
            .bg(veil(0.045)).border_1().border_color(veil(0.07)).hover(|style| style.bg(veil(0.10)).border_color(veil(0.18)))
            .child(self.noted(id))
            .child(icon(&props.icon, 19., theme::hex(0xcfc7dc)));
        let badge = div().absolute().right(px(-3.)).bottom(px(-3.)).size(px(13.)).rounded_full().bg(theme::INK).flex()
            .items_center().justify_center();
        let badge = if props.busy {
            badge.child(turning(11., theme::LANTERN))
        } else {
            badge.child(div().size(px(8.)).rounded_full().bg(state))
        };
        tip(element, &props.tip).child(badge).into_any_element()
    }

    fn line(&self, node: &Node, cx: &Context<Self>) -> AnyElement {
        let props = &node.props;
        let mark = if props.busy {
            turning(14., theme::LANTERN).into_any_element()
        } else {
            div().size(px(8.)).rounded_full().bg(colour(&props.state)).into_any_element()
        };
        styled(div(), "small").flex().w_full().gap(px(8.)).text_color(if props.state == "dim" { theme::MUTED } else { theme::TEXT })
            .child(div().h(px(18.5)).w(px(14.)).flex().flex_none().items_center().justify_center().child(mark))
            .child(self.words(div().flex_1().min_w_0(), (node.id, 0), props.t.clone(), vec![], cx))
            .into_any_element()
    }

    fn gem(&self, node: &Node, cx: &Context<Self>) -> AnyElement {
        let (id, props) = (node.id, &node.props);
        if !props.pick {
            return div().h(px(21.)).w(px(8.)).flex().flex_none().items_center()
                .child(div().size(px(5.)).rounded_full().bg(colour(&props.fg))).into_any_element();
        }
        let on = props.on;
        div().id(id).flex().flex_none().items_center().justify_center().size(px(18.)).rounded_full().border_1().cursor_pointer()
            .border_color(if on { theme::LANTERN.into() } else { veil(0.35) })
            .when(on, |ring| ring.child(div().size(px(9.)).rounded_full().bg(theme::LANTERN)))
            .on_click(cx.listener(move |this, _: &ClickEvent, _, _| this.click(id)))
            .into_any_element()
    }

    fn bar(&self, node: &Node) -> AnyElement {
        let (width, part) = (node.props.w.max(80.), node.props.v.number().clamp(0., 1.));
        div().relative().w(px(width)).h(px(7.)).flex_none().rounded_full().bg(veil(0.09))
            .child(div().absolute().left_0().top_0().bottom_0().w(px(width * part)).rounded_full().bg(linear_gradient(
                90.,
                linear_color_stop(theme::LANTERN_DEEP, 0.),
                linear_color_stop(theme::LANTERN, 1.),
            )))
            .into_any_element()
    }

    // ---- over the page ---------------------------------------------------------------------------

    fn panel(&self) -> Div {
        div().rounded(px(14.)).bg(theme::CARD_HIGH).border_1().border_color(veil(0.14)).max_h_full().overflow_hidden()
            .shadow(vec![shadow(fade(theme::INK, 0.8), 18., 60.)])
    }

    fn dialog(&self, node: &Node, cx: &Context<Self>) -> AnyElement {
        let id = node.id;
        let page = self.fit.replace(self.fit.get().over_all());
        let content = self.within(Some(id), || self.kids(node, cx)).occlude();
        self.fit.set(page);
        let panel = self.panel().max_w(px(740.));
        // A low window shows a part of a tall one, and the wheel the rest.
        let panel = if page.low() {
            panel.flex().flex_col().child(div().id(("content", id)).min_h_0().overflow_y_scroll().child(content))
        } else {
            panel.child(content)
        };
        let panel = self.arrive(panel, ("dialog", id), 16.);
        div().absolute().inset_0().occlude().bg(theme::scrim()).flex().items_center().justify_center().p(px(self.fit.get().margin(40.)))
            .on_mouse_down(MouseButton::Left, |_, _, cx| cx.stop_propagation())
            .child(panel)
            .into_any_element()
    }

    fn question(&self, question: &Question, cx: &Context<Self>) -> AnyElement {
        let mark = match question.look.as_str() {
            "error" => ("caution", theme::BAD),
            "warning" => ("caution", theme::CAUTION),
            "question" => ("question", theme::LANTERN),
            _ => ("info", theme::LANTERN),
        };
        let last = question.buttons.len() - 1;
        let buttons = question.buttons.iter().enumerate().map(|(index, text)| {
            let button = styled(div().id(index), "tab").flex().items_center().justify_center().h(px(36.)).min_w(px(92.)).px(px(18.))
                .rounded(px(8.)).border_1().cursor_pointer().whitespace_nowrap().child(text.clone());
            let button = if index == last {
                button.bg(theme::LANTERN_DEEP).border_color(fade(theme::LANTERN, 0.5)).text_color(theme::hex(0xffffff))
                    .hover(|style| style.bg(theme::hex(0x7a66da)))
            } else {
                button.bg(veil(0.05)).border_color(veil(0.12)).text_color(theme::TEXT).hover(|style| style.bg(veil(0.12)))
            };
            button.on_click(cx.listener(move |this, _: &ClickEvent, window, cx| this.answer(index, window, cx)))
        });
        let words = |element, part, text: &SharedString| {
            self.within(Some(QUESTION), || self.words(element, (QUESTION, part), text.clone(), vec![], cx))
        };
        let panel = self.panel().w(px(500.)).max_w_full().p(px(24.)).flex().flex_col()
            .child(
                div().flex().gap(px(16.)).min_h_0()
                    .child(div().flex().flex_none().items_center().justify_center().size(px(38.)).rounded_full().bg(fade(mark.1, 0.14))
                        .child(icon(mark.0, 21., mark.1)))
                    .child(
                        div().flex_1().min_w_0().flex().flex_col()
                            .child(words(styled(div(), "h2").text_color(theme::hex(0xfaf5ec)), 0, &question.title))
                            .child(div().relative().mt(px(6.)).child(
                                styled(div().id("text"), "body").max_h(px(380.)).overflow_y_scroll()
                                    .track_scroll(question.scroll.handle()).text_color(theme::TEXT)
                                    .child(words(div(), 1, &question.text)),
                            ).child(glide(&question.scroll, true))),
                    ),
            )
            .child(div().flex().justify_end().gap(px(10.)).mt(px(22.)).children(buttons));
        let panel = self.arrive(panel, ("question", question.id), 16.);
        div().absolute().inset_0().occlude().bg(theme::scrim()).flex().items_center().justify_center().p(px(self.fit.get().margin(40.)))
            .track_focus(&question.focus)
            .on_key_down(cx.listener(move |this, event: &KeyDownEvent, window, cx| {
                match event.keystroke.key.as_str() {
                    "escape" => this.answer(0, window, cx),
                    "enter" => this.answer(last, window, cx),
                    _ => return,
                }
                cx.stop_propagation();
            }))
            .child(panel)
            .into_any_element()
    }

    /// Escape closes the topmost thing that has a way out: a dropdown, then a dialog of the launcher's.
    fn escape(&mut self, cx: &mut Context<Self>) {
        if self.open.take().is_none()
            && let Some(id) = self.nodes.values().filter(|node| node.kind == "dialog").map(|node| node.id).max()
        {
            self.link.send(json!({"ev": "key", "id": id, "key": "Escape"}));
        }
        cx.notify();
    }
}

/// The echoes have a reason to move: PLAY is pointed at or was pressed.
pub struct Called;

impl gpui::EventEmitter<Called> for Launcher {}

impl Render for Launcher {
    fn render(&mut self, window: &mut Window, cx: &mut Context<Self>) -> impl IntoElement {
        #[cfg(feature = "pictures")]
        let begun = Instant::now();
        self.focused_field = self.fields.iter().find(|(_, field)| field.read(cx).focus.is_focused(window)).map(|(id, _)| *id);
        self.texts.begin();
        self.fit.set(Fit::new(window.viewport_size()));
        let content = match self.nodes.get(&0) {
            Some(root) => self.kids(root, cx).size_full(),
            // The logic takes a moment to start: the night is there already.
            None => div().size_full().flex().items_center().justify_center().pl(px(self.fit.get().side())).child(turning(34., theme::LANTERN)),
        };
        #[cfg(feature = "pictures")]
        crate::night::frames::count("page drawn", begun);
        let capture = self.capture;
        styled(div().id("launcher"), "body")
            .track_focus(&self.keys)
            .size_full()
            .text_color(theme::TEXT)
            .capture_key_down(cx.listener(move |this, event: &KeyDownEvent, window, cx| {
                if capture {
                    // An input of the Controls page waits: the launcher's logic reads the keyboard itself.
                    return cx.stop_propagation();
                }
                match event.keystroke.key.as_str() {
                    "tab" if this.questions.is_empty() => {
                        if event.keystroke.modifiers.shift { window.focus_prev(cx) } else { window.focus_next(cx) }
                        cx.stop_propagation();
                    }
                    "escape" if this.questions.is_empty() => this.escape(cx),
                    "c" if event.keystroke.modifiers.control && this.focused_field.is_none() => {
                        if this.copy_marked(cx) {
                            cx.stop_propagation();
                        }
                    }
                    "a" if event.keystroke.modifiers.control && this.focused_field.is_none() => {
                        this.texts.all(this.log_lines());
                        cx.stop_propagation();
                        cx.notify();
                    }
                    _ => {}
                }
            }))
            .capture_any_mouse_down(cx.listener(|this, event: &MouseDownEvent, _, cx| {
                if event.button == MouseButton::Left && !event.modifiers.shift && this.texts.clear() {
                    cx.notify();
                }
            }))
            .on_mouse_move(cx.listener(|this, event: &MouseMoveEvent, _, cx| {
                if let Some(id) = this.dragging {
                    if event.pressed_button == Some(MouseButton::Left) {
                        this.slide(id, event.position.x, cx);
                    } else {
                        this.dragging = None;
                    }
                }
            }))
            .on_mouse_up(MouseButton::Left, cx.listener(|this, _, _, _| this.dragging = None))
            .when(capture, |element| {
                element.child(canvas(|_, _, _| (), {
                    let link = self.link.clone();
                    move |_, _, window: &mut Window, _: &mut App| {
                        window.on_mouse_event(move |event: &gpui::ScrollEvent, phase, _, cx| {
                            if phase == gpui::DispatchPhase::Capture {
                                let delta = f32::from(event.delta.pixel_delta(px(40.)).y);
                                link.send(json!({"ev": "wheel", "delta": delta}));
                                cx.stop_propagation();
                            }
                        });
                    }
                }).absolute().size_full())
            })
            .when(self.texts.held().is_some(), |element| element.child(self.marking(cx)))
            .child(content)
            .children(self.questions.last().map(|question| self.question(question, cx)))
    }
}
