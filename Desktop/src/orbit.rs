use gpui_kit::{prelude::*, *};
use std::f32::consts::TAU;

const SIDE: f32 = 128.;

// Project the inclined orbit in the original SVG coordinates, splitting at
// the tips so the top arc passes behind the seven and the bottom crosses it.
fn beam(front: bool, phase: f32, intensity: f32) -> impl IntoElement {
    canvas(
        |_, _, _| (),
        move |bounds, _, window, _| {
            let unit = SIDE / 1254.;
            for i in (0..=132).rev() {
                let t = i as f32 / 132.;
                let (sin, cos) = ((phase - t * 0.33) * TAU).sin_cos();
                if (sin >= 0.) != front {
                    continue;
                }
                let center = bounds.origin
                    + point(
                        px((640. + 430. * cos) * unit),
                        px((544. - 169. * cos + 105. * sin) * unit),
                    );
                let mut light = |radius: f32, color: u32, alpha: f32| {
                    let r = px(radius);
                    let rect = Bounds::new(center - point(r, r), size(r * 2., r * 2.));
                    let opacity = (alpha * intensity * 255.).round() as u32;
                    if opacity > 0 {
                        window.paint_quad(fill(rect, rgba((color << 8) | opacity)).corner_radii(r));
                    }
                };
                let strength = (1. - t).powi(2);
                light(5., 0xff7427, 0.032 * strength);
                light(2.2, 0xffac51, 0.24 * strength);
                light(0.55 + 0.65 * strength, 0xfff6cf, 0.95 * strength);
                if i == 0 {
                    for radius in (3..=12).rev() {
                        light(radius as f32, 0xff9436, 0.09);
                    }
                    light(2.8, 0xffefac, 1.);
                    light(1.9, 0xffffff, 1.);
                }
            }
        },
    )
    .absolute()
    .inset_0()
}

pub fn mark(phase: f32, reveal: f32) -> impl IntoElement {
    let layer = |data: &'static [u8]| {
        svg()
            .absolute()
            .inset_0()
            .size_full()
            .data(data)
            .text_color(rgb(0xff6028))
    };
    div()
        .relative()
        .size(px(SIDE))
        .when(reveal < 1., |d| d.child(beam(false, phase, 1. - reveal)))
        .child(layer(include_bytes!("../assets/seven.svg")))
        .when(reveal > 0., |d| {
            d.child(
                div()
                    .absolute()
                    .inset_0()
                    .opacity(reveal)
                    .child(layer(include_bytes!("../assets/orbit.svg"))),
            )
        })
        .when(reveal < 1., |d| d.child(beam(true, phase, 1. - reveal)))
}
