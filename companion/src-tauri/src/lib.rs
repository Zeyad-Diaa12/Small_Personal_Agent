//! SPA companion shell (ADR-0014): the transparent window, tray, kill-switch shortcut, and
//! starting the agent core (ADR-0024 §6). The web view talks to the core only through the
//! ADR-0013 WebSocket; this shell only tells it where the core is.
//!
//! This file only builds the app. Each concern has its own module:
//! `core_process` (the agent core), `placement` (where the window is), `input` (mouse state),
//! `windows` (settings, show/hide, quit), `tray` (tray menu and kill switch) and `attach`
//! (picking and reading what the user attaches to a message).

mod attach;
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
        .manage(attach::Chosen::default())
        .on_window_event(attach::on_window_event)
        .plugin(tray::kill_switch_plugin())
        // Used from Rust only (attach.rs); the web view has no dialog permission (ADR-0049).
        .plugin(tauri_plugin_dialog::init())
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
            input::primary_button_down,
            attach::pick_attachments,
            attach::read_image
        ])
        .build(tauri::generate_context!())
        .expect("failed to build the SPA companion")
        .run(|app, event| {
            if let RunEvent::Exit = event {
                core_process::stop_core(app);
            }
        });
}
