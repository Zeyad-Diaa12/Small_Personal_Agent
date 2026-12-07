//! New versions of SPA (ADR-0052). The shell asks the update feed, keeps what it found, and
//! installs only when the user presses Install and restart: it downloads the installer, the
//! updater plugin checks its signature against the public key in `tauri.conf.json`, the core is
//! stopped, and the installer runs. The web view has no updater permission; it calls these
//! commands.

use std::sync::Mutex;

use serde::Serialize;
use tauri::{AppHandle, Emitter, State};
use tauri_plugin_updater::{Update, UpdaterExt};

use crate::core_process;

/// What the last check found. `version` is set only when a newer, signed version exists.
#[derive(Clone, Serialize)]
pub(crate) struct Status {
    current: String,
    version: Option<String>,
    notes: String,
    date: Option<String>,
    error: Option<String>,
}

/// Download and install progress, for the About page.
#[derive(Clone, Serialize)]
struct Progress {
    state: &'static str,
    done: usize,
    total: Option<u64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    error: Option<String>,
}

#[derive(Default)]
pub(crate) struct Updates {
    found: Mutex<Option<Update>>,
    status: Mutex<Option<Status>>,
    installing: Mutex<bool>,
}

fn current(app: &AppHandle) -> String {
    app.package_info().version.to_string()
}

/// Feed errors can carry an address; keep the message short and on one line.
fn short(err: impl std::fmt::Display) -> String {
    let text = err.to_string().replace(['\r', '\n'], " ");
    text.chars().take(300).collect()
}

#[tauri::command]
pub(crate) async fn update_check(
    app: AppHandle,
    state: State<'_, Updates>,
) -> Result<Status, String> {
    // Right before the installer starts (and Windows exits SPA), stop the core, whose files the
    // installer replaces, then let Tauri clean up as the plugin's own hook does.
    let hook = app.clone();
    let updater = app
        .updater_builder()
        .on_before_exit(move || {
            core_process::stop_core(&hook);
            hook.cleanup_before_exit();
        })
        .build();
    let found = match updater {
        Ok(updater) => updater.check().await.map_err(short),
        Err(e) => Err(short(e)),
    };
    let status = match &found {
        Ok(Some(u)) => Status {
            current: current(&app),
            version: Some(u.version.clone()),
            notes: u.body.clone().unwrap_or_default(),
            date: u.date.map(|d| d.to_string()),
            error: None,
        },
        Ok(None) => Status {
            current: current(&app),
            version: None,
            notes: String::new(),
            date: None,
            error: None,
        },
        Err(e) => Status {
            current: current(&app),
            version: None,
            notes: String::new(),
            date: None,
            error: Some(e.clone()),
        },
    };
    *state.found.lock().map_err(short)? = found.unwrap_or(None);
    *state.status.lock().map_err(short)? = Some(status.clone());
    let _ = app.emit("update-status", status.clone());
    Ok(status)
}

#[tauri::command]
pub(crate) fn update_status(state: State<'_, Updates>) -> Option<Status> {
    state.status.lock().ok().and_then(|s| s.clone())
}

#[tauri::command]
pub(crate) async fn update_install(
    app: AppHandle,
    state: State<'_, Updates>,
) -> Result<(), String> {
    let update = state
        .found
        .lock()
        .map_err(short)?
        .clone()
        .ok_or("No update was found. Check again first.")?;
    {
        let mut busy = state.installing.lock().map_err(short)?;
        if *busy {
            return Err("The update is already installing.".into());
        }
        *busy = true;
    }
    let result = install(&app, &update).await;
    if let Err(e) = &result {
        *state.installing.lock().map_err(short)? = false;
        let _ = app.emit(
            "update-progress",
            Progress {
                state: "failed",
                done: 0,
                total: None,
                error: Some(e.clone()),
            },
        );
    }
    result
}

async fn install(app: &AppHandle, update: &Update) -> Result<(), String> {
    let mut done = 0usize;
    let mut last = 0usize;
    let emitter = app.clone();
    let bytes = update
        .download(
            |chunk, total| {
                done += chunk;
                // About one event per 256 KB keeps the page live without flooding it.
                if done - last >= 256 * 1024 || total.is_some_and(|t| done as u64 >= t) {
                    last = done;
                    let _ = emitter.emit(
                        "update-progress",
                        Progress {
                            state: "downloading",
                            done,
                            total,
                            error: None,
                        },
                    );
                }
            },
            || {},
        )
        .await
        .map_err(short)?;
    let _ = app.emit(
        "update-progress",
        Progress {
            state: "installing",
            done: bytes.len(),
            total: None,
            error: None,
        },
    );
    // The hook set in update_check stops the core just before the installer starts.
    update.install(bytes).map_err(short)?;
    // On Windows the installer has taken over and SPA has exited; elsewhere, start again.
    app.restart();
}
