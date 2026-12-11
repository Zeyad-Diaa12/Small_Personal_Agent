//! The tray menu: the user's way to control SPA from outside its window. Its "Stop the agent"
//! item always works, whatever the stop key's state (ADR-0012 §6, ADR-0062); its label names the
//! live stop key from `shortcuts.rs`.

use tauri::menu::{Menu, MenuItem};
use tauri::tray::TrayIconBuilder;
use tauri::{App, AppHandle, Emitter, Manager, Wry};

use crate::{
    core_process::stop_agent,
    shortcuts::{self, ShortcutState},
    windows::{request_quit, show_settings, toggle_main},
};

const TRAY_ID: &str = "spa";
const TOOLTIP: &str = "SPA";
const TOOLTIP_NO_STOP_KEY: &str = "SPA: Stop everything has no keys. Use this menu to stop.";

/// The tray's "Stop the agent" item, kept so its label can follow the stop key.
struct StopItem(MenuItem<Wry>);

fn stop_label(key: Option<&str>) -> String {
    match key {
        Some(k) => format!("Stop the agent ({k})"),
        None => "Stop the agent (no key)".to_string(),
    }
}

/// Make the stop key live, then build the tray icon with its menu.
pub(crate) fn install(app: &App) -> tauri::Result<()> {
    shortcuts::start(app.handle());
    let (stop_key, no_key, statuses) = {
        let state = app.state::<ShortcutState>();
        let inner = state.lock();
        (inner.stop_key(), inner.stop_has_no_key(), inner.statuses())
    };
    let show = MenuItem::with_id(app, "show", "Show / hide SPA", true, None::<&str>)?;
    let settings = MenuItem::with_id(app, "settings", "Settings", true, None::<&str>)?;
    let stop = MenuItem::with_id(
        app,
        "stop",
        stop_label(stop_key.as_deref()),
        true,
        None::<&str>,
    )?;
    let quit = MenuItem::with_id(app, "quit", "Quit SPA", true, None::<&str>)?;
    let menu = Menu::with_items(app, &[&show, &settings, &stop, &quit])?;
    app.manage(StopItem(stop));
    let tooltip = if no_key { TOOLTIP_NO_STOP_KEY } else { TOOLTIP };
    let mut tray = TrayIconBuilder::with_id(TRAY_ID)
        .menu(&menu)
        .tooltip(tooltip);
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
    // No web view listens yet; Settings and the companion also ask with `shortcut_status`.
    let _ = app.emit("shortcut-status", statuses);
    Ok(())
}

/// Show the live stop key in the tray label, and say so in the tooltip when it has none.
pub(crate) fn refresh_stop(app: &AppHandle, key: Option<&str>, no_key: bool) {
    if let Some(item) = app.try_state::<StopItem>() {
        let _ = item.0.set_text(stop_label(key));
    }
    if let Some(tray) = app.tray_by_id(TRAY_ID) {
        let tooltip = if no_key { TOOLTIP_NO_STOP_KEY } else { TOOLTIP };
        let _ = tray.set_tooltip(Some(tooltip));
    }
}

#[cfg(test)]
mod tests {
    use super::stop_label;

    #[test]
    fn the_stop_label_names_the_live_key() {
        assert_eq!(
            stop_label(Some("Ctrl+Alt+Shift+K")),
            "Stop the agent (Ctrl+Alt+Shift+K)"
        );
        assert_eq!(stop_label(None), "Stop the agent (no key)");
    }
}
