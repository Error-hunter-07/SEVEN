mod approval;
mod settings;
use settings::Mode;
mod quick;
mod voice;
use crate::companion::Companion;
use crate::{backend::Session, controls::*, messages::*};
use gpui_kit::{
    component::input::{InputEvent, Textarea, TextareaState},
    prelude::*,
    *,
};
use serde_json::{Value, json};
use std::time::{Duration, Instant};

pub fn open(session: Session, cx: &mut App) -> impl Future<Output = bool> + use<> {
    let options = WindowOptions {
        window_bounds: Some(WindowBounds::Windowed(Bounds::centered(
            None,
            size(px(920.), px(680.)),
            cx,
        ))),
        // GPUI includes the Windows frame inset even while the caption is hidden.
        window_min_size: Some(size(px(338.), px(20.))),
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

pub struct Chat {
    interaction: Mode,
    grants: Value,
    voice: voice::Voice,
    input: Entity<TextareaState>,
    send: async_channel::Sender<Value>,
    pub messages: Vec<Message>,
    scroll: ScrollHandle,
    pending: bool,
    offline: bool,
    progress: Value,
    started: Instant,
    greeting: String,
    tools: Value,
    activity: Value,
    panel: &'static str,
    busy: bool,
    note: String,
    companion: Companion,
    quick_scroll: ScrollHandle,
    animate: bool,
}

impl Chat {
    fn new(session: Session, window: &mut Window, cx: &mut Context<Self>) -> Self {
        let input = cx.new(|cx| {
            TextareaState::new(window, cx)
                .auto_grow(1, 6)
                .submit_on_enter(true)
                .placeholder("Ask SEVEN anything…")
        });
        cx.subscribe_in(&input, window, |this, _, event, window, cx| {
            if matches!(event, InputEvent::PressEnter { shift: false, .. }) {
                this.submit(window, cx);
            }
            cx.notify();
        })
        .detach();
        input.update(cx, |input, cx| input.focus(window, cx));
        let _ = session.send.try_send(json!({"kind":"hello"}));
        cx.spawn(async move |view, cx| {
            while let Ok(event) = session.replies.recv().await {
                if view
                    .update(cx, |this, cx| {
                        let approval = field(&event, "kind") == "approval";
                        this.receive(event);
                        if approval && this.pending {
                            this.show_permission(cx);
                        }
                        cx.notify();
                    })
                    .is_err()
                {
                    return;
                }
            }
            let _ = view.update(cx, |this, cx| {
                this.offline = true;
                this.voice = voice::Voice::default();
                this.pending = false;
                this.busy = false;
                cx.notify();
            });
        })
        .detach();
        cx.spawn(async move |view, cx| {
            loop {
                cx.background_executor().timer(Duration::from_secs(5)).await;
                if !view
                    .update(cx, |this, _| {
                        if !this.pending && !this.busy && !this.offline {
                            this.refresh();
                        }
                        !this.offline
                    })
                    .unwrap_or(false)
                {
                    break;
                }
            }
        })
        .detach();
        Self {
            interaction: Mode::Conversation,
            grants: Value::Null,
            input,
            voice: voice::Voice::default(),
            send: session.send,
            messages: vec![],
            pending: false,
            offline: false,
            scroll: ScrollHandle::new(),
            progress: Value::Null,
            started: Instant::now(),
            greeting: "Welcome to SEVEN".into(),
            tools: Value::Null,
            activity: Value::Null,
            panel: "",
            note: String::new(),
            busy: false,
            companion: Companion::default(),
            quick_scroll: ScrollHandle::new(),
            animate: crate::splash::motion_enabled(),
        }
    }
    fn refresh(&self) {
        let _ = self.send.try_send(json!({"kind":"activity"}));
    }
    fn receive(&mut self, event: Value) {
        match field(&event, "kind") {
            "permissions" => {
                self.tools = event["tools"].clone();
                self.grants = event;
                self.busy = false;
                self.note.clear();
            }
            "hello" => {
                self.greeting = field(&event, "greeting").into();
                self.tools = event["tools"].clone();
                self.refresh();
            }
            // Only the terminal reply creates a message and triggers speech.
            "preview" if self.pending => {
                if self.at_end() {
                    self.scroll.scroll_to_bottom();
                }
                if self.quick_scroll.offset().y + self.quick_scroll.max_offset().y < px(38.) {
                    self.quick_scroll.scroll_to_bottom();
                }
                self.progress = event;
            }
            "approval" => {
                self.panel = "";
                self.progress = event;
            }
            "progress" => self.progress = event,
            "approval_closed" if self.progress["id"] == event["id"] => {
                self.progress = json!({"stage":"reviewing"});
            }
            "activity" => {
                if !field(&event, "note").is_empty() {
                    self.note = field(&event, "note").into();
                    self.busy = false;
                }
                self.activity = event;
            }
            "resume" | "error" => {
                self.note = field(&event, "text").into();
                self.busy = false;
            }
            "reply" => {
                self.pending = false;
                if self.panel == "Permissions" {
                    self.request_permissions();
                }
                let follow = self.at_end();
                if self.voice.auto {
                    self.voice.speak(field(&event, "text"));
                }
                self.messages.push(Message::new(false, event));
                if follow {
                    self.scroll.scroll_to_bottom();
                }
                self.refresh();
            }
            _ => {}
        }
    }
    fn at_end(&self) -> bool {
        self.scroll.offset().y + self.scroll.max_offset().y < px(38.)
    }
    fn submit(&mut self, window: &mut Window, cx: &mut Context<Self>) {
        let text = self.input.read(cx).value().trim().to_owned();
        // Slash commands belong to the trusted shell, never the language model.
        if text == "/permissions" && !self.pending {
            self.input
                .update(cx, |input, cx| input.set_value("", window, cx));
            if self.companion.floating {
                self.mode(true, true, window, cx);
            }
            self.panel = "";
            self.show_permissions(window, cx);
            return;
        }
        if self.voice.listening() || self.pending || self.offline || self.busy || text.is_empty() {
            return;
        }
        if self
            .send
            .try_send(json!({"kind":"chat","text":text}))
            .is_err()
        {
            return;
        }
        // Interrupt the previous reply before starting another turn.
        if self.interaction == Mode::Sleep {
            self.interaction = Mode::Conversation;
        }
        self.voice.stop();
        self.voice.dictated = false;
        self.voice.notice.clear();
        self.messages.push(Message::new(true, json!({"text":text})));
        self.panel = "";
        self.pending = true;
        self.progress = Value::Null;
        self.started = Instant::now();
        self.input.update(cx, |input, cx| {
            input.set_value("", window, cx);
            input.focus(window, cx);
        });
        self.scroll.scroll_to_bottom();
        if self.companion.floating {
            self.mode(true, true, window, cx);
        }
        cx.notify();
    }
    fn request_permissions(&mut self) {
        self.grants = Value::Null;
        if self.pending || self.busy {
            return;
        }
        self.note.clear();
        if self.send.try_send(json!({"kind":"permissions"})).is_err() {
            self.note = "Permissions unavailable. Try reopening.".into();
        }
    }

    fn toggle(&mut self, name: &'static str, cx: &mut Context<Self>) {
        self.panel = if self.panel == name { "" } else { name };
        if self.panel == "Permissions" {
            self.request_permissions();
        }
        if matches!(self.panel, "Activity" | "Tools") && !self.pending && !self.busy {
            self.refresh();
        }
        cx.notify();
    }
    fn action(&self, label: &'static str, request: Value, cx: &Context<Self>) -> impl IntoElement {
        let id = SharedString::from(format!("{label}{}{}", request["id"], request["group"]));
        chip(id, label).when(!self.busy && !self.pending && !self.offline, |d| {
            d.on_click(cx.listener(move |this, _, _, cx| {
                if this.send.try_send(request.clone()).is_ok() {
                    this.busy = true;
                    this.note = "Working…".into();
                    cx.notify();
                }
            }))
        })
    }
    fn panel(&self, cx: &Context<Self>) -> impl IntoElement {
        let mut body = div()
            .id("panel-body")
            .overflow_y_scroll()
            .max_h(px(if self.companion.floating {
                196.
            } else if self.panel == "Permissions" {
                345.
            } else {
                235.
            }))
            .flex()
            .flex_col()
            .gap_2()
            .text_sm();
        if matches!(self.panel, "Permissions" | "Mode") {
            body = self.settings_panel(body, cx);
        } else if self.panel == "Activity" {
            let jobs = items_of(&self.activity["jobs"]);
            body = body
                .child(format!(
                    "Failed jobs   {}     ·     Running   {}",
                    jobs.len(),
                    self.activity["running"].as_u64().unwrap_or(0)
                ))
                .child(format!(
                    "Pending consolidation   {}",
                    self.activity["pending"]
                        .as_u64()
                        .map(|n| n.to_string())
                        .unwrap_or("Unavailable".into())
                ));
            for job in jobs {
                body = body
                    .child(
                        div()
                            .flex()
                            .items_center()
                            .justify_between()
                            .child(format!(
                                "{} · {} attempts",
                                field(job, "kind"),
                                job["attempts"]
                            ))
                            .child(self.action(
                                "Retry",
                                json!({"kind":"retry","id":job["id"]}),
                                cx,
                            )),
                    )
                    .child(
                        div()
                            .text_xs()
                            .text_color(rgb(MUTED))
                            .child(field(job, "error").to_owned()),
                    );
            }
            body = body
                .child(self.action("Run consolidation", json!({"kind":"sleep"}), cx))
                .child(self.action("Inspect interrupted action", json!({"kind":"resume"}), cx))
                .child(div().text_color(rgb(MUTED)).child(self.note.clone()));
        } else {
            // The panel shows only redacted outcomes. Never expose clipboard
            // text, URLs or other arguments in session activity.
            if self.panel == "Tools" {
                body = body.child(self.action(
                    "Reset tool permissions",
                    json!({"kind":"reset_permissions"}),
                    cx,
                ));
                if !self.note.is_empty() {
                    body = body.child(self.note.clone());
                }
                let recent = items_of(&self.activity["recent"]);
                if !recent.is_empty() {
                    body = body.child(div().text_color(rgb(ACCENT)).child("Recent tool activity"));
                    for row in recent.iter().take(8) {
                        let timing = row["ms"]
                            .as_u64()
                            .map(|n| format!(" · {n} ms"))
                            .unwrap_or_default();
                        body = body.child(div().flex_shrink_0().text_xs().child(format!(
                            "{} · {}{}",
                            human(field(row, "name")),
                            field(row, "status"),
                            timing
                        )));
                    }
                }
                body = body.child(div().text_color(rgb(ACCENT)).child("Available tools"));
            }
            for name in items_of(&self.tools).iter().filter_map(Value::as_str) {
                if self.panel == "Memory" && !name.contains("memory") {
                    continue;
                }
                body = body.child(div().flex_shrink_0().child(human(name)));
            }
        }
        div()
            .absolute()
            .inset_0()
            .id("overlay")
            .occlude()
            .bg(rgba(0x00000044))
            .on_click(cx.listener(|this, _, _, cx| {
                this.panel = "";
                cx.notify();
            }))
            .child(
                div()
                    .absolute()
                    .top(px(52.))
                    .right(px(16.))
                    .w(px(320.))
                    .rounded_xl()
                    .p_4()
                    .bg(rgb(0x24262b))
                    .border_1()
                    .border_color(rgb(0x41434b))
                    .id("panel")
                    .occlude()
                    .on_click(|_, _, cx| cx.stop_propagation())
                    .child(
                        div()
                            .flex()
                            .justify_between()
                            .items_center()
                            .mb_3()
                            .child(self.panel)
                            .child(chip("close-panel", "×").on_click(cx.listener(
                                |this, _, _, cx| {
                                    this.panel = "";
                                    cx.notify();
                                },
                            ))),
                    )
                    .child(body),
            )
    }
}
impl Render for Chat {
    fn render(&mut self, window: &mut Window, cx: &mut Context<Self>) -> impl IntoElement {
        // Keep confirmations reachable even when the companion is collapsed.
        if self.pending && field(&self.progress, "kind") == "approval" {
            if self.companion.floating && !self.companion.expanded {
                self.mode(true, true, window, cx);
            }
            return self.approval(cx).into_any_element();
        }
        if self.companion.floating {
            return self.quick(window, cx).into_any_element();
        }
        let small = window.bounds().size.width < px(600.) || window.bounds().size.height < px(520.);
        let empty = self.messages.is_empty();
        let active = !self.voice.listening()
            && !self.pending
            && !self.offline
            && !self.busy
            && !self.input.read(cx).value().trim().is_empty();
        let focused = self.input.focus_handle(cx).is_focused(window);
        let working =
            !self.offline && (self.busy || self.activity["running"].as_u64().unwrap_or(0) > 0);
        let header = div()
            .flex()
            .items_center()
            .gap_2()
            .px_4()
            .h(px(54.))
            .flex_shrink_0()
            .child(logo(32.))
            .child(
                div()
                    .font_weight(FontWeight::SEMIBOLD)
                    .text_sm()
                    .child("SEVEN"),
            )
            .child(div().flex_1())
            .when(!small, |d| d.child(self.settings_buttons(cx)))
            .child(div().size(px(7.)).rounded_full().bg(rgb(if self.offline {
                MUTED
            } else {
                0x59ce9b
            })))
            .child(
                div()
                    .text_xs()
                    .text_color(rgb(MUTED))
                    .child(if self.offline { "Offline" } else { "Local" }),
            )
            .child(
                chip("float", "Float").on_click(cx.listener(|this, _, window, cx| {
                    this.mode(true, false, window, cx);
                    cx.notify();
                })),
            )
            .child(
                chip("activity", if working { "◌" } else { "•••" })
                    .when(working && self.animate, |d| {
                        window.request_animation_frame();
                        d.opacity(0.7 + 0.3 * (self.started.elapsed().as_secs_f32() * 4.).cos())
                    })
                    .when(working, |d| d.text_color(rgb(ACCENT)))
                    .on_click(cx.listener(|this, _, _, cx| this.toggle("Activity", cx))),
            );
        let composer = div()
            .w_full()
            .max_w(px(740.))
            .rounded(px(20.))
            .border_1()
            .border_color(rgb(if focused { 0x995034 } else { 0x393c42 }))
            .bg(rgb(0x24262b))
            .p_3()
            .flex()
            .flex_col()
            .gap_3()
            .child(
                Textarea::new(&self.input)
                    .appearance(false)
                    .aria_label("Message SEVEN"),
            )
            .child(
                div()
                    .flex()
                    .items_center()
                    .gap_1()
                    .child(
                        chip("memory", "◇  Memory")
                            .on_click(cx.listener(|this, _, _, cx| this.toggle("Memory", cx))),
                    )
                    .child(
                        chip("tools", "⌘  Tools")
                            .on_click(cx.listener(|this, _, _, cx| this.toggle("Tools", cx))),
                    )
                    .child(div().flex_1())
                    .child(self.mic(cx))
                    .child(
                        div()
                            .id("send")
                            .size(px(34.))
                            .rounded_full()
                            .flex()
                            .justify_center()
                            .items_center()
                            .text_xl()
                            .bg(rgb(if active { ACCENT } else { 0x393c43 }))
                            .text_color(rgb(if active { 0x121315 } else { MUTED }))
                            .when(active, |d| {
                                d.cursor_pointer().hover(|s| s.bg(rgb(0xff936c))).on_click(
                                    cx.listener(|this, _, window, cx| this.submit(window, cx)),
                                )
                            })
                            .child("↑"),
                    ),
            );
        let mut content = div()
            .flex()
            .flex_col()
            .items_center()
            .flex_1()
            .min_h_0()
            .px(px(if small { 14. } else { 32. }))
            .pb_4();
        if empty {
            content = content
                .justify_center()
                .gap_3()
                .when(!small, |d| d.child(logo(104.)))
                .child(
                    div()
                        .text_size(px(if small { 21. } else { 30. }))
                        .font_weight(FontWeight::SEMIBOLD)
                        .child(self.greeting.clone()),
                )
                .child(
                    div()
                        .text_color(rgb(MUTED))
                        .mb_3()
                        .child("What’s on your mind?"),
                );
        } else {
            let mut history = div()
                .id("transcript")
                .flex_1()
                .min_h_0()
                .w_full()
                .max_w(px(760.))
                .overflow_y_scroll()
                .track_scroll(&self.scroll)
                .on_scroll(cx.listener(|_, _, _, cx| cx.notify()))
                .py_4();
            for (i, message) in self.messages.iter().enumerate() {
                history = history.child(message.render(i, window, cx, self.animate));
            }
            if self.pending {
                history =
                    history.child(progress(&self.progress, self.started, window, self.animate));
            }
            content = content.child(history).when(!self.at_end(), |d| {
                d.child(
                    chip("bottom", "↓  Latest").on_click(cx.listener(|this, _, _, cx| {
                        this.scroll.scroll_to_bottom();
                        cx.notify();
                    })),
                )
            });
        }
        content = content
            .child(composer)
            .child(self.voice_controls(cx))
            .when(small, |d| d.child(self.settings_buttons(cx)))
            .when(!small, |d| {
                d.child(
                    div()
                        .mt_2()
                        .text_xs()
                        .text_color(rgb(MUTED))
                        .child(if self.offline {
                            "Session ended. Restart SEVEN to reconnect."
                        } else if empty {
                            "Everything runs on your device."
                        } else {
                            "Enter to send    ·    Shift + Enter for a new line"
                        }),
                )
            });
        div()
            .relative()
            .size_full()
            .flex()
            .flex_col()
            .bg(rgb(0x141519))
            .text_color(rgb(0xf5f5f6))
            .child(header)
            .child(content)
            .when(!self.panel.is_empty(), |d| d.child(self.panel(cx)))
            .into_any_element()
    }
}
