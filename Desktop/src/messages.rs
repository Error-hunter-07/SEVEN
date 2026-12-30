use crate::{chat::Chat, controls::*};
use gpui_kit::{
    component::{label::Label, text::TextView},
    prelude::*,
    *,
};
use serde_json::Value;
use std::time::Instant;

pub struct Message {
    user: bool,
    data: Value,
    open: bool,
    time: String,
    created: Instant,
}
impl Message {
    pub fn text(&self) -> &str {
        field(&self.data, "text")
    }
    pub fn new(user: bool, data: Value) -> Self {
        Self {
            user,
            data,
            open: false,
            time: chrono::Local::now().format("%H:%M").to_string(),
            created: Instant::now(),
        }
    }
    pub fn render(
        &self,
        i: usize,
        window: &Window,
        cx: &Context<Chat>,
        animate: bool,
    ) -> impl IntoElement {
        let text: SharedString = field(&self.data, "text").to_owned().into();
        let mut row = div()
            .id(("msg", i))
            .group("message")
            .w_full()
            .mb_5()
            .flex()
            .flex_col()
            .gap_2();
        let actions = items_of(&self.data["actions"]);
        let memories = items_of(&self.data["memories"]);
        let failed = field(&self.data, "status") != "completed";
        let age = self.created.elapsed().as_secs_f32();
        if animate && age < 0.2 {
            window.request_animation_frame();
            row = row.opacity(0.4 + age * 3.);
        }
        if self.user {
            row = row.items_end().child(
                div()
                    .max_w(relative(0.83))
                    .px_4()
                    .py_3()
                    .rounded_xl()
                    .bg(rgb(0x292c32))
                    .child(Label::new(text.clone()).selectable(true)),
            );
        } else {
            row = row.child(logo(30.));
            if !actions.is_empty() || failed || !items_of(&self.data["warnings"]).is_empty() {
                let verified = actions
                    .iter()
                    .filter(|a| a[0] == "store_semantic_memory" && a[1] == "succeeded")
                    .count()
                    <= memories.len();
                let ok = !failed && verified && actions.iter().all(|a| a[1] == "succeeded");
                let title = if !memories.is_empty()
                    && actions.len() == 2
                    && actions[0][0] == "store_semantic_memory"
                    && actions[0][1] == "blocked"
                    && actions[1][0] == "store_semantic_memory"
                    && actions[1][1] == "succeeded"
                {
                    "First attempt blocked · Retry saved".into()
                } else if actions.is_empty() {
                    human(field(&self.data, "status"))
                } else if !verified {
                    "Memory save unconfirmed".into()
                } else if actions.len() == 1 {
                    match (actions[0][0].as_str().unwrap_or(""), actions[0][1].as_str()) {
                        ("search_semantic_memory", Some("succeeded")) => {
                            "Searched semantic memory".into()
                        }
                        ("store_semantic_memory", _) if memories.is_empty() => {
                            "Memory save unconfirmed".into()
                        }
                        (name, _) => human(name),
                    }
                } else {
                    format!(
                        "{} attempts · {} succeeded",
                        actions.len(),
                        actions.iter().filter(|a| a[1] == "succeeded").count()
                    )
                };
                let check_fade = if animate && ok {
                    (age / 0.32).min(1.)
                } else {
                    1.
                };
                if check_fade < 1. {
                    window.request_animation_frame();
                }
                let mut card = div()
                    .rounded_lg()
                    .border_1()
                    .border_color(rgb(0x36383d))
                    .bg(rgb(0x1c1e23))
                    .px_3()
                    .py_2()
                    .text_sm()
                    .child(
                        div()
                            .id(("details", i))
                            .cursor_pointer()
                            .flex()
                            .items_center()
                            .gap_2()
                            .on_click(cx.listener(move |this, _, _, cx| {
                                this.messages[i].open = !this.messages[i].open;
                                cx.notify();
                            }))
                            .child(
                                div()
                                    .text_color(rgb(if ok { 0x72cfa6 } else { 0xef8881 }))
                                    .opacity(check_fade)
                                    .child(if ok { "✓" } else { "!" }),
                            )
                            .child(title)
                            .child(div().flex_1())
                            .child(if self.open { "⌄" } else { "›" }),
                    );
                if self.open {
                    for a in actions {
                        card = card.child(div().mt_2().child(format!(
                            "{}   ·   {}",
                            a[0].as_str().unwrap_or(""),
                            a[1].as_str().unwrap_or("")
                        )));
                    }
                    for warning in items_of(&self.data["warnings"]) {
                        card = card.child(warning.as_str().unwrap_or("").to_owned());
                    }
                    card = card.child(div().mt_2().text_color(rgb(MUTED)).child(format!(
                        "Turn {}   ·   {}",
                        field(&self.data, "status"),
                        field(&self.data, "persistence")
                    )));
                }
                row = row.child(card);
            }
            // A standalone number followed by a period is an empty Markdown
            // list marker. Keep short plain answers verbatim in both views.
            if text.len() < 160
                && !text.contains(['\n', '*', '_', '`', '#', '[', '>', '|', '~', '<'])
                && !text.contains("://")
            {
                row = row.child(Label::new(text.clone()).selectable(true));
            } else {
                row = row.child(
                    TextView::markdown(("answer", i), text.clone())
                        .selectable(true)
                        .image_source(|_| ImageSource::from(String::from("blocked-inline-image")))
                        .on_link_click(|url, _, _, cx| {
                            if url.starts_with("https://") || url.starts_with("http://") {
                                cx.open_url(url);
                            }
                        })
                        .code_block_actions(|block, _, _| {
                            div()
                                .flex()
                                .gap_2()
                                .items_center()
                                .child(
                                    div()
                                        .text_xs()
                                        .text_color(rgb(MUTED))
                                        .child(block.lang().unwrap_or_default()),
                                )
                                .child(copy("copy-code", block.code()))
                        }),
                );
            }
            // Only the backend can supply source cards. Generated links stay in Markdown.
            for (index, source) in items_of(&self.data["sources"]).iter().enumerate() {
                let Some(url) = source
                    .as_str()
                    .or_else(|| source["url"].as_str())
                    .filter(|s| s.starts_with("https://"))
                else {
                    continue;
                };
                let domain = url[8..].split('/').next().unwrap_or_default().to_owned();
                let label = source["kind"].as_str().unwrap_or("Source");
                let link = url.to_owned();
                row = row.child(
                    div()
                        .id(("verified-source", index))
                        .rounded_md()
                        .px_3()
                        .py_2()
                        .text_xs()
                        .text_color(rgb(ACCENT))
                        .bg(rgb(0x292b30))
                        .cursor_pointer()
                        .hover(|d| d.bg(rgb(0x383b42)))
                        .child(format!("{label} {}  ·  {domain}  ↗", index + 1))
                        .on_click(move |_, _, cx| cx.open_url(&link)),
                );
            }
            for m in memories {
                let previous = field(m, "previous");
                let label = if previous.is_empty() {
                    format!("✓  Memory saved successfully\n{}", field(m, "current"))
                } else {
                    format!(
                        "✓  Memory updated\nPrevious    {previous}\nCurrent      {}",
                        field(m, "current")
                    )
                };
                row = row.child(
                    div()
                        .rounded_lg()
                        .bg(rgb(0x1a2a26))
                        .p_3()
                        .text_sm()
                        .text_color(rgb(0x91e0bc))
                        .child(label),
                );
            }
        }
        row.child(
            div()
                .flex()
                .items_center()
                .gap_2()
                .opacity(0.)
                .group_hover("message", |s| s.opacity(1.))
                .child(copy(("copy", i), text))
                .child(
                    div()
                        .text_xs()
                        .text_color(rgb(MUTED))
                        .child(self.time.clone()),
                ),
        )
    }
}
