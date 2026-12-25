//! SPA companion shell (ADR-0014): the transparent window, tray, global keys, and
//! starting the agent core (ADR-0024 §6). The web view talks to the core only through the
//! ADR-0013 WebSocket; this shell only tells it where the core is.
//!
//! This file only builds the app. Each concern has its own module:
//! `core_process` (the agent core), `placement` (where the window is), `input` (mouse state),
//! `windows` (settings, show/hide, quit), `tray` (tray menu), `shortcuts` (Summon and Stop
//! everything keys, ADR-0062), `summon` (what Summon reads, ADR-0059), `attach`
//! (picking and reading what the user attaches to a message), `pointer` (SPA's own pointer
//! during computer use, ADR-0071) and `updater` (new versions, ADR-0052).

mod attach;
mod core_process;
mod input;
mod placement;
mod pointer;
mod shortcuts;
mod summon;
mod tray;
mod updater;
mod windows;

use tauri::RunEvent;

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .manage(core_process::CoreProcess::default())
        .manage(placement::Placement::default())
        .manage(summon::SummonState::default())
        .manage(shortcuts::ShortcutState::default())
        .manage(attach::Chosen::default())
        .manage(updater::Updates::default())
        .on_window_event(attach::on_window_event)
        .on_window_event(shortcuts::on_window_event)
        .plugin(shortcuts::plugin())
        // Used from Rust only (attach.rs); the web view has no dialog permission (ADR-0049).
        .plugin(tauri_plugin_dialog::init())
        // Used from Rust only (updater.rs); the web view has no updater permission (ADR-0052).
        .plugin(tauri_plugin_updater::Builder::new().build())
        .setup(|app| {
            placement::home(app.handle());
            tray::install(app)?;
            updater::clear_installers(app.handle());
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            core_process::core_connection,
            windows::open_settings,
            windows::quit_app,
            placement::place_window,
            placement::place_near_cursor,
            placement::sleep_move,
            placement::wake_move,
            placement::follow_drag,
            summon::set_summon_options,
            shortcuts::shortcut_check,
            shortcuts::shortcut_stage,
            shortcuts::shortcut_stage_all,
            shortcuts::shortcut_commit,
            shortcuts::shortcut_abort,
            shortcuts::shortcut_probe,
            shortcuts::shortcut_recording,
            shortcuts::shortcut_apply_saved,
            shortcuts::shortcut_status,
            input::primary_button_down,
            pointer::pointer_event,
            attach::pick_attachments,
            attach::read_image,
            updater::update_check,
            updater::update_status,
            updater::update_install
        ])
        .build(tauri::generate_context!())
        .expect("failed to build the SPA companion")
        .run(|app, event| {
            if let RunEvent::Exit = event {
                core_process::stop_core(app);
            }
        });
}
