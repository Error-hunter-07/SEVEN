use super::*;

impl Chat {
    pub(super) fn mode(
        &mut self,
        floating: bool,
        expanded: bool,
        window: &mut Window,
        cx: &mut Context<Self>,
    ) {
        self.panel = "";
        self.companion.show(window, floating, expanded);
        self.input.update(cx, |input, cx| {
            input.set_auto_grow(
                1,
                if !floating {
                    6
                } else if expanded {
                    3
                } else {
                    1
                },
                cx,
            );
            input.focus(window, cx);
        });
        if expanded {
            self.quick_scroll = ScrollHandle::new();
        }
        cx.notify();
    }

    pub(super) fn quick(&self, window: &mut Window, cx: &Context<Self>) -> impl IntoElement {
        let open = self.companion.expanded;
        let active = !self.voice.listening()
            && !self.pending
            && !self.busy
            && !self.offline
            && !self.input.read(cx).value().trim().is_empty();
        let mut bar = div()
            .flex()
            .items_center()
            .w_full()
            .flex_shrink_0()
            .min_h(px(58.))
            .px_2()
            .gap_1()
            .child(
                div()
                    .w(px(34.))
                    .h(px(44.))
                    .flex()
                    .items_center()
                    .justify_center()
                    .cursor_move()
                    .on_mouse_down(MouseButton::Left, |_, window, _| window.start_window_move())
                    .child(logo(30.)),
            )
            .child(
                div().flex_1().min_w_0().child(
                    Textarea::new(&self.input)
                        .appearance(false)
                        .aria_label("Ask SEVEN"),
                ),
            )
            .child(self.mic(cx))
            .child(
                div()
                    .id("quick-send")
                    .size(px(30.))
                    .rounded_full()
                    .flex()
                    .items_center()
                    .justify_center()
                    .bg(rgb(if active { ACCENT } else { 0x36383e }))
                    .text_color(rgb(if active { 0x151619 } else { MUTED }))
                    .text_lg()
                    .when(active, |d| {
                        d.cursor_pointer()
                            .on_click(cx.listener(|this, _, window, cx| this.submit(window, cx)))
                    })
                    .child(if self.pending || self.busy {
                        "…"
                    } else {
                        "↑"
                    }),
            )
            .child(
                chip("more", if open { "⌃" } else { "⌄" })
                    .text_lg()
                    .on_click(cx.listener(|this, _, window, cx| {
                        this.mode(true, !this.companion.expanded, window, cx)
                    })),
            )
            .child(
                chip("restore", "↗").text_lg().on_click(
                    cx.listener(|this, _, window, cx| this.mode(false, false, window, cx)),
                ),
            );
        if self.offline {
            bar = bar.text_color(rgb(0xf47777));
        }
        let mut root = div()
            .relative()
            .size_full()
            .flex()
            .flex_col()
            .overflow_hidden()
            .bg(rgba(0x181a20dc))
            .text_color(rgb(0xf4f4f6))
            .border_1()
            .border_color(rgb(0x484950))
            .capture_key_down(cx.listener(|this, event: &KeyDownEvent, window, cx| {
                if event.keystroke.key == "escape" {
                    cx.stop_propagation();
                    if !this.panel.is_empty() {
                        this.panel = "";
                        cx.notify();
                    } else if this.companion.expanded {
                        this.mode(true, false, window, cx);
                    }
                }
            }))
            .child(bar);
        if open {
            let tools = div()
                .flex()
                .items_center()
                .px_3()
                .pb_2()
                .gap_1()
                .flex_shrink_0()
                .child(
                    chip("mem", "Memory")
                        .on_click(cx.listener(|this, _, _, cx| this.toggle("Memory", cx))),
                )
                .child(
                    chip("tools", "Tools")
                        .on_click(cx.listener(|this, _, _, cx| this.toggle("Tools", cx))),
                )
                .child(
                    chip("jobs", "Activity")
                        .on_click(cx.listener(|this, _, _, cx| this.toggle("Activity", cx))),
                )
                .child(div().flex_1())
                .child(chip("full", "Full chat").text_color(rgb(ACCENT)).on_click(
                    cx.listener(|this, _, window, cx| this.mode(false, false, window, cx)),
                ));
            let mut result = div()
                .id("quick-result")
                .track_scroll(&self.quick_scroll)
                .overflow_y_scroll()
                .flex_1()
                .min_h_0()
                .px_4()
                .py_3()
                .border_t_1()
                .border_color(rgb(0x34363c))
                .text_sm();
            if self.offline {
                result = result.child("Session ended. Restart SEVEN to reconnect.");
            } else if self.pending {
                result = result.child(progress(&self.progress, self.started, window, self.animate));
            } else if let Some(reply) = self.messages.last() {
                result =
                    result.child(reply.render(self.messages.len() - 1, window, cx, self.animate));
            } else {
                result = result.child(
                    div()
                        .flex()
                        .flex_col()
                        .items_center()
                        .justify_center()
                        .gap_2()
                        .h_full()
                        .child(logo(56.))
                        .child("Ask a quick question")
                        .child(
                            div()
                                .text_color(rgb(MUTED))
                                .child("Enter to send   ·   Esc to collapse"),
                        ),
                );
            }
            root = root
                .child(tools)
                .child(self.settings_buttons(cx))
                .child(result)
                .child(self.voice_controls(cx));
        }
        root.when(!self.panel.is_empty(), |d| d.child(self.panel(cx)))
    }
}
