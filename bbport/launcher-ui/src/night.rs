//! The picture of the night at the foot of the side column, and what lives in it: fog over the ground, the
//! lantern's flicker, the glow around the moon, and blood echoes, the wisps that rise from the dead. The
//! pointer stirs them. While it rests on PLAY they leave the lantern and stream into the button.
//!
//! Nothing here keeps state another part needs, and nothing moves while the window is in the background, so
//! the launcher costs a running game nothing.

use gpui::{
    Bounds, BoxShadow, Context, Corners, Hsla, Image, ImageFormat, PathBuilder, Pixels, Point, Window, canvas, div, fill, img,
    linear_color_stop, linear_gradient, point, prelude::*, px, size,
};
use std::{cell::Cell, rc::Rc, sync::Arc, time::Instant};

use crate::fit::Fit;
use crate::theme::{self, fade, hex};

/// The picture (launcher/art/side-skyline.png) and where things are in it.
const PICTURE: (f32, f32) = (640., 1054.);
const LANTERN: (f32, f32) = (96., 866.);
const MOON: (f32, f32, f32) = (515., 513., 100.);

const WISPS: usize = 34;
const TRAIL: usize = 7;
const STREAM: usize = 26;
/// The lines of an echo's tail.
const TAIL: usize = 22;

/// What the parts of the window tell the effect.
#[derive(Clone, Default)]
pub struct Stage {
    pub animate: Rc<Cell<bool>>,
    /// The pointer rests on PLAY.
    pub calling: Rc<Cell<bool>>,
    pub play: Rc<Cell<Bounds<Pixels>>>,
    /// PLAY was pressed: when.
    pub pressed: Rc<Cell<Option<Instant>>>,
}

/// How often the parts are drawn and how long that takes, once a second: only in the builds for pictures and
/// measurements.
#[cfg(feature = "pictures")]
pub mod frames {
    use std::{cell::RefCell, collections::BTreeMap, time::Instant};

