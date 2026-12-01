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
