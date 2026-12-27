#![cfg_attr(windows, windows_subsystem = "windows")]
mod chat;
mod companion;
mod controls;
mod messages;

mod backend;
mod orbit;
mod splash;

use gpui_kit::*;
use splash::Splash;

fn main() {
    gpui_kit::application()
        .with_assets(gpui_kit::assets::Assets)
        .run(|cx| {
            gpui_kit::init(cx);
            component::Theme::change(component::ThemeMode::Dark, None, cx);
            cx.on_window_closed(|cx, _| {
                if cx.windows().is_empty() {
                    cx.quit();
                }
            })
            .detach();
            let bounds = Bounds::centered(None, size(px(263.), px(308.)), cx);
            let options = WindowOptions {
                window_bounds: Some(WindowBounds::Windowed(bounds)),
                titlebar: Some(TitlebarOptions {
                    title: Some("SEVEN".into()),
                    appears_transparent: true,
                    ..Default::default()
                }),
                is_resizable: false,
                ..Default::default()
            };
            gpui_kit::open_window(options, cx, |_, cx| cx.new(Splash::new)).detach_and_log_err(cx);
            cx.activate(true);
        });
}
