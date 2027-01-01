use super::*;

impl Chat {
    // Reply with only the backend nonce and choice. Targets are immutable.
    pub(super) fn approval(&self, cx: &Context<Self>) -> Div {
        let risk = field(&self.progress, "risk");
        let destructive = risk == "extension.destructive";
        let mut choices = div().flex().flex_wrap().gap_1();
        for (action, label) in [
            (
                "deny",
                if risk == "turn.extend" {
                    "Stop here"
                } else {
                    "Deny"
                },
            ),
            (
                "once",
                if risk == "turn.extend" {
                    "Continue · +20"
                } else {
                    "Allow once"
                },
            ),
            ("block_site", "Block site"),
            ("session", "This session"),
            ("always", "Always"),
        ] {
            // Both public page readers share the backend's exact-host block.
            if action == "block_site"
                && !matches!(field(&self.progress, "tool"), "read_webpage" | "browse_page")
            {
                continue;
            }
            if matches!(action, "session" | "always") && self.progress["reusable"] != true {
                continue;
            }
            let id = field(&self.progress, "id").to_owned();
            choices = choices.child(chip(action, label).on_click(cx.listener(
                move |this, _, _, cx| {
                    if this.pending && field(&this.progress, "id") == id {
                        if this
                            .send
                            .try_send(json!({"kind":"approval","id":id,"decision":action}))
                            .is_ok()
                        {
                            this.progress = json!({"stage":"reviewing"});
                        }
                        cx.notify();
                    }
                },
            )));
        }
        div()
            .size_full()
            .bg(rgb(0x1c1e22))
            .text_color(rgb(0xffffff))
            .p_4()
            .flex()
            .flex_col()
            .gap_3()
            .text_sm()
            .child(
                div()
                    .text_color(rgb(if destructive { 0xff9188 } else { ACCENT }))
                    .child(match risk {
                        "turn.extend" => "Tool limit reached · 60 seconds",
                        "extension.destructive" => "Potential data loss · 60 seconds",
                        "extension.change" => "Approve change · 60 seconds",
                        "extension.read" => "One-time access · 60 seconds",
                        _ => "Permission required · 60 seconds",
                    }),
            )
            .child(div().text_lg().child(human(field(&self.progress, "tool"))))
            .child(
                div()
                    .id("permission-target")
                    .flex_1()
                    .min_h_0()
                    .overflow_y_scroll()
                    .child(field(&self.progress, "target").to_owned()),
            )
            .child(choices)
    }
}

// A separate floating window stays visible when chat is minimized or behind
// another app. Both views send decisions through the same nonce-checked handler.
struct PermissionPopup {
    owner: WeakEntity<Chat>,
    id: String,
}

impl Chat {
    pub(super) fn show_permission(&self, cx: &mut Context<Self>) {
        let id = field(&self.progress, "id").to_owned();
        let owner = cx.weak_entity();
        let options = WindowOptions {
            kind: WindowKind::Floating,
            window_bounds: Some(WindowBounds::Windowed(Bounds::centered(
                None,
                size(px(442.), px(260.)),
                cx,
            ))),
            titlebar: Some(TitlebarOptions {
                title: Some("SEVEN · Permission required".into()),
                ..Default::default()
            }),
            ..Default::default()
        };
        gpui_kit::open_window(options, cx, move |window, cx| {
            window.activate_window();
            cx.new(|cx: &mut Context<PermissionPopup>| {
                // Close stale prompts even when their parent window disappears.
                cx.spawn_in(window, async move |view, cx| {
                    loop {
                        cx.background_executor()
                            .timer(Duration::from_millis(250))
                            .await;
                        if !view
                            .update_in(cx, |popup, window, cx| {
                                let active = popup.owner.upgrade().is_some_and(|chat| {
                                    let chat = chat.read(cx);
                                    chat.pending && field(&chat.progress, "id") == popup.id
                                });
                                if !active {
                                    window.remove_window();
                                }
                                active
                            })
                            .unwrap_or(false)
                        {
                            break;
                        }
                    }
                })
                .detach();
                PermissionPopup { owner, id }
            })
        })
        .detach_and_log_err(cx);
    }
}

impl Render for PermissionPopup {
    fn render(&mut self, _: &mut Window, cx: &mut Context<Self>) -> impl IntoElement {
        let Some(chat) = self.owner.upgrade() else {
            return div();
        };
        chat.update(cx, |chat, cx| {
            if field(&chat.progress, "id") == self.id {
                chat.approval(cx)
            } else {
                div()
            }
        })
    }
}

// Manual UI smoke test with an isolated transport. No real assistant, grants
// or audio endpoint is involved, even if Allow is pressed.
#[::core::prelude::v1::test]
#[ignore = "opens two native windows"]
fn approval_preview() {
    gpui_kit::application().run(|cx| {
        gpui_kit::init(cx);
        let (send, requests) = async_channel::bounded(4);
        let (events, replies) = async_channel::unbounded();
        gpui_kit::open_window(WindowOptions::default(), cx, move |window,cx| {
            cx.new(|cx| {
                let mut chat = Chat::new(Session{send,replies},window,cx);
                chat.pending = true;
                chat
            })
        }).detach_and_log_err(cx);
        cx.spawn(async move |cx| {
            cx.background_executor().timer(Duration::from_millis(600)).await;
            events.try_send(json!({"kind":"approval","id":"demo","tool":"set_volume","target":"Preview only · Set system volume to 50%?","reusable":true})).unwrap();
            for _ in 0..100 {
                cx.background_executor().timer(Duration::from_millis(150)).await;
                if let Ok(event) = requests.try_recv() {
                    if event["kind"] == "approval" {
                        println!("Preview decision: {}",event["decision"]);
                        break;
                    }
                }
            }
            cx.update(|cx|cx.quit());
        }).detach();
    });
}
