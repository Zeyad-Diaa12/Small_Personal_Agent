//! SPA companion shell (ADR-0014): the transparent window, tray, kill-switch shortcut, and
//! starting the agent core (ADR-0024 §6). The web view talks to the core only through the
//! ADR-0013 WebSocket; this shell only tells it where the core is.
//!
//! This file only builds the app. Each concern has its own module:
//! `core_process` (the agent core), `placement` (where the window is), `input` (mouse state),
//! `windows` (settings, show/hide, quit) and `tray` (tray menu and kill switch).

mod core_process;
mod input;
mod placement;
mod tray;
mod windows;

use tauri::RunEvent;

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .manage(core_process::CoreProcess::default())
        .manage(placement::Placement::default())
        .plugin(tray::kill_switch_plugin())
        .setup(|app| {
            placement::home(app.handle());
            tray::install(app)?;
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            core_process::core_connection,
            windows::open_settings,
            windows::quit_app,
            placement::place_window,
            placement::sleep_move,
            placement::wake_move,
            placement::follow_drag,
            input::primary_button_down
        ])
        .build(tauri::generate_context!())
        .expect("failed to build the SPA companion")
        .run(|app, event| {
            if let RunEvent::Exit = event {
                core_process::stop_core(app);
            }
        });
}
