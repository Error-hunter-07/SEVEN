use gpui_kit::{prelude::*, *};
use serde_json::Value;
use std::time::Instant;

pub const MUTED: u32 = 0xa6aab4;
pub const ACCENT: u32 = 0xff743e;
pub fn field<'a>(v: &'a Value, key: &str) -> &'a str {
    v[key].as_str().unwrap_or("")
}
pub fn items_of(v: &Value) -> &[Value] {
    v.as_array().map(Vec::as_slice).unwrap_or_default()
}
pub fn human(name: &str) -> String {
    let mut s = name.replace('_', " ");
    if let Some(first) = s.get_mut(..1) {
        first.make_ascii_uppercase();
    }
    s
}
pub fn logo(side: f32) -> impl IntoElement {
    svg()
        .data(include_bytes!("../assets/return.svg"))
        .size(px(side))
        .text_color(rgb(ACCENT))
}
pub fn chip(id: impl Into<ElementId>, label: impl Into<SharedString>) -> Stateful<Div> {
    div()
        .id(id)
        .px_2()
        .py_1()
        .rounded_md()
        .text_sm()
        .text_color(rgb(MUTED))
        .cursor_pointer()
        .hover(|d| d.bg(rgb(0x363940)).text_color(rgb(0xffffff)))
        .child(label.into())
}
pub fn copy(id: impl Into<ElementId>, text: SharedString) -> Stateful<Div> {
    chip(id, "Copy").on_click(move |_, _, cx| {
        cx.write_to_clipboard(ClipboardItem::new_string(text.to_string()))
    })
}
pub fn floating(window: &mut Window, on: bool, normal: Size<Pixels>) {
    window.set_background_appearance(if on {
        WindowBackgroundAppearance::Blurred
    } else {
        WindowBackgroundAppearance::Opaque
    });
    window.resize(if on { size(px(440.), px(460.)) } else { normal });
    #[cfg(windows)]
    {
        use raw_window_handle::{HasWindowHandle, RawWindowHandle};
        use windows_sys::Win32::UI::WindowsAndMessaging::*;
        if let Ok(handle) = HasWindowHandle::window_handle(window)
            && let RawWindowHandle::Win32(hwnd) = handle.as_raw()
        {
            // GPUI owns this live HWND. Only change its z-order.
            unsafe {
                SetWindowPos(
                    hwnd.hwnd.get() as _,
                    if on { HWND_TOPMOST } else { HWND_NOTOPMOST },
                    0,
                    0,
                    0,
                    0,
                    SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE,
                );
            }
        }
    }
}
pub fn progress(event: &Value, start: Instant, window: &Window, animate: bool) -> impl IntoElement {
    let stage = field(event, "stage");
    let tools = items_of(&event["tools"]);
    let search = tools.first().and_then(Value::as_str) == Some("search_semantic_memory");
    let label = match stage {
        "retrieving" => "Preparing memory context".into(),
        "executing" if search => "Searching semantic memory".into(),
        "executing" => format!(
            "Executing {} {}",
            tools.len(),
            if tools.len() == 1 { "tool" } else { "tools" }
        ),
        "reviewing" => "Checking tool results".into(),
        "planning" => "Planning your request".into(),
        "generating" => "Preparing response".into(),
        _ => "Sending message".into(),
    };
    let t = if animate {
        window.request_animation_frame();
        start.elapsed().as_secs_f32()
    } else {
        0.
    };
    let mut row = div()
        .flex()
        .items_center()
        .gap_2()
        .pb_4()
        .text_sm()
        .text_color(rgb(MUTED));
    let mut icon = div().relative().size(px(26.)).child(logo(26.));
    if stage == "executing" && !search {
        let (s, c) = (t * 5.).sin_cos();
        icon = icon.child(
            div()
                .absolute()
                .left(px(11. + 12. * c))
                .top(px(11. + 7. * s - 4. * c))
                .size(px(4.))
                .rounded_full()
                .bg(rgb(0xffcb80)),
        );
    } else if stage == "planning" {
        icon = icon.opacity(0.75 + 0.25 * (t * 4.).cos());
    }
    row = row.child(icon).child(label);
    if stage == "generating" {
        for i in 0..3 {
            row = row.child(
                div()
                    .size(px(4.))
                    .rounded_full()
                    .bg(rgb(ACCENT))
                    .opacity(0.62 + 0.38 * (t * 6. - i as f32).cos()),
            );
        }
    } else if stage == "retrieving" || search {
        row = row.child(
            div()
                .relative()
                .w(px(42.))
                .h(px(2.))
                .bg(rgb(0x574236))
                .child(
                    div()
                        .absolute()
                        .left(px(30. * t.fract()))
                        .w(px(12.))
                        .h_full()
                        .bg(rgb(0xffbf75)),
                ),
        );
    }
    row
}
