//! Everything that scrolls: the wheel glides to where it is turned to, and a slim bar shows only while there is
//! more than fits.

use gpui::{
    Bounds, DispatchPhase, HitboxBehavior, MouseButton, MouseDownEvent, MouseMoveEvent, MouseUpEvent, Pixels, Point, ScrollDelta,
    ScrollHandle, ScrollEvent, canvas, div, fill, point, prelude::*, px, size,
};
use std::{cell::Cell, rc::Rc, time::Instant};

use crate::theme::veil;

#[derive(Clone, Default)]
pub struct Scroller {
    handle: ScrollHandle,
    /// Where the content glides to, and when it last moved on the way; None: it rests.
    way: Rc<Cell<Option<(Pixels, Instant)>>>,
    /// The bar is held: how far below its top.
    held: Rc<Cell<Option<Pixels>>>,
}

const EDGE: Pixels = px(3.);
const THICK: Pixels = px(6.);
/// How far a line of the wheel goes; Windows gives three lines for a notch.
const LINE: f32 = 34.;
/// How quickly the way that is left shrinks, per second: a notch is half done after 50 ms, and at rest after
/// a quarter of a second.
const PACE: f32 = 14.;

impl Scroller {
    /// The scroller of what HANDLE already scrolls (a list that draws only the rows in view).
    pub fn of(handle: ScrollHandle) -> Self {
        Self { handle, ..Self::default() }
    }

    pub fn handle(&self) -> &ScrollHandle {
        &self.handle
    }

    /// The launcher put the content somewhere itself: the glide does not take it back.
    pub fn rest(&self) {
        self.way.set(None);
    }

    fn go(&self, y: Pixels) {
        let y = y.clamp(-self.handle.max_offset().y, px(0.));
        self.handle.set_offset(point(px(0.), y));
        #[cfg(feature = "pictures")]
        self.seen(y);
    }

    /// How far POSITION is above (less than nothing) or below the part in view.
    pub fn past(&self, position: Point<Pixels>) -> Pixels {
        let view = self.handle.bounds();
        (position.y - view.top()).min(px(0.)) + (position.y - view.bottom()).max(px(0.))
    }

    /// Moves the content at once.
    pub fn push(&self, down: Pixels) {
        self.rest();
        self.go(self.handle.offset().y - down);
    }

    /// For tests: every place on the way, with its time in microseconds.
    #[cfg(feature = "pictures")]
    fn seen(&self, y: Pixels) {
        let now = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap_or_default();
        eprintln!("scroll {} {}", now.as_micros(), f32::from(y));
    }

    /// One step of the glide.
    fn step(&self) -> bool {
        let Some((to, last)) = self.way.get() else { return false };
        let (now, at) = (Instant::now(), self.handle.offset().y);
        let part = 1. - (-now.duration_since(last).as_secs_f32().min(0.05) * PACE).exp();
        let to = to.clamp(-self.handle.max_offset().y, px(0.));
        if (to - at).abs() < px(0.6) {
            self.go(to);
            self.way.set(None);
        } else {
            self.go(at + (to - at) * part);
            self.way.set(Some((to, now)));
        }
        true
    }

    /// The bar's place in BOUNDS; None while everything fits.
    fn thumb(&self, bounds: Bounds<Pixels>) -> Option<Bounds<Pixels>> {
        let more = self.handle.max_offset().y;
        if more <= px(1.) {
            return None;
        }
        let room = bounds.size.height - EDGE * 2.;
        let length = (room * (bounds.size.height / (bounds.size.height + more))).max(px(36.));
        let top = bounds.top() + EDGE + (room - length) * (-self.handle.offset().y / more);
        Some(Bounds::new(point(bounds.right() - THICK - EDGE, top), size(THICK, length)))
    }
}

/// CONTENT in a page of its own scroller. ACTIVE: the wheel is the page's (no dropdown is open).
pub fn scroller(scroller: &Scroller, id: u64, active: bool, content: gpui::Div) -> gpui::Div {
    let view = div().id(("scroll", id)).size_full().overflow_y_scroll().track_scroll(&scroller.handle).child(content);
    div().relative().size_full().min_h_0().child(view).child(glide(scroller, active))
}

