//! Starting, finding and stopping the agent core (ADR-0024 §6). The web view gets only the
//! port and token from `connection.json`; everything else goes over the ADR-0013 socket.

use serde::Serialize;
use std::net::{SocketAddr, TcpStream};
use std::path::PathBuf;
use std::process::{Child, Command};
use std::sync::Mutex;
use std::time::{Duration, Instant, SystemTime};
use tauri::{AppHandle, Manager};

#[derive(Default)]
pub(crate) struct CoreProcess(Mutex<Option<Child>>);

#[derive(Serialize, Clone)]
pub(crate) struct Connection {
    port: u16,
    token: String,
    data_dir: String,
    started_here: bool,
}

pub(crate) fn data_dir() -> PathBuf {
    if let Ok(dir) = std::env::var("SPA_DATA_DIR") {
        return PathBuf::from(dir);
    }
    let base = std::env::var("LOCALAPPDATA")
        .map(PathBuf::from)
        .unwrap_or_else(|_| PathBuf::from("."));
    base.join("SPA")
}

pub(crate) fn read_connection() -> Option<(u16, String, SystemTime)> {
    let path = data_dir().join("connection.json");
    let modified = std::fs::metadata(&path).ok()?.modified().ok()?;
    let text = std::fs::read_to_string(path).ok()?;
    let value: serde_json::Value = serde_json::from_str(&text).ok()?;
    let port = u16::try_from(value.get("port")?.as_u64()?).ok()?;
    let token = value.get("token")?.as_str()?.to_string();
    Some((port, token, modified))
}

pub(crate) fn alive(port: u16) -> bool {
    let addr = SocketAddr::from(([127, 0, 0, 1], port));
    TcpStream::connect_timeout(&addr, Duration::from_millis(300)).is_ok()
}

/// The command that runs the core. `SPA_CORE_CMD` overrides it; the default runs the
/// workspace package with uv from the repository (development preview).
pub(crate) fn core_command() -> Command {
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

/// Async, so waiting for the core never blocks the window's thread.
#[tauri::command]
pub(crate) async fn core_connection(app: AppHandle) -> Result<Connection, String> {
    tauri::async_runtime::spawn_blocking(move || connect_or_start(&app))
        .await
        .map_err(|e| e.to_string())?
}

pub(crate) fn connect_or_start(app: &AppHandle) -> Result<Connection, String> {
    let state = app.state::<CoreProcess>();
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

pub(crate) fn stop_core(app: &AppHandle) {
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
