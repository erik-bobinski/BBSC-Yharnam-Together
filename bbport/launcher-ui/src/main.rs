//! The launcher's window. The launcher's logic is Python (bbport/launcher); this program shows what it
//! describes. It is also what a player starts: BLauncher.exe starts the logic, and passes on what it is
//! started with (--play, --install-update, ...) without a window.

#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod field;
mod link;
mod night;
mod scroll;
mod select;
#[cfg_attr(windows, path = "windows.rs")]
#[cfg_attr(not(windows), path = "other.rs")]
mod system;
mod theme;
mod tree;
mod view;

use futures::StreamExt as _;
use gpui::{
    App, Bounds, Context, Entity, Render, StyleRefinement, TitlebarOptions, Window, WindowBounds, WindowControlArea,
    WindowOptions, div, prelude::*, px, size, svg,
};
use raw_window_handle::{HasWindowHandle, RawWindowHandle};
use serde_json::json;
use std::{borrow::Cow, time::Instant};

use night::{Echoes, Night, Stage};
use view::{CAPTION, Launcher};

const TITLE: &str = "syan's Better Co-op";
/// The width of the minimize, maximize and close buttons, as Windows has them.
const BUTTON: f32 = 46.;

/// The whole window: the night, the launcher over it, the echoes over both, and the window's buttons.
/// Each is drawn again only when it changed itself.
struct Root {
    night: Entity<Night>,
    launcher: Entity<Launcher>,
    echoes: Entity<Echoes>,
}

impl Render for Root {
    fn render(&mut self, window: &mut Window, _: &mut Context<Self>) -> impl IntoElement {
        #[cfg(feature = "pictures")]
        night::frames::begin();
        let whole = || StyleRefinement::default().absolute().size_full();
        let button = |area: WindowControlArea, icon: &'static str| {
            let close = area == WindowControlArea::Close;
            div().id(icon).w(px(BUTTON)).h(px(CAPTION)).flex().items_center().justify_center().window_control_area(area)
                .text_color(theme::MUTED)
                .hover(|style| style.bg(if close { theme::hex(0xc4372f).into() } else { theme::veil(0.10) }))
                .child(svg().data(&theme::icon(icon)).size(px(16.)).text_color(theme::hex(0xd8d1e4)))
        };
        let zoom = if window.is_maximized() { "restore" } else { "maximize" };
        div()
            .size_full()
            .relative()
            .bg(theme::PAGE)
            .child(self.night.clone())
            .child(self.launcher.clone().cached(whole()))
            // Over the launcher: also the co-op page and a dialog can be dragged by it.
            .child(div().absolute().top_0().left_0().right(px(3. * BUTTON)).h(px(CAPTION)).window_control_area(WindowControlArea::Drag))
            .child(self.echoes.clone())
            .child(
                div().absolute().top_0().right_0().flex()
                    .child(button(WindowControlArea::Min, "minimize"))
                    .child(button(WindowControlArea::Max, zoom))
                    .child(button(WindowControlArea::Close, "close")),
            )
    }
}

