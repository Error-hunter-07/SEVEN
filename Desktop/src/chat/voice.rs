use super::*;

#[derive(Default, Clone, Copy, PartialEq, Eq)]
enum Phase {
    #[default]
    Idle,
    Starting,
    Listening,
    Preparing,
    Speaking,
    Finishing,
}

impl Phase {
    fn label(self) -> &'static str {
        match self {
            Self::Idle => "",
            Self::Starting => "Starting mic",
            Self::Listening => "Listening",
            Self::Preparing => "Preparing audio",
            Self::Speaking => "Speaking",
            Self::Finishing => "Finishing",
        }
    }
}

#[derive(Default)]
pub(super) struct Voice {
    sender: Option<async_channel::Sender<Value>>,
    state: Phase,
    queued_reply: Option<String>,
    pub(super) auto: bool,
    pub(super) notice: String,
}

impl Voice {
    pub(super) fn listening(&self) -> bool {
        matches!(
            self.state,
            Phase::Starting | Phase::Listening | Phase::Finishing
        )
    }
    pub(super) fn stop(&mut self) {
        self.queued_reply = None;
        if self.state == Phase::Finishing || self.state == Phase::Idle {
            return;
        }
        if let Some(tx) = &self.sender {
            let _ = tx.try_send(json!({"kind":"stop"}));
        }
        self.state = Phase::Finishing;
    }
    pub(super) fn speak(&mut self, text: &str) {
        if self.state == Phase::Finishing {
            self.queued_reply = Some(text.to_owned());
            return;
        }
        if self.state == Phase::Idle
            && let Some(tx) = &self.sender
        {
            self.notice.clear();
            if tx.try_send(json!({"kind":"speak","text":text})).is_ok() {
                self.state = Phase::Preparing;
            }
        }
    }
}

impl Chat {
    fn connect_voice(&mut self, window: &mut Window, cx: &mut Context<Self>) {
        if self.voice.sender.is_some() {
            return;
        }
        let session = crate::backend::start_voice();
        self.voice.sender = Some(session.send);
        cx.spawn_in(window, async move |view, cx| {
            while let Ok(event) = session.replies.recv().await {
                if view
                    .update_in(cx, |this, window, cx| {
                        match field(&event, "state") {
                            "phrase" => {
                                let phrase = field(&event, "text");
                                // Re-read the draft for every segment so typing during
                                // recognition never gets overwritten by stale text.
                                this.input.update(cx, |input, cx| {
                                    let mut draft = input.value().to_string();
                                    if !draft.is_empty() && !draft.ends_with(char::is_whitespace) {
                                        draft.push(' ');
                                    }
                                    draft.push_str(phrase);
                                    input.set_value(draft, window, cx);
                                });
                            }
                            "listening" if this.voice.state != Phase::Finishing => {
                                this.voice.state = Phase::Listening
                            }
                            "speaking" if this.voice.state != Phase::Finishing => {
                                this.voice.state = Phase::Speaking
                            }
                            "error" => this.voice.notice = field(&event, "text").to_owned(),
                            "idle" => {
                                this.voice.state = Phase::Idle;
                                if let Some(text) = this.voice.queued_reply.take() {
                                    this.voice.speak(&text);
                                }
                            }
                            _ => {}
                        }
                        cx.notify();
                    })
                    .is_err()
                {
                    return;
                }
            }
            let _ = view.update(cx, |this, cx| {
                this.voice = Voice {
                    notice: "Voice stopped. Click Mic to retry.".into(),
                    ..Default::default()
                };
                cx.notify();
            });
        })
        .detach();
    }

    pub(super) fn mic(&self, cx: &Context<Self>) -> Stateful<Div> {
        let active = self.voice.state != Phase::Idle;
        chip("mic", if active { "Stop" } else { "Mic" })
            .when(active, |d| d.text_color(rgb(0xff966a)))
            .on_click(cx.listener(|this, _, window, cx| {
                if this.voice.state != Phase::Idle {
                    this.voice.stop();
                } else if !this.offline && !this.pending {
                    if this.companion.floating && !this.companion.expanded {
                        this.mode(true, true, window, cx);
                    }
                    this.connect_voice(window, cx);
                    this.voice.notice.clear();
                    this.voice.state = Phase::Starting;
                    let _ = this
                        .voice
                        .sender
                        .as_ref()
                        .unwrap()
                        .try_send(json!({"kind":"listen"}));
                }
                cx.notify();
            }))
    }

    pub(super) fn voice_controls(&self, cx: &Context<Self>) -> impl IntoElement {
        let status = if self.voice.notice.is_empty() {
            self.voice.state.label()
        } else {
            &self.voice.notice
        };
        div()
            .w_full()
            .max_w(px(740.))
            .flex()
            .items_center()
            .gap_1()
            .text_xs()
            .text_color(rgb(MUTED))
            .child(
                chip(
                    "spoken",
                    if self.voice.auto {
                        "Audio on"
                    } else {
                        "Audio off"
                    },
                )
                .when(self.voice.auto, |d| d.text_color(rgb(ACCENT)))
                .on_click(cx.listener(|this, _, window, cx| {
                    this.voice.auto = !this.voice.auto;
                    if this.voice.auto {
                        this.connect_voice(window, cx);
                    } else if matches!(this.voice.state, Phase::Speaking | Phase::Preparing)
                        || this.voice.queued_reply.is_some()
                    {
                        this.voice.stop();
                    }
                    cx.notify();
                })),
            )
            .when(
                !self.messages.is_empty() && !self.pending && self.voice.state == Phase::Idle,
                |d| {
                    d.child(chip("read", "Read aloud").on_click(cx.listener(
                        |this, _, window, cx| {
                            this.connect_voice(window, cx);
                            if let Some(msg) = this.messages.last() {
                                this.voice.speak(msg.text());
                            }
                            cx.notify();
                        },
                    )))
                },
            )
            .child(div().flex_1().child(status.to_owned()))
    }
}