/// The wheel and the bar of what SCROLLER scrolls. It lies over that, in the same (relative) parent; its place
/// is given (top_0, left_0): without one it lay below the content, where no wheel turns.
pub fn glide(scroller: &Scroller, active: bool) -> impl IntoElement + use<> {
    let (page, bar) = (scroller.clone(), scroller.clone());
    canvas(
        move |bounds, window, _| {
            if page.step() {
                window.request_animation_frame();
            }
            (window.insert_hitbox(bounds, HitboxBehavior::Normal), page.thumb(bounds))
        },
        move |bounds, (hitbox, thumb), window, _| {
            let view = window.current_view();
            if let Some(thumb) = thumb {
                let near = bar.held.get().is_some() || thumb.dilate(px(8.)).contains(&window.mouse_position());
                window.paint_quad(fill(thumb, veil(if near { 0.36 } else { 0.16 })).corner_radii(THICK / 2.));
            }
            let wheel = bar.clone();
            window.on_mouse_event(move |event: &ScrollEvent, phase, window, cx| {
                // Lines glide; a touchpad's pixels already come smoothly and stay the page's own.
                let ScrollDelta::Lines(lines) = event.delta else { return };
                if phase != DispatchPhase::Capture || !hitbox.should_handle_scroll(window) {
                    return;
                }
                if !active {
                    return cx.stop_propagation();
                }
                let from = wheel.way.get().map_or(wheel.handle.offset().y, |(to, _)| to);
                let to = (from + px(lines.y * LINE)).clamp(-wheel.handle.max_offset().y, px(0.));
                // At its end, a list leaves the wheel to the page it is on.
                if to != from {
                    wheel.way.set(Some((to, Instant::now())));
                    cx.notify(view);
                    cx.stop_propagation();
                }
            });
            let (down, moved, up) = (bar.clone(), bar.clone(), bar);
            window.on_mouse_event(move |event: &MouseDownEvent, phase, _, cx| {
                if let Some(thumb) = thumb.filter(|_| phase == DispatchPhase::Capture && event.button == MouseButton::Left)
                    && thumb.dilate(EDGE).contains(&event.position)
                {
                    down.held.set(Some(event.position.y - thumb.top()));
                    down.way.set(None);
                    cx.stop_propagation();
                }
            });
            window.on_mouse_event(move |event: &MouseMoveEvent, phase, _, cx| {
                let (Some(held), Some(thumb)) = (moved.held.get(), thumb) else { return };
                if phase == DispatchPhase::Capture {
                    let room = bounds.size.height - EDGE * 2. - thumb.size.height;
                    let part = (event.position.y - held - bounds.top() - EDGE) / room.max(px(1.));
                    moved.go(-moved.handle.max_offset().y * part.clamp(0., 1.));
                    cx.notify(view);
                    cx.stop_propagation();
                }
            });
            window.on_mouse_event(move |_: &MouseUpEvent, _, _, cx| {
                if up.held.take().is_some() {
                    cx.notify(view);
                }
            });
        },
    )
    .absolute()
    .top_0()
    .left_0()
    .size_full()
}

#[cfg(all(test, feature = "pictures"))]
mod tests {
    use super::*;
    use gpui::{Context, Render, TestAppContext, Window};

    struct Page(Scroller);

    impl Render for Page {
        fn render(&mut self, _: &mut Window, _: &mut Context<Self>) -> impl IntoElement {
            div().size_full().child(scroller(&self.0, 1, true, div().w_full().h(px(1000.))))
        }
    }

    /// A notch of the wheel over the page: it is on its way at first, and there only later. (Until 1.6.2 the
    /// glide's layer lay below the page, and the page jumped by itself.)
    #[gpui::test]
    fn a_notch_glides(cx: &mut TestAppContext) {
        let scroller = Scroller::default();
        let page = scroller.clone();
        let window = cx.open_window(size(px(300.), px(200.)), move |_, _| Page(page));
        cx.run_until_parked();
        window
            .update(cx, |_, window, cx| {
                let position = point(px(150.), px(100.));
                let delta = ScrollDelta::Lines(point(0., -3.));
                window.dispatch_event(gpui::PlatformInput::Scroll(ScrollEvent { position, delta, ..Default::default() }), cx);
            })
            .unwrap();
        cx.run_until_parked();
        let first = scroller.handle.offset().y;
        assert!(first > px(-60.), "it jumped to {first:?}");
        for _ in 0..200 {
            std::thread::sleep(std::time::Duration::from_millis(5));
            if window.update(cx, |_, window, cx| window.simulate_next_frame(cx)).unwrap() == 0 {
                break;
            }
            cx.run_until_parked();
        }
        assert_eq!(scroller.handle.offset().y, px(-3. * LINE));
        assert!(scroller.way.get().is_none(), "at rest");
    }
}