fn open(attach: bool, cx: &mut App) {
    let fonts: Vec<Cow<'static, [u8]>> = vec![
        Cow::Borrowed(include_bytes!("../fonts/Inter-Regular.ttf")),
        Cow::Borrowed(include_bytes!("../fonts/Inter-Medium.ttf")),
        Cow::Borrowed(include_bytes!("../fonts/Inter-SemiBold.ttf")),
        Cow::Borrowed(include_bytes!("../fonts/CormorantGaramond-SemiBold.ttf")),
    ];
    if let Err(error) = cx.text_system().add_fonts(fonts) {
        eprintln!("the launcher's fonts could not be loaded: {error:#}"); // Windows' own stand in
    }
    field::bind_keys(cx);
    let (link, mut messages, child) = match link::connect(attach) {
        Ok(connected) => connected,
        Err(error) => {
            failed(&format!("The launcher is incomplete: {error:#}\n\nInstall it again; your saves and settings stay."));
            return cx.quit();
        }
    };
    let room = cx.primary_display().map_or(size(px(1280.), px(800.)), |display| display.bounds().size);
    let wanted = std::env::var("BB_WINDOW_SIZE").ok().and_then(|text| {
        let (width, height) = text.split_once('x')?;
        Some(size(px(width.parse().ok()?), px(height.parse().ok()?)))
    });
    let extent = wanted.unwrap_or(size(px(1240.), px(820.)).min(&size(room.width - px(40.), room.height - px(90.))));
    let options = WindowOptions {
        window_bounds: Some(WindowBounds::Windowed(Bounds::centered(None, extent, cx))),
        titlebar: Some(TitlebarOptions { title: Some(TITLE.into()), appears_transparent: true, ..Default::default() }),
        window_min_size: Some(size(px(1040.), px(640.)).min(&extent)),
        app_id: Some("syans-better-co-op".into()),
        ..Default::default()
    };
    let opening = cx.open_window(options, move |window, cx| {
        let stage = Stage::default();
        stage.animate.set(true);
        let launcher = cx.new(|cx| Launcher::new(link.clone(), stage.clone(), window, cx));
        let echoes = cx.new(|cx| Echoes::new(stage.clone(), cx));
        let night = cx.new(|cx| Night::new(stage.clone(), window, cx));
        let wake = echoes.clone();
        cx.subscribe(&launcher, move |_, _: &view::Called, cx| wake.update(cx, |_, cx| cx.notify())).detach();
        // Closing is the launcher's to do (it saves, and stops the host's server first). A second press while
        // it is at it, some seconds later, closes the window whatever it does.
        let asked = std::cell::Cell::new(None::<Instant>);
        let closing = link.clone();
        window.on_window_should_close(cx, move |_, cx| {
            if asked.get().is_some_and(|when| when.elapsed().as_secs() >= 3) {
                cx.quit();
            } else if asked.get().is_none() {
                asked.set(Some(Instant::now()));
            }
            closing.send(json!({"ev": "close"}));
            false
        });
        let shown = launcher.clone();
        window
            .spawn(cx, async move |cx| {
                while let Some(message) = messages.next().await {
                    if shown.update_in(cx, |launcher, window, cx| launcher.apply(message, window, cx)).is_err() {
                        break;
                    }
                }
                cx.update(|_, cx| cx.quit()).ok(); // the logic is gone: so is the launcher
            })
            .detach();
        if let Ok(handle) = HasWindowHandle::window_handle(window)
            && let RawWindowHandle::Win32(handle) = handle.as_raw()
        {
            system::sharp_icon(handle.hwnd.get());
        }
        cx.new(|cx| {
            cx.observe_window_activation(window, move |_: &mut Root, window, _| {
                link.send(json!({"ev": "focus", "on": window.is_window_active()}));
            })
            .detach();
            Root { night, launcher, echoes }
        })
    });
    cx.spawn(async move |cx| {
        let _child = child; // kept for as long as the window is
        if let Err(error) = opening.await {
            failed(&format!("The launcher's window could not open: {error:#}"));
            cx.update(|cx| cx.quit());
        }
    })
    .detach();
    cx.activate(true);
}

fn failed(text: &str) {
    system::message_box(TITLE, text);
}

/// Runs the logic for something that needs no window, and gives its exit code.
fn without_window(arguments: &[std::ffi::OsString]) -> i32 {
    match link::core_command().args(arguments).status() {
        Ok(status) => status.code().unwrap_or(1),
        Err(error) => {
            failed(&format!("The launcher is incomplete: {error}\n\nInstall it again; your saves and settings stay."));
            1
        }
    }
}

fn main() {
    let arguments: Vec<_> = std::env::args_os().skip(1).collect();
    let attach = arguments.first().is_some_and(|first| first == "--attach");
    if !attach && !arguments.is_empty() {
        std::process::exit(without_window(&arguments));
    }
    // What the setup starts is started again without the setup's restrictions, before a window shows.
    if !attach && system::guarded() && without_window(&["--relaunch".into()]) == 0 {
        return;
    }
    gpui_platform::application().run(move |cx| open(attach, cx));
}
