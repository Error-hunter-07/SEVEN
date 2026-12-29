use super::*;

impl Chat {
    // Reply with only the backend nonce and choice. Targets are immutable.
    pub(super) fn approval(&self, cx: &Context<Self>) -> Div {
        let mut choices = div().flex().flex_wrap().gap_1();
        for (action, label) in [
            ("deny", "Deny"),
            ("once", "Once"),
            ("session", "Session"),
            ("always", "Always"),
        ] {
            if matches!(action, "session" | "always") && self.progress["reusable"] != true {
                continue;
            }
            let id = field(&self.progress, "id").to_owned();
            choices = choices.child(chip(action, label).on_click(cx.listener(
                move |this, _, _, cx| {
                    if field(&this.progress, "id") == id {
                        let _ = this
                            .send
                            .try_send(json!({"kind":"approval","id":id,"decision":action}));
                        this.progress = json!({"stage":"executing"});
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
                    .text_color(rgb(ACCENT))
                    .child("Permission required · 60 seconds"),
            )
            .child(human(field(&self.progress, "tool")))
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
