//! New versions of SPA (ADR-0052). The shell asks the update feed, keeps what it found, and
//! installs only when the user presses Install and restart: it downloads the installer, the
//! updater plugin checks its signature against the public key in `tauri.conf.json`, the core is
//! stopped, and the installer runs. The web view has no updater permission; it calls these
//! commands. At its next start SPA deletes the installer that update ran.

use std::path::{Path, PathBuf};
use std::sync::Mutex;
use std::time::Duration;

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

/// Pauses before each try at the installers of earlier updates. The one that just installed this
/// version may still be running: it starts SPA before it ends itself.
const CLEAR_WAITS: [u64; 5] = [0, 5, 20, 60, 300];

/// Delete the installers of earlier updates (ADR-0074). The updater plugin saves each one in a
/// temporary folder and ends SPA as soon as it runs, so nobody else removes it. The list is made
/// once, before this run can download an update of its own.
pub(crate) fn clear_installers(app: &AppHandle) {
    let name = app.package_info().name.clone();
    let mut left = left_installers(&std::env::temp_dir(), &name);
    if left.is_empty() {
        return;
    }
    std::thread::spawn(move || {
        for wait in CLEAR_WAITS {
            std::thread::sleep(Duration::from_secs(wait));
            left.retain(|(folder, installer)| !remove_installer(folder, installer));
            if left.is_empty() {
                return;
            }
        }
    });
}

/// The plugin's folders in `temp`, `<name>-<version>-updater-<random>`, each with the path of the
/// one installer it writes there.
fn left_installers(temp: &Path, name: &str) -> Vec<(PathBuf, PathBuf)> {
    let Ok(entries) = std::fs::read_dir(temp) else {
        return Vec::new();
    };
    entries
        .flatten()
        // Not a link to somewhere else: `file_type` does not follow one.
        .filter(|entry| entry.file_type().is_ok_and(|kind| kind.is_dir()))
        .filter_map(|entry| {
            let file_name = entry.file_name();
            let rest = file_name.to_str()?.strip_prefix(name)?.strip_prefix('-')?;
            let (version, random) = rest.split_once("-updater-")?;
            let ours = version.starts_with(|c: char| c.is_ascii_digit())
                && !random.is_empty()
                && random.chars().all(|c| c.is_ascii_alphanumeric());
            let installer = format!("{name}-{version}-installer.exe");
            ours.then(|| (entry.path(), entry.path().join(installer)))
        })
        .collect()
}

/// Whether the installer and its folder are gone. Only that one file is deleted, and the folder
/// only when it is empty then. Windows refuses while the installer runs.
fn remove_installer(folder: &Path, installer: &Path) -> bool {
    let _ = std::fs::remove_file(installer);
    let _ = std::fs::remove_dir(folder);
    !folder.exists()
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

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_the_installers_of_earlier_updates_go() {
        let temp = std::env::temp_dir().join(format!("spa-updater-test-{}", std::process::id()));
        let put = |folder: &str, file: &str| {
            std::fs::create_dir_all(temp.join(folder)).unwrap();
            if !file.is_empty() {
                std::fs::write(temp.join(folder).join(file), "x").unwrap();
            }
        };
        let name = "My App";
        put("My App-1.2.3-updater-aB3dE9", "My App-1.2.3-installer.exe");
        put("My App-2.0.0-beta.1-updater-Zz0000", ""); // the installer could not be written
        put("My App-1.2.4-updater-aB3dE9", "notes.txt"); // someone's own file
        put("My App-1.2.5-updater-", "My App-1.2.5-installer.exe");
        put("My App-updater-aB3dE9", "My App-installer.exe");
        put("Other-1.2.3-updater-aB3dE9", "Other-1.2.3-installer.exe");
        std::fs::write(temp.join("My App-1.2.6-updater-aB3dE9"), "a file").unwrap();

        let mut left = left_installers(&temp, name);
        left.retain(|(folder, installer)| !remove_installer(folder, installer));
        let mut kept: Vec<_> = std::fs::read_dir(&temp)
            .unwrap()
            .map(|e| e.unwrap().file_name().into_string().unwrap())
            .collect();
        kept.sort();
        assert_eq!(
            kept,
            [
                "My App-1.2.4-updater-aB3dE9",
                "My App-1.2.5-updater-",
                "My App-1.2.6-updater-aB3dE9",
                "My App-updater-aB3dE9",
                "Other-1.2.3-updater-aB3dE9",
            ]
        );
        assert!(temp.join("My App-1.2.4-updater-aB3dE9/notes.txt").exists());
        assert_eq!(left.len(), 1); // tried again later
        std::fs::remove_dir_all(&temp).unwrap();
        assert!(left_installers(&temp, name).is_empty());
    }

    #[cfg(windows)]
    #[test]
    fn an_installer_that_still_runs_is_left_for_the_next_try() {
        let temp = std::env::temp_dir().join(format!("spa-updater-run-{}", std::process::id()));
        let folder = temp.join("App-1.0.0-updater-abc123");
        std::fs::create_dir_all(&folder).unwrap();
        let installer = folder.join("App-1.0.0-installer.exe");
        let ping = PathBuf::from(std::env::var("SystemRoot").unwrap()).join("System32/ping.exe");
        std::fs::copy(ping, &installer).unwrap();
        let mut running = std::process::Command::new(&installer)
            .args(["-n", "60", "127.0.0.1"])
            .stdout(std::process::Stdio::null())
            .spawn()
            .unwrap();
        let [(found, file)] = &left_installers(&temp, "App")[..] else {
            panic!("not found")
        };
        assert!(!remove_installer(found, file) && file.exists());
        running.kill().unwrap();
        running.wait().unwrap();
        let gone = (0..50).any(|_| {
            std::thread::sleep(Duration::from_millis(100));
            remove_installer(found, file)
        });
        assert!(gone);
        std::fs::remove_dir_all(&temp).unwrap();
    }
}
