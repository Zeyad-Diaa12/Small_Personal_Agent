//! Mouse state the web view cannot see while the OS drags the window.

/// Whether the left mouse button is held. While the OS drags the window the web view gets no
/// pointer events, so the companion asks this to know when the user lets go.
#[tauri::command]
pub(crate) fn primary_button_down() -> bool {
    #[cfg(windows)]
    {
        #[link(name = "user32")]
        extern "system" {
            fn GetAsyncKeyState(key: i32) -> i16;
        }
        const VK_LBUTTON: i32 = 0x01;
        // SAFETY: GetAsyncKeyState takes a virtual-key code and only reads input state.
        unsafe { GetAsyncKeyState(VK_LBUTTON) < 0 }
    }
    #[cfg(not(windows))]
    {
        false
    }
}

/// The cursor's position on the screen in physical pixels, where the system can tell.
pub(crate) fn cursor_position() -> Option<(i32, i32)> {
    #[cfg(windows)]
    {
        #[repr(C)]
        struct Point {
            x: i32,
            y: i32,
        }
        #[link(name = "user32")]
        extern "system" {
            fn GetCursorPos(point: *mut Point) -> i32;
        }
        let mut point = Point { x: 0, y: 0 };
        // SAFETY: GetCursorPos writes one POINT into the struct it is given.
        (unsafe { GetCursorPos(&mut point) } != 0).then_some((point.x, point.y))
    }
    #[cfg(not(windows))]
    {
        None
    }
}
