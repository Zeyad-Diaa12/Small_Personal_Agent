//! The user's ways to control SPA from outside its window: the tray menu and the global
//! kill-switch shortcut (ADR-0012 §6). Both only send events; the web view and core act on them.

use tauri::menu::{Menu, MenuItem};
use tauri::tray::TrayIconBuilder;
use tauri::{App, AppHandle, Emitter, Runtime};
use tauri_plugin_global_shortcut::{GlobalShortcutExt, ShortcutState};

use crate::{
    core_process::stop_agent,
    windows::{request_quit, show_settings, toggle_main},
};

/// Kill switch (ADR-0012 §6).
const KILL_SHORTCUT: &str = "ctrl+alt+shift+k";

/// The global-shortcut plugin, sending `kill-switch` when the shortcut is pressed.
pub(crate) fn kill_switch_plugin<R: Runtime>() -> tauri::plugin::TauriPlugin<R> {
    tauri_plugin_global_shortcut::Builder::new()
        .with_handler(|app, _shortcut, event| {
            if event.state() == ShortcutState::Pressed && !stop_agent(app) {
                let _ = app.emit("kill-switch", ());
            }
        })
        .build()
}

/// Register the kill-switch shortcut and build the tray icon with its menu.
pub(crate) fn install(app: &App) -> tauri::Result<()> {
    if let Err(e) = app.global_shortcut().register(KILL_SHORTCUT) {
        eprintln!("kill-switch shortcut unavailable: {e}");
    }
    let show = MenuItem::with_id(app, "show", "Show / hide SPA", true, None::<&str>)?;
    let settings = MenuItem::with_id(app, "settings", "Settings", true, None::<&str>)?;
    let stop = MenuItem::with_id(
        app,
        "stop",
        "Stop the agent (Ctrl+Alt+Shift+K)",
        true,
        None::<&str>,
    )?;
    let quit = MenuItem::with_id(app, "quit", "Quit SPA", true, None::<&str>)?;
    let menu = Menu::with_items(app, &[&show, &settings, &stop, &quit])?;
    let mut tray = TrayIconBuilder::new().menu(&menu).tooltip("SPA");
    if let Some(icon) = app.default_window_icon() {
        tray = tray.icon(icon.clone());
    }
    tray.on_menu_event(|app: &AppHandle, event| match event.id.as_ref() {
        "show" => toggle_main(app),
        "settings" => {
            let _ = show_settings(app);
        }
        "stop" => {
            if !stop_agent(app) {
                let _ = app.emit("kill-switch", ());
            }
        }
        "quit" => request_quit(app.clone()),
        _ => {}
    })
    .build(app)?;
    Ok(())
}
