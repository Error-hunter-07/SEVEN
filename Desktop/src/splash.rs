use crate::backend::{self, State};
use gpui_kit::{prelude::*, *};
use std::time::Instant;

pub struct Splash {
    session: Option<backend::Session>,
    state: State,
    animate: bool,
    start: Instant,
    ready: Option<Instant>,
}

impl Splash {
    pub fn new(cx: &mut Context<Self>) -> Self {
        let (events, session) = backend::start();
        cx.spawn(async move |view, cx| {
            while let Ok(state) = events.recv().await {
                if view
                    .update(cx, |view, cx| {
                        view.state = state;
                        view.ready = (state == State::Ready).then(Instant::now);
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
            session: Some(session),
            state: State::Starting,
            animate: motion_enabled(),
            start: Instant::now(),
            ready: None,
        }
    }
}

#[cfg(windows)]
pub fn motion_enabled() -> bool {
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
pub fn motion_enabled() -> bool {
    true
}

impl Render for Splash {
    fn render(&mut self, window: &mut Window, cx: &mut Context<Self>) -> impl IntoElement {
        let mut phase = self.start.elapsed().as_secs_f32() / 1.85;
        let mut reveal = 1.;
        if self.animate && matches!(self.state, State::Starting | State::Stage(_)) {
            reveal = 0.;
        } else if self.animate
            && let Some(ready) = self.ready
        {
            // Finish the current pass at the signature dot and reveal the ring.
            let from = ready.duration_since(self.start).as_secs_f32() / 1.85;
            let distance = (0.965 - from).rem_euclid(1.);
            let t = (ready.elapsed().as_secs_f32() / (0.24 + distance * 0.52)).min(1.);
            phase = from + distance * (1. - (1. - t).powi(2));
            reveal = ((t - 0.45) / 0.55).clamp(0., 1.);
        }
        if reveal < 1. {
            window.request_animation_frame();
        }
        if reveal >= 1.
            && self.state == State::Ready
            && let Some(session) = self.session.take()
        {
            window
                .spawn(cx, async move |cx| {
                    let Ok(task) = cx.update(|_, cx| crate::chat::open(session, cx)) else {
                        return;
                    };
                    if task.await {
                        let _ = cx.update(|window, _| window.remove_window());
                    }
                })
                .detach();
        }
        let mark = crate::orbit::mark(phase, reveal);
        let label = match self.state {
            State::Starting => div()
                .italic()
                .text_size(px(13.))
                .text_color(rgb(0xc9cbd0))
                .child("STARTING…"),
            State::Stage(label) => div()
                .text_size(px(14.))
                .text_color(rgb(0xc9cbd0))
                .child(format!("{label}…")),
            State::Ready => div()
                .text_size(px(19.))
                .font_weight(FontWeight::SEMIBOLD)
                .child("SEVEN"),
            State::Failed(reason) => div()
                .flex()
                .flex_col()
                .items_center()
                .gap_2()
                .child("SEVEN is offline")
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
            .gap_1()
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
