use crate::backend::Session;
use gpui_kit::{
    component::input::{Input, InputEvent, InputState},
    prelude::*,
    *,
};

pub fn open(session: Session, cx: &mut App) -> impl Future<Output = bool> + use<> {
    let options = WindowOptions {
        window_bounds: Some(WindowBounds::Windowed(Bounds::centered(
            None,
            size(px(820.), px(620.)),
            cx,
        ))),
        titlebar: Some(TitlebarOptions {
            title: Some("SEVEN".into()),
            ..Default::default()
        }),
        ..Default::default()
    };
    let task = gpui_kit::open_window(options, cx, move |window, cx| {
        cx.new(|cx| Chat::new(session, window, cx))
    });
    async move { task.await.is_ok() }
}

struct Chat {
    input: Entity<InputState>,
    send: async_channel::Sender<String>,
    messages: Vec<(bool, SharedString)>,
    pending: bool,
    offline: bool,
    scroll: ScrollHandle,
}
impl Chat {
    fn new(session: Session, window: &mut Window, cx: &mut Context<Self>) -> Self {
        let input = cx.new(|cx| InputState::new(window, cx).placeholder("Message SEVEN…"));
        cx.subscribe_in(&input, window, |this, _, event, window, cx| {
            if matches!(event, InputEvent::PressEnter { .. }) {
                this.submit(window, cx);
            }
        })
        .detach();
        input.update(cx, |input, cx| input.focus(window, cx));
        cx.spawn(async move |view, cx| {
            loop {
                let reply = session.replies.recv().await;
                let end = reply.is_err();
                if view
                    .update(cx, |this, cx| {
                        this.pending = false;
                        match reply {
                            Ok(text) => this.messages.push((false, text.into())),
                            Err(_) => this.offline = true,
                        }
                        this.scroll.scroll_to_bottom();
                        cx.notify();
                    })
                    .is_err()
                    || end
                {
                    break;
                }
            }
        })
        .detach();
        Self {
            input,
            send: session.send,
            messages: vec![],
            pending: false,
            offline: false,
            scroll: ScrollHandle::new(),
        }
    }
    fn submit(&mut self, window: &mut Window, cx: &mut Context<Self>) {
        let text = self.input.read(cx).value().trim().to_owned();
        if self.pending || self.offline || text.is_empty() {
            return;
        }
        if self.send.try_send(text.clone()).is_err() {
            self.offline = true;
            cx.notify();
            return;
        }
        self.messages.push((true, text.into()));
        self.pending = true;
        self.input.update(cx, |input, cx| {
            input.set_value("", window, cx);
            input.focus(window, cx);
        });
        self.scroll.scroll_to_bottom();
        cx.notify();
    }
}
fn logo(side: f32) -> impl IntoElement {
    svg()
        .data(include_bytes!("../assets/return.svg"))
        .size(px(side))
        .text_color(rgb(0xff702e))
}
impl Render for Chat {
    fn render(&mut self, _: &mut Window, cx: &mut Context<Self>) -> impl IntoElement {
        let muted = rgb(0x9fa5ae);
        let active = !self.pending && !self.offline;
        let history = div()
            .id("transcript")
            .flex_1()
            .min_h_0()
            .overflow_y_scroll()
            .track_scroll(&self.scroll)
            .px_8()
            .py_5()
            .children(self.messages.iter().map(|(user, text)| {
                div()
                    .mb_6()
                    .flex()
                    .flex_col()
                    .gap_2()
                    .child(
                        div()
                            .text_xs()
                            .font_weight(FontWeight::SEMIBOLD)
                            .text_color(if *user { muted } else { rgb(0xff834f) })
                            .child(if *user { "YOU" } else { "SEVEN" }),
                    )
                    .child(
                        div()
                            .text_size(px(16.))
                            .line_height(px(25.))
                            .child(text.clone()),
                    )
            }))
            .when(self.pending, |d| {
                d.child(div().text_color(muted).child("Thinking…"))
            });
        div()
            .size_full()
            .flex()
            .flex_col()
            .bg(rgb(0x191b1f))
            .text_color(rgb(0xf7f7f8))
            .child(
                div()
                    .flex()
                    .items_center()
                    .gap_2()
                    .px_6()
                    .py_3()
                    .border_b_1()
                    .border_color(rgb(0x303238))
                    .child(logo(36.))
                    .child(div().font_weight(FontWeight::SEMIBOLD).child("SEVEN"))
                    .child(div().flex_1())
                    .child(div().text_xs().text_color(muted).child(if self.offline {
                        "Session ended · Restart SEVEN"
                    } else {
                        "Local session"
                    })),
            )
            .when_else(
                self.messages.is_empty(),
                |d| {
                    d.child(
                        div()
                            .flex_1()
                            .flex()
                            .flex_col()
                            .items_center()
                            .justify_center()
                            .gap_2()
                            .child(logo(112.))
                            .child(
                                div()
                                    .text_size(px(27.))
                                    .font_weight(FontWeight::SEMIBOLD)
                                    .child("Welcome to SEVEN"),
                            )
                            .child(div().text_color(muted).child("What can I help you with?")),
                    )
                },
                |d| d.child(history),
            )
            .child(
                div()
                    .mx_6()
                    .mb_6()
                    .mt_3()
                    .p_3()
                    .rounded_xl()
                    .border_1()
                    .border_color(rgb(0x41434b))
                    .bg(rgb(0x25282e))
                    .flex()
                    .items_center()
                    .gap_3()
                    .child(
                        div()
                            .flex_1()
                            .min_w_0()
                            .child(Input::new(&self.input).appearance(false)),
                    )
                    .child(
                        div()
                            .id("send")
                            .rounded_lg()
                            .px_4()
                            .py_2()
                            .text_sm()
                            .font_weight(FontWeight::SEMIBOLD)
                            .bg(rgb(if active { 0xff7942 } else { 0x484951 }))
                            .text_color(rgb(0x17191b))
                            .when(active, |d| {
                                d.cursor_pointer().hover(|s| s.bg(rgb(0xff9061))).on_click(
                                    cx.listener(|this, _, window, cx| this.submit(window, cx)),
                                )
                            })
                            .child("Send"),
                    ),
            )
    }
}
