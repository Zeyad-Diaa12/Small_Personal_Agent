//! The settings window, showing and hiding the companion, and quitting.

use tauri::{AppHandle, Manager, WebviewUrl, WebviewWindowBuilder};

/// Async: creating a window from a synchronous command deadlocks on Windows.
#[tauri::command]
pub(crate) async fn open_settings(app: AppHandle) -> Result<(), String> {
    show_settings(&app)
}

pub(crate) fn show_settings(app: &AppHandle) -> Result<(), String> {
    if let Some(win) = app.get_webview_window("settings") {
        // A minimized window stays in the taskbar on show() and set_focus() alone: Settings
        // from the menu did nothing while it was minimized (reported 2026-12-05).
        win.unminimize().map_err(|e| e.to_string())?;
        win.show().map_err(|e| e.to_string())?;
        return win.set_focus().map_err(|e| e.to_string());
    }
    WebviewWindowBuilder::new(
        app,
        "settings",
        WebviewUrl::App("index.html#settings".into()),
    )
    .title("SPA settings")
    .inner_size(960.0, 700.0)
    .min_inner_size(720.0, 520.0)
    .build()
    .map(|_| ())
    .map_err(|e| e.to_string())
}

#[tauri::command]
pub(crate) fn quit_app(app: AppHandle) {
    request_quit(app);
}

pub(crate) fn request_quit(app: AppHandle) {
    if !crate::core_process::begin_quit(&app) {
        return;
    }
    tauri::async_runtime::spawn_blocking(move || {
        crate::core_process::stop_core(&app);
        let windows = app.webview_windows();
        for window in windows.values() {
            if let Err(error) = window.destroy() {
                eprintln!("SPA could not close {}: {error}", window.label());
            }
        }
    });
}

pub(crate) fn toggle_main(app: &AppHandle) {
    if let Some(win) = app.get_webview_window("main") {
        if win.is_visible().unwrap_or(false) {
            let _ = win.hide();
        } else {
            let _ = win.show();
            let _ = win.set_focus();
        }
    }
}
