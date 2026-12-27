use crate::backend::{self, State};
use gpui_kit::{prelude::*, *};
use std::time::Duration;

pub struct Splash {
    state: State,
    animate: bool,
}

impl Splash {
    pub fn new(cx: &mut Context<Self>) -> Self {
        let events = backend::start();
        cx.spawn(async move |view, cx| {
            while let Ok(state) = events.recv().await {
                if view
                    .update(cx, |view, cx| {
                        view.state = state;
                        cx.notify();
                    })
                    .is_err()
                {
                    break;
                }
            }
        })
        .detach();
        Self {
            state: State::Starting,
            animate: motion_enabled(),
        }
    }
}

#[cfg(windows)]
fn motion_enabled() -> bool {
    use windows_sys::Win32::UI::WindowsAndMessaging::{
        SPI_GETCLIENTAREAANIMATION, SystemParametersInfoW,
    };
    let mut enabled = 1i32;
    // SPI_GETCLIENTAREAANIMATION writes one Win32 BOOL.
    unsafe {
        SystemParametersInfoW(SPI_GETCLIENTAREAANIMATION, 0, (&raw mut enabled).cast(), 0);
    }
    enabled != 0
}

#[cfg(not(windows))]
fn motion_enabled() -> bool {
    true
}

impl Render for Splash {
    fn render(&mut self, _: &mut Window, _: &mut Context<Self>) -> impl IntoElement {
        let mut mark = svg()
            .data(include_bytes!("../assets/return.svg"))
            .size(px(144.))
            .text_color(rgb(0xff6028));
        if self.state == State::Starting && self.animate {
            mark = mark.with_timed_transformation(
                TimedTransformation::rotation(
                    Duration::from_millis(1460),
                    Transformation::default(),
                )
                .with_rotation_easing(Easing::EaseInOut),
            );
        }
        let label = match self.state {
            State::Starting => div()
                .italic()
                .text_size(px(15.))
                .text_color(rgb(0xc9cbd0))
                .child("STARTING…"),
            State::Ready => div()
                .text_size(px(24.))
                .font_weight(FontWeight::SEMIBOLD)
                .child("Welcome to SEVEN"),
            State::Failed(reason) => div()
                .flex()
                .flex_col()
                .items_center()
                .gap_2()
                .child("SEVEN couldn’t start or stay connected")
                .child(
                    div()
                        .text_size(px(13.))
                        .text_color(rgb(0xb6b8bf))
                        .child(reason),
                ),
        };
        div()
            .relative()
            .size_full()
            .bg(rgb(0x202226))
            .text_color(rgb(0xfafafa))
            .flex()
            .flex_col()
            .items_center()
            .justify_center()
            .gap_5()
            .child(
                div()
                    .absolute()
                    .top_0()
                    .left_0()
                    .right(px(40.))
                    .h(px(36.))
                    .on_mouse_down(MouseButton::Left, |_, window, _| window.start_window_move()),
            )
            .child(
                div()
                    .id("close")
                    .absolute()
                    .top_0()
                    .right_0()
                    .w(px(40.))
                    .h(px(36.))
                    .flex()
                    .justify_center()
                    .items_center()
                    .cursor_pointer()
                    .text_color(rgb(0xa4a6ac))
                    .hover(|style| style.bg(rgb(0xb63435)).text_color(rgb(0xffffff)))
                    .on_click(|_, window, _| window.remove_window())
                    .child("×"),
            )
            .child(mark)
            .child(div().h(px(48.)).flex().items_center().child(label))
    }
}
