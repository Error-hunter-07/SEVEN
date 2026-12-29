//! Window geometry for the three views of the same chat session.
use gpui_kit::*;

#[derive(Default)]
pub struct Companion {
    pub floating: bool,
    pub expanded: bool,
    #[cfg(windows)]
    style: i32,
    #[cfg(windows)]
    placement: windows_sys::Win32::UI::WindowsAndMessaging::WINDOWPLACEMENT,
    #[cfg(not(windows))]
    normal: Option<Size<Pixels>>,
}

impl Companion {
    pub fn show(&mut self, window: &mut Window, floating: bool, expanded: bool) {
        let entering = floating && !self.floating;
        self.floating = floating;
        self.expanded = floating && expanded;
        window.set_background_appearance(if floating {
            WindowBackgroundAppearance::Blurred
        } else {
            WindowBackgroundAppearance::Opaque
        });
        let target = size(px(360.), px(if expanded { 324. } else { 60. }));
        #[cfg(not(windows))]
        {
            if entering {
                self.normal = Some(window.bounds().size);
            }
            window.resize(if floating {
                target
            } else {
                self.normal.unwrap_or(target)
            });
        }
        #[cfg(windows)]
        {
            use raw_window_handle::{HasWindowHandle, RawWindowHandle};
            use windows_sys::Win32::{
                Foundation::RECT, Graphics::Gdi::*, UI::WindowsAndMessaging::*,
            };
            let Ok(handle) = HasWindowHandle::window_handle(&*window) else {
                return;
            };
            let RawWindowHandle::Win32(raw) = handle.as_raw() else {
                return;
            };
            let hwnd = raw.hwnd.get() as _;
            let scale = window.scale_factor();
            // The live GPUI window owns this HWND. Save Windows' normal and maximized
            // placement before hiding the frame so moving the bar never moves main chat.
            unsafe {
                if entering {
                    self.placement.length = std::mem::size_of::<WINDOWPLACEMENT>() as u32;
                    GetWindowPlacement(hwnd, &mut self.placement);
                    if IsZoomed(hwnd) != 0 {
                        ShowWindow(hwnd, SW_RESTORE);
                    }
                    self.style = GetWindowLongW(hwnd, GWL_STYLE);
                    SetWindowLongW(
                        hwnd,
                        GWL_STYLE,
                        self.style & !((WS_CAPTION | WS_THICKFRAME) as i32),
                    );
                }
                if !floating {
                    SetWindowLongW(hwnd, GWL_STYLE, self.style);
                    SetWindowPos(
                        hwnd,
                        HWND_NOTOPMOST,
                        0,
                        0,
                        0,
                        0,
                        SWP_FRAMECHANGED | SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE,
                    );
                    SetWindowPlacement(hwnd, &self.placement);
                } else {
                    let mut rect = RECT::default();
                    GetWindowRect(hwnd, &mut rect);
                    let w = (f32::from(target.width) * scale).round() as i32;
                    let h = (f32::from(target.height) * scale).round() as i32;
                    let mut monitor = MONITORINFO::default();
                    monitor.cbSize = std::mem::size_of::<MONITORINFO>() as u32;
                    let mut x = rect.left;
                    let mut y = rect.top;
                    if GetMonitorInfoW(
                        MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST),
                        &mut monitor,
                    ) != 0
                    {
                        let area = monitor.rcWork;
                        x = x.min(area.right - w).max(area.left);
                        y = y.min(area.bottom - h).max(area.top);
                    }
                    SetWindowPos(
                        hwnd,
                        HWND_TOPMOST,
                        x,
                        y,
                        w,
                        h,
                        SWP_FRAMECHANGED | SWP_NOACTIVATE,
                    );
                }
                // Synchronous frame changes can deliver WM_SIZE inside the GPUI
                // click handler, while the view is borrowed. Resync after dispatch.
                let mut client = RECT::default();
                if GetClientRect(hwnd, &mut client) != 0 {
                    let size = client.right as isize | ((client.bottom as isize) << 16);
                    PostMessageW(
                        hwnd,
                        WM_SIZE,
                        if IsZoomed(hwnd) != 0 {
                            SIZE_MAXIMIZED
                        } else {
                            SIZE_RESTORED
                        } as usize,
                        size,
                    );
                }
            }
        }
    }
}
