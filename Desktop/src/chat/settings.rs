use super::*;

#[derive(Clone, Copy, Default, PartialEq, Eq)]
pub(super) enum Mode {
    Sleep,
    #[default]
    Conversation,
    Talking,
}

impl Mode {
    pub(super) fn label(self) -> &'static str {
        match self {
            Self::Sleep => "Sleep",
            Self::Conversation => "Conversation",
            Self::Talking => "Talking",
        }
    }
}

impl Chat {
    pub(super) fn show_permissions(&mut self, window: &mut Window, cx: &mut Context<Self>) {
        if self.interaction == Mode::Talking {
            self.choose_mode(Mode::Conversation, window, cx);
        }
        self.toggle("Permissions", cx);
    }

    pub(super) fn settings_buttons(&self, cx: &Context<Self>) -> Div {
        div()
            .flex()
            .items_center()
            .gap_1()
            .child(
                chip(
                    "interaction-mode",
                    format!("{}  ⌄", self.interaction.label()),
                )
                .text_color(rgb(ACCENT))
                .on_click(cx.listener(|this, _, _, cx| this.toggle("Mode", cx))),
            )
            .child(
                chip("permissions", "Permissions")
                    .on_click(cx.listener(|this, _, window, cx| this.show_permissions(window, cx))),
            )
    }

    pub(super) fn settings_panel(
        &self,
        mut body: Stateful<Div>,
        cx: &Context<Self>,
    ) -> Stateful<Div> {
        if self.panel == "Mode" {
            for (mode, hint) in [
                (
                    Mode::Conversation,
                    "Type or dictate. Review before sending.",
                ),
                (
                    Mode::Talking,
                    "Mic on · Auto-send after pauses · Speak replies",
                ),
                (Mode::Sleep, "Pause voice. Mic or Send wakes chat."),
            ] {
                body = body.child(
                    div()
                        .id(mode.label())
                        .flex_shrink_0()
                        .rounded_lg()
                        .p_2()
                        .cursor_pointer()
                        .hover(|d| d.bg(rgb(0x35383f)))
                        .when(self.interaction == mode, |d| {
                            d.bg(rgb(0x39302b)).text_color(rgb(ACCENT))
                        })
                        .child(mode.label())
                        .child(div().text_xs().text_color(rgb(MUTED)).child(hint))
                        .on_click(cx.listener(move |this, _, window, cx| {
                            this.choose_mode(mode, window, cx)
                        })),
                );
            }
            return body;
        }
        if !self.pending && !self.busy && self.grants.is_null() && !self.note.is_empty() {
            return body.child(self.note.clone());
        }
        if self.pending || self.busy || self.grants.is_null() {
            return body.child(if self.pending {
                "Available after this reply"
            } else if self.offline {
                "Disconnected"
            } else {
                "Loading permissions…"
            });
        }
        let groups = items_of(&self.grants["groups"]);
        let active = groups.iter().filter(|g| g["enabled"] == true).count();
        body = body.child(div().text_xs().text_color(rgb(MUTED)).child(format!(
            "{active} of {} groups on · Ask every time",
            groups.len()
        )));
        if active > 0 {
            body = body.child(self.action(
                "Turn off all groups",
                json!({"kind":"disable_extensions"}),
                cx,
            ));
        }
        for group in groups {
            let name = field(group, "name");
            let enabled = group["enabled"] == true;
            let summary = match name {
                "documents" => "Search, read, organize and archive files",
                "internet" => "Search, news, forecasts and prices",
                // Browser rendering has its own per-session permission switch.
                "browser" => "Read public JavaScript pages in Chromium",
                "development" => "Source, Git, Docker and test runs",
                "vision" => "Screenshots, selected text and local OCR",
                "workflows" => "Checklists, repeat reminders and routines",
                "media" => "Playback, speakers and microphone",
                _ => "Windows, display and power controls",
            };
            body = body.child(
                div()
                    .flex_shrink_0()
                    .rounded_lg()
                    .p_2()
                    .bg(rgb(if enabled { 0x30312f } else { 0x1c1e22 }))
                    .child(
                        div()
                            .flex()
                            .items_center()
                            .justify_between()
                            .child(
                                div()
                                    .text_color(rgb(if enabled { ACCENT } else { 0xe6e7eb }))
                                    .child(format!("{}  ·  {}", human(name), group["count"])),
                            )
                            .child(self.action(
                                if enabled { "Turn off" } else { "Enable" },
                                json!({"kind":"group","group":name,"enabled":!enabled}),
                                cx,
                            )),
                    )
                    .child(div().text_xs().text_color(rgb(MUTED)).child(summary)),
            );
        }
        for host in items_of(&self.grants["blocked"]) {
            body = body.child(
                div()
                    .flex_shrink_0()
                    .p_2()
                    .rounded_md()
                    .bg(rgb(0x352729))
                    .child(format!("Blocked · {}", host.as_str().unwrap_or_default()))
                    .child(self.action("Unblock", json!({"kind":"unblock_site","id":host}), cx)),
            );
        }
        let online = self.grants["online"] == true;
        body = body
            .child(
                div()
                    .text_xs()
                    .text_color(rgb(MUTED))
                    .child("Wikipedia · Ask before each search"),
            )
            .child(self.action(
                if online {
                    "Disable Wikipedia"
                } else {
                    "Enable Wikipedia for session"
                },
                json!({"kind":"wikipedia","enabled":!online}),
                cx,
            ))
            .child(
                div()
                    .text_color(rgb(ACCENT))
                    .child("Remembered permissions"),
            );
        let entries = items_of(&self.grants["entries"]);
        if entries.is_empty() {
            body = body.child(
                div()
                    .text_xs()
                    .text_color(rgb(MUTED))
                    .child("No remembered permissions"),
            );
        }
        for row in entries {
            body = body.child(
                div()
                    .flex_shrink_0()
                    .p_2()
                    .rounded_md()
                    .bg(rgb(0x1c1e22))
                    .child(format!(
                        "{} · {}",
                        human(field(row, "tool")),
                        field(row, "scope")
                    ))
                    .child(
                        div()
                            .text_xs()
                            .text_color(rgb(MUTED))
                            .child(field(row, "target").to_owned()),
                    )
                    .child(self.action("Revoke", json!({"kind":"revoke","id":row["id"]}), cx)),
            );
        }
        body.child(self.action("Reset all grants", json!({"kind":"reset_permissions"}), cx))
            .when(!self.note.is_empty(), |d| {
                d.child(div().text_xs().child(self.note.clone()))
            })
    }
}
