//! SPA companion shell (ADR-0014): the transparent window, tray, kill-switch shortcut, and
//! starting the agent core (ADR-0024 §6). The web view talks to the core only through the
//! ADR-0013 WebSocket; this shell only tells it where the core is.

use serde::Serialize;
use std::net::{SocketAddr, TcpStream};
use std::path::PathBuf;
use std::process::{Child, Command};
use std::sync::Mutex;
use std::time::{Duration, Instant, SystemTime};
use tauri::menu::{Menu, MenuItem};
use tauri::tray::TrayIconBuilder;
use tauri::{AppHandle, Emitter, Manager, RunEvent, WebviewUrl, WebviewWindowBuilder};
use tauri_plugin_global_shortcut::{GlobalShortcutExt, ShortcutState};

/// Kill switch (ADR-0012 §6).
const KILL_SHORTCUT: &str = "ctrl+alt+shift+k";

#[derive(Default)]
struct CoreProcess(Mutex<Option<Child>>);

#[derive(Serialize, Clone)]
struct Connection {
    port: u16,
    token: String,
    data_dir: String,
    started_here: bool,
}

fn data_dir() -> PathBuf {
    if let Ok(dir) = std::env::var("SPA_DATA_DIR") {
        return PathBuf::from(dir);
    }
    let base = std::env::var("LOCALAPPDATA")
        .map(PathBuf::from)
        .unwrap_or_else(|_| PathBuf::from("."));
    base.join("SPA")
}

fn read_connection() -> Option<(u16, String, SystemTime)> {
    let path = data_dir().join("connection.json");
    let modified = std::fs::metadata(&path).ok()?.modified().ok()?;
    let text = std::fs::read_to_string(path).ok()?;
    let value: serde_json::Value = serde_json::from_str(&text).ok()?;
    let port = u16::try_from(value.get("port")?.as_u64()?).ok()?;
    let token = value.get("token")?.as_str()?.to_string();
    Some((port, token, modified))
}

fn alive(port: u16) -> bool {
    let addr = SocketAddr::from(([127, 0, 0, 1], port));
    TcpStream::connect_timeout(&addr, Duration::from_millis(300)).is_ok()
}

/// The command that runs the core. `SPA_CORE_CMD` overrides it; the default runs the
/// workspace package with uv from the repository (development preview).
fn core_command() -> Command {
    let repo = PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .join("..")
        .join("..");
    let mut cmd = if let Ok(custom) = std::env::var("SPA_CORE_CMD") {
        let mut parts = custom.split_whitespace();
        let mut c = Command::new(parts.next().unwrap_or("spa-core"));
        c.args(parts);
        c
    } else {
        let mut c = Command::new("uv");
        c.args(["run", "--offline", "--package", "spa-core", "spa-core"]);
        c
    };
    cmd.current_dir(repo);
    if cfg!(debug_assertions) {
        cmd.arg("--dev"); // accept the Vite dev origin
    }
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
    }
    cmd
}

#[tauri::command]
fn core_connection(state: tauri::State<'_, CoreProcess>) -> Result<Connection, String> {
    let dir = data_dir().display().to_string();
    if let Some((port, token, _)) = read_connection() {
        if alive(port) {
            return Ok(Connection {
                port,
                token,
                data_dir: dir,
                started_here: false,
            });
        }
    }
    let started = SystemTime::now();
    {
        let mut guard = state.0.lock().map_err(|e| e.to_string())?;
        let running = guard
            .as_mut()
            .map(|c| c.try_wait().ok().flatten().is_none());
        if running != Some(true) {
            let child = core_command()
                .spawn()
                .map_err(|e| format!("could not start the SPA core (is uv installed?): {e}"))?;
            *guard = Some(child);
        }
    }
    let deadline = Instant::now() + Duration::from_secs(60);
    while Instant::now() < deadline {
        if let Some((port, token, modified)) = read_connection() {
            if modified >= started && alive(port) {
                return Ok(Connection {
                    port,
                    token,
                    data_dir: dir,
                    started_here: true,
                });
            }
        }
        std::thread::sleep(Duration::from_millis(250));
    }
    Err("the SPA core did not start within 60 seconds".into())
}

#[tauri::command]
fn open_settings(app: AppHandle) -> Result<(), String> {
    if let Some(win) = app.get_webview_window("settings") {
        win.show().map_err(|e| e.to_string())?;
        return win.set_focus().map_err(|e| e.to_string());
    }
    WebviewWindowBuilder::new(
        &app,
        "settings",
        WebviewUrl::App("index.html#settings".into()),
    )
    .title("SPA settings")
    .inner_size(860.0, 640.0)
    .min_inner_size(640.0, 480.0)
    .build()
    .map(|_| ())
    .map_err(|e| e.to_string())
}

#[tauri::command]
fn quit_app(app: AppHandle) {
    app.exit(0);
}

fn stop_core(app: &AppHandle) {
    let state = app.state::<CoreProcess>();
    let Ok(mut guard) = state.0.lock() else {
        return;
    };
    if let Some(mut child) = guard.take() {
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            // uv starts Python as a child: stop the whole tree.
            let _ = Command::new("taskkill")
                .args(["/PID", &child.id().to_string(), "/T", "/F"])
                .creation_flags(0x0800_0000)
                .status();
        }
        let _ = child.kill();
        let _ = child.wait();
        let _ = std::fs::remove_file(data_dir().join("connection.json"));
    }
}

fn toggle_main(app: &AppHandle) {
    if let Some(win) = app.get_webview_window("main") {
        if win.is_visible().unwrap_or(false) {
            let _ = win.hide();
        } else {
            let _ = win.show();
            let _ = win.set_focus();
        }
    }
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .manage(CoreProcess::default())
        .plugin(
            tauri_plugin_global_shortcut::Builder::new()
                .with_handler(|app, _shortcut, event| {
                    if event.state() == ShortcutState::Pressed {
                        let _ = app.emit("kill-switch", ());
                    }
                })
                .build(),
        )
        .setup(|app| {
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
            tray.on_menu_event(|app, event| match event.id.as_ref() {
                "show" => toggle_main(app),
                "settings" => {
                    let _ = open_settings(app.clone());
                }
                "stop" => {
                    let _ = app.emit("kill-switch", ());
                }
                "quit" => app.exit(0),
                _ => {}
            })
            .build(app)?;
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            core_connection,
            open_settings,
            quit_app
        ])
        .build(tauri::generate_context!())
        .expect("failed to build the SPA companion")
        .run(|app, event| {
            if let RunEvent::Exit = event {
                stop_core(app);
            }
        });
}
