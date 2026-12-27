//! A page that scrolls: the wheel glides to where it is turned to, and a slim bar shows only while there is
//! more than fits.

use gpui::{
    Bounds, DispatchPhase, HitboxBehavior, MouseButton, MouseDownEvent, MouseMoveEvent, MouseUpEvent, Pixels, ScrollDelta,
    ScrollHandle, ScrollEvent, canvas, div, fill, point, prelude::*, px, size,
};
use std::{cell::Cell, rc::Rc, time::Instant};

use crate::theme::veil;

#[derive(Clone, Default)]
pub struct Scroller {
    handle: ScrollHandle,
    /// Where the page glides to, and when it last moved on the way; None: it rests.
    way: Rc<Cell<Option<(Pixels, Instant)>>>,
    /// The bar is held: how far below its top.
    held: Rc<Cell<Option<Pixels>>>,
}

const EDGE: Pixels = px(3.);
const THICK: Pixels = px(6.);

impl Scroller {
    fn go(&self, y: Pixels) {
        let y = y.clamp(-self.handle.max_offset().y, px(0.));
        self.handle.set_offset(point(px(0.), y));
    }

    /// One step of the glide.
    fn step(&self) -> bool {
        let Some((to, last)) = self.way.get() else { return false };
        let (now, at) = (Instant::now(), self.handle.offset().y);
        let part = 1. - (-now.duration_since(last).as_secs_f32().min(0.05) * 20.).exp();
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
    let (page, bar) = (scroller.clone(), scroller.clone());
    let view = div().id(("scroll", id)).size_full().overflow_y_scroll().track_scroll(&scroller.handle).child(content);
    div().relative().size_full().min_h_0().child(view).child(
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
                    if phase == DispatchPhase::Capture && active && hitbox.should_handle_scroll(window) {
                        let from = wheel.way.get().map_or(wheel.handle.offset().y, |(to, _)| to);
                        let to = (from + px(lines.y * 34.)).clamp(-wheel.handle.max_offset().y, px(0.));
                        if to != from {
                            wheel.way.set(Some((to, Instant::now())));
                            cx.notify(view);
                        }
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
        .size_full(),
    )
}