    thread_local!(static SEEN: RefCell<(Option<Instant>, BTreeMap<&'static str, (u32, f32)>)> = const { RefCell::new((None, BTreeMap::new())) });

    thread_local!(static BEGUN: std::cell::Cell<Option<Instant>> = const { std::cell::Cell::new(None) });

    /// The whole frame, from its first part's render to its last one's paint: all our work, without the wait
    /// for the graphics card.
    pub fn begin() {
        BEGUN.set(Some(Instant::now()));
    }

    pub fn end() {
        if let Some(begun) = BEGUN.take() {
            let page = SEEN.with_borrow_mut(|(_, parts)| parts.remove("page drawn")).is_some();
            count(if page { "frame with the page" } else { "frame" }, begun);
        }
    }

    /// Counts one drawing of PART, which began at START.
    pub fn count(part: &'static str, start: Instant) {
        SEEN.with_borrow_mut(|(since, parts)| {
            let entry = parts.entry(part).or_default();
            *entry = (entry.0 + 1, entry.1 + start.elapsed().as_secs_f32() * 1000.);
            if since.get_or_insert_with(Instant::now).elapsed().as_secs_f32() >= 1. {
                let line: Vec<_> = parts.iter().map(|(part, (times, spent))| format!("{part} {times} x {:.2} ms", spent / *times as f32)).collect();
                eprintln!("frames {}", line.join(", "));
                (*since, *parts) = (None, BTreeMap::new());
            }
        });
    }
}

/// Small steady random numbers: the same wisps on every start.
struct Dice(u32);

impl Dice {
    fn roll(&mut self, low: f32, high: f32) -> f32 {
        self.0 ^= self.0 << 13;
        self.0 ^= self.0 >> 17;
        self.0 ^= self.0 << 5;
        low + (high - low) * (self.0 as f32 / u32::MAX as f32)
    }
}

#[derive(Clone)]
struct Wisp {
    trail: [(f32, f32); TRAIL],
    speed: (f32, f32),
    rise: f32,
    phase: f32,
    size: f32,
    age: f32,
    life: f32,
    warm: bool,
}

pub struct Night {
    picture: Arc<Image>,
    stage: Stage,
    wisps: Vec<Wisp>,
    dice: Dice,
    start: Instant,
    last: Instant,
    step: f32,
    height: f32,
    /// The side column's.
    width: f32,
}

fn glow(window: &mut Window, x: f32, y: f32, radius: f32, blur: f32, colour: Hsla) {
    let bounds = Bounds::new(point(px(x - radius), px(y - radius)), size(px(radius * 2.), px(radius * 2.)));
    let shadow = BoxShadow {
        color: colour,
        offset: point(px(0.), px(0.)),
        blur_radius: px(blur),
        spread_radius: px(0.),
        inset: false,
    };
    window.paint_drop_shadows(bounds, Corners::all(px(radius)), &[shadow]);
}

fn dot(window: &mut Window, x: f32, y: f32, radius: f32, colour: Hsla) {
    let bounds = Bounds::new(point(px(x - radius), px(y - radius)), size(px(radius * 2.), px(radius * 2.)));
    window.paint_quad(fill(bounds, colour).corner_radii(px(radius)));
}

impl Night {
    pub fn new(stage: Stage, window: &mut Window, cx: &mut Context<Self>) -> Self {
        cx.observe_window_activation(window, |_, _, cx| cx.notify()).detach();
        let bytes = include_bytes!("../../launcher/art/side-skyline.png").to_vec();
        let now = Instant::now();
        let mut night = Self {
            picture: Arc::new(Image::from_bytes(ImageFormat::Png, bytes)),
            stage,
            wisps: Vec::new(),
            dice: Dice(0x9E37_79B9),
            start: now,
            last: now,
            step: 0.,
            height: 780.,
            width: Fit::new(window.viewport_size()).side(),
        };
        night.wisps = (0..WISPS).map(|_| night.rise(true)).collect();
        night
    }

    /// A place in the picture, in the column's coordinates.
    fn place(&self, x: f32, y: f32) -> (f32, f32) {
        let scale = self.width / PICTURE.0;
        (x * scale, self.height - (PICTURE.1 - y) * scale)
    }

    fn rise(&mut self, first: bool) -> Wisp {
        let (lantern, width) = (self.place(LANTERN.0, LANTERN.1), self.width);
        let dice = &mut self.dice;
        let from_lantern = dice.roll(0., 1.) < 0.35;
        let (x, y) = if from_lantern {
            (lantern.0 + dice.roll(-7., 7.), lantern.1 + dice.roll(-8., 10.))
        } else {
            (dice.roll(-8., width + 8.), self.height - dice.roll(4., 180.))
        };
        let life = dice.roll(5., 11.);
        Wisp {
            trail: [(x, y); TRAIL],
            speed: (0., 0.),
            rise: dice.roll(15., 38.),
            phase: dice.roll(0., 6.28),
            size: dice.roll(0.7, 1.7),
            age: if first { dice.roll(0., life) } else { 0. },
            life,
            warm: dice.roll(0., 1.) < 0.28,
        }
    }

    fn advance(&mut self, pointer: (f32, f32), dt: f32) {
        let time = self.start.elapsed().as_secs_f32();
        // The trail is a wisp's last places, one every 1/30 s.
        self.step += dt;
        let drop = self.step >= 1. / 30.;
        if drop {
            self.step = 0.;
        }
        let ending: Vec<usize> = (0..self.wisps.len()).filter(|&i| {
            let wisp = &mut self.wisps[i];
            wisp.age += dt;
            let (x, y) = wisp.trail[0];
            let sway = 11. * (y * 0.021 + wisp.phase + time * 0.6).sin() + 6. * (time * 1.35 + wisp.phase * 2.3).sin();
            let mut wanted = (sway, -wisp.rise);
            let (dx, dy) = (x - pointer.0, y - pointer.1);
            let distance = (dx * dx + dy * dy).sqrt().max(1.);
            if distance < 120. {
                // Round the pointer, and a little away from it.
                let pull = (1. - distance / 120.).powi(2) * 150.;
                wanted.0 += (-dy / distance * 0.9 + dx / distance * 0.45) * pull;
                wanted.1 += (dx / distance * 0.9 + dy / distance * 0.45) * pull;
            }
            let ease = 1. - (-dt * 4.).exp();
            wisp.speed.0 += (wanted.0 - wisp.speed.0) * ease;
            wisp.speed.1 += (wanted.1 - wisp.speed.1) * ease;
            if drop {
                wisp.trail.copy_within(0..TRAIL - 1, 1);
            }
            wisp.trail[0] = (x + wisp.speed.0 * dt, y + wisp.speed.1 * dt);
            wisp.age >= wisp.life || y < 210.
        }).collect();
        for i in ending {
            self.wisps[i] = self.rise(false);
        }
    }
}

impl Render for Night {
    fn render(&mut self, window: &mut Window, _cx: &mut Context<Self>) -> impl IntoElement {
        let moving = self.stage.animate.get() && window.is_window_active();
        #[cfg(feature = "pictures")]
        frames::count("night", Instant::now());
        let (height, now) = (f32::from(window.viewport_size().height), Instant::now());
        let width = Fit::new(window.viewport_size()).side();
        if (width - self.width).abs() > 0.5 {
            let wider = width / self.width;
            self.width = width;
            for wisp in &mut self.wisps {
                wisp.trail.iter_mut().for_each(|place| place.0 *= wider);
            }
        }
        if (height - self.height).abs() > 0.5 {
            let moved = height - self.height;
            self.height = height;
            for wisp in &mut self.wisps {
                wisp.trail.iter_mut().for_each(|place| place.1 += moved);
            }
        }
        if moving {
            let pointer = window.mouse_position();
            let dt = now.duration_since(self.last).as_secs_f32().min(0.05);
            self.advance((f32::from(pointer.x), f32::from(pointer.y)), dt);
            window.request_animation_frame();
        }
        self.last = now;

        let time = self.start.elapsed().as_secs_f32();
        let (lantern, moon) = (self.place(LANTERN.0, LANTERN.1), self.place(MOON.0, MOON.1));
        let moon_radius = MOON.2 * width / PICTURE.0;
        let wisps = self.wisps.clone();
        let art_height = PICTURE.1 * width / PICTURE.0;
        div()
            .absolute()
            .left_0()
            .top_0()
            .bottom_0()
            .w(px(width))
            .overflow_hidden()
            .bg(hex(0x0d0b18))
            .child(
                img(self.picture.clone()).absolute().left_0().bottom_0().w(px(width)).h(px(art_height)),
            )
            // The picture's sky goes over into the dark behind the name and the menu.
            .child(div().absolute().left_0().right_0().bottom(px(art_height * (1. - 210. / 494.))).h(px(art_height * 212. / 494.)).bg(linear_gradient(
                180.,
                linear_color_stop(hex(0x0d0b18), 0.),
                linear_color_stop(fade(hex(0x0d0b18), 0.), 1.),
            )))
            // In a low window the picture reaches up behind the menu: it stays dark there.
            .child(div().absolute().left_0().right_0().top_0().h(px(440.)).bg(linear_gradient(
                180.,
                linear_color_stop(fade(hex(0x0d0b18), 0.86), 0.45),
                linear_color_stop(fade(hex(0x0d0b18), 0.), 1.),
            )))
            .child(div().absolute().left_0().right_0().bottom_0().h(px(90.)).bg(linear_gradient(
                0.,
                linear_color_stop(fade(theme::INK, 0.75), 0.),
                linear_color_stop(fade(theme::INK, 0.), 1.),
            )))
            .child(
                canvas(
                    |_, _, _| (),
                    move |bounds, _, window, _| {
                        let top = f32::from(bounds.top());
                        let breath = 0.5 + 0.5 * (time * 0.55).sin();
                        glow(window, moon.0, top + moon.1, moon_radius, 34. + 10. * breath, fade(theme::MOON, 0.16 + 0.10 * breath));
                        // Fog: wide soft banks that drift at their own pace.
                        for i in 0..6 {
                            let n = i as f32;
                            let span = width + 320.;
                            let x = (n * 137. + time * (5. + n * 1.7)) % span - 160.;
                            let y = top + height - 36. - (n * 31.) % 120. + 5. * (time * 0.3 + n).sin();
                            let bank = Bounds::new(point(px(x - 95.), px(y - 11.)), size(px(190.), px(22.)));
                            let shadow = BoxShadow {
                                color: fade(hex(0xb9b2d8), 0.075 + 0.03 * (time * 0.4 + n * 2.).sin()),
                                offset: point(px(0.), px(0.)),
                                blur_radius: px(34.),
                                spread_radius: px(0.),
                                inset: false,
                            };
                            window.paint_drop_shadows(bank, Corners::all(px(11.)), &[shadow]);
                        }
                        let flicker = 0.75 + 0.14 * (time * 7.3).sin() * (time * 2.9).sin() + 0.11 * (time * 1.7).sin();
                        glow(window, lantern.0, top + lantern.1, 9., 26., fade(theme::LANTERN, 0.55 * flicker));
                        glow(window, lantern.0, top + lantern.1, 3., 9., fade(hex(0xf4f0ff), 0.65 * flicker));
                        for wisp in &wisps {
                            let part = wisp.age / wisp.life;
                            let seen = (part * 6.).min(1.) * (1. - part).powf(1.2);
                            let colour = if wisp.warm { hex(0xffc08a) } else { hex(0xd9d0ff) };
                            for (i, place) in wisp.trail.iter().enumerate().skip(1) {
                                let fading = 1. - i as f32 / TRAIL as f32;
                                dot(window, place.0, top + place.1, wisp.size * (0.35 + 0.5 * fading), fade(colour, seen * fading * 0.34));
                            }
                            let head = wisp.trail[0];
                            glow(window, head.0, top + head.1, wisp.size * 1.6, 7., fade(colour, seen * 0.55));
                            dot(window, head.0, top + head.1, wisp.size, fade(colour, seen * 0.95));
                        }
                    },
                )
                .absolute()
                .size_full(),
            )
            .child(div().absolute().top_0().bottom_0().right_0().w(px(1.)).bg(theme::veil(0.08)))
    }
}

/// The echoes on their way from the lantern into PLAY, over everything else in the window.
pub struct Echoes {
    stage: Stage,
    dice: Dice,
    flights: Vec<Flight>,
    waiting: f32,
    last: Instant,
    burst: Option<Instant>,
}

struct Flight {
    age: f32,
    life: f32,
    /// How far the path swings from the straight line, at a third and at two thirds of it.
    swing: (f32, f32),
    end: (f32, f32),
    size: f32,
    warm: bool,
}

impl Flight {
    /// The place at PART (0..1) of the way.
    fn at(&self, part: f32, from: (f32, f32), to: (f32, f32)) -> (f32, f32) {
        let rest = 1. - part;
        let blend = |a: f32, b: f32, c: f32, d: f32| {
            rest.powi(3) * a + 3. * rest * rest * part * b + 3. * rest * part * part * c + part.powi(3) * d
        };
        let (dx, end) = (to.0 - from.0, (to.0 + self.end.0, to.1 + self.end.1));
        (
            blend(from.0, from.0 + dx * 0.15, from.0 + dx * 0.72, end.0),
            blend(from.1, from.1 - 70. + self.swing.0, end.1 + self.swing.1, end.1),
        )
    }
}

impl Echoes {
    pub fn new(stage: Stage, _cx: &mut Context<Self>) -> Self {
        Self { stage, dice: Dice(0x51F1_5EED), flights: Vec::new(), waiting: 0., last: Instant::now(), burst: None }
    }

    fn launch(&mut self, life: (f32, f32)) {
        let dice = &mut self.dice;
        self.flights.push(Flight {
            age: 0.,
            life: dice.roll(life.0, life.1),
            swing: (dice.roll(-60., 40.), dice.roll(-46., 46.)),
            end: (dice.roll(-52., 52.), dice.roll(-10., 10.)),
            size: dice.roll(1., 2.3),
            warm: dice.roll(0., 1.) < 0.4,
        });
    }
}

impl Render for Echoes {
    fn render(&mut self, window: &mut Window, _cx: &mut Context<Self>) -> impl IntoElement {
        let now = Instant::now();
        let dt = now.duration_since(self.last).as_secs_f32().min(0.05);
        self.last = now;
        let play = self.stage.play.get();
        if self.stage.animate.get() && play.size.width > px(0.) {
            if self.stage.calling.get() {
                self.waiting -= dt;
                while self.waiting <= 0. && self.flights.len() < STREAM {
                    self.waiting += 0.055;
                    self.launch((0.95, 1.5));
                }
            }
            if self.burst != self.stage.pressed.get() {
                self.burst = self.stage.pressed.get();
                (0..STREAM).for_each(|_| self.launch((0.45, 0.95)));
            }
        }
        self.flights.retain_mut(|flight| {
            flight.age += dt;
            flight.age < flight.life
        });
        if !self.flights.is_empty() {
            window.request_animation_frame();
        }
        let height = f32::from(window.viewport_size().height);
        let scale = Fit::new(window.viewport_size()).side() / PICTURE.0;
        let from = (LANTERN.0 * scale, height - (PICTURE.1 - LANTERN.1) * scale);
        let centre: Point<Pixels> = play.center();
        let to = (f32::from(centre.x), f32::from(centre.y));
        // Each flight speeds up on its way: its place at the age it has, and a few moments before.
        let tails: Vec<(Vec<Point<Pixels>>, f32, f32, bool)> = self.flights.iter().map(|flight| {
            let part = flight.age / flight.life;
            let seen = (part * 7.).min(1.) * ((1. - part) * 6.).min(1.);
            let places = (0..=TAIL).map(|back| (part - back as f32 * 0.009).max(0.)).map(|earlier| {
                let (x, y) = flight.at(earlier * earlier * (1.6 - 0.6 * earlier), from, to);
                point(px(x), px(y))
            });
            (places.collect(), flight.size, seen, flight.warm)
        }).collect();
        canvas(
            |_, _, _| (),
            move |_, _, window, _| {
                for (places, size, seen, warm) in tails {
                    let colour = if warm { hex(0xffb27a) } else { hex(0xcfc4ff) };
                    // The tail fades out behind it: the way goes from left to right.
                    let mut line = PathBuilder::stroke(px(size * 1.15));
                    line.move_to(places[0]);
                    places[1..].iter().for_each(|place| line.line_to(*place));
                    if let Ok(line) = line.build() {
                        window.paint_path(line, linear_gradient(
                            90.,
                            linear_color_stop(fade(colour, 0.), 0.),
                            linear_color_stop(fade(colour, seen * 0.8), 1.),
                        ));
                    }
                    let (x, y) = (f32::from(places[0].x), f32::from(places[0].y));
                    glow(window, x, y, size * 1.8, 10., fade(colour, seen * 0.7));
                    dot(window, x, y, size * 1.05, fade(hex(0xfff8f0), seen * 0.95));
                }
                #[cfg(feature = "pictures")]
                frames::end();
            },
        )
        .absolute()
        .size_full()
    }
}
