//! Starting, finding and stopping the agent core (ADR-0024 §6). The web view gets only the
//! port and token from `connection.json`; everything else goes over the ADR-0013 socket.

use serde::Serialize;
use std::io::Write;
use std::net::{SocketAddr, TcpStream};
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Mutex;
use std::time::{Duration, Instant, SystemTime};
use tauri::{AppHandle, Manager};

#[derive(Default)]
pub(crate) struct CoreProcess {
    child: Mutex<Option<Child>>,
    closing: AtomicBool,
}

#[derive(Serialize, Clone)]
pub(crate) struct Connection {
    port: u16,
    token: String,
    session_id: String,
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

fn read_connection() -> Option<(Connection, SystemTime)> {
    let path = data_dir().join("connection.json");
    let modified = std::fs::metadata(&path).ok()?.modified().ok()?;
    let text = std::fs::read_to_string(path).ok()?;
    let value: serde_json::Value = serde_json::from_str(&text).ok()?;
    if value.get("schema")?.as_str()? != "spa.events/1" {
        return None;
    }
    let port = u16::try_from(value.get("port")?.as_u64()?).ok()?;
    let token = value.get("token")?.as_str()?.to_string();
    let session_id = value.get("session_id")?.as_str()?.to_string();
    Some((
        Connection {
            port,
            token,
            session_id,
        },
        modified,
    ))
}

pub(crate) fn alive(port: u16) -> bool {
    let addr = SocketAddr::from(([127, 0, 0, 1], port));
    TcpStream::connect_timeout(&addr, Duration::from_millis(300)).is_ok()
}

/// The command that runs the core. `SPA_CORE_CMD` overrides it; the default runs the
/// workspace package with uv from the repository (development preview).
fn core_command(app: &AppHandle) -> Result<Command, String> {
    let repo = PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .join("..")
        .join("..");
    let resources = app.path().resource_dir().map_err(|e| e.to_string())?;
    let bundled = resources.join("runtime/spa-core/spa-core.exe");
    let mut cmd = if bundled.is_file() {
        let mut command = Command::new(&bundled);
        command.current_dir(&resources);
        command.env(
            "SPA_BUNDLED_LLAMA",
            resources.join("runtime/llama/llama-server.exe"),
        );
        // The same release built for graphics cards, so using one needs no download (ADR-0033).
        command.env(
            "SPA_BUNDLED_LLAMA_VULKAN",
            resources.join("runtime/llama-vulkan/llama-server.exe"),
        );
        // Computer use runs the installer's own cua-driver (ADR-0039).
        command.env(
            "SPA_BUNDLED_CUA_DRIVER",
            resources.join("runtime/cua-driver/cua-driver.exe"),
        );
        command
    } else if !cfg!(debug_assertions) {
        return Err("The installed SPA core is missing. Reinstall SPA.".into());
    } else if let Ok(custom) = std::env::var("SPA_CORE_CMD") {
        let mut parts = custom.split_whitespace();
        let mut c = Command::new(parts.next().unwrap_or("spa-core"));
        c.args(parts).current_dir(&repo);
        c
    } else {
        let mut c = Command::new("uv");
        c.args(["run", "--offline", "--package", "spa-core", "spa-core"])
            .current_dir(&repo);
        c
    };
    cmd.arg("--managed").stdin(Stdio::piped());
    if cfg!(debug_assertions) {
        cmd.arg("--dev"); // accept the Vite dev origin
    }
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
    }
    Ok(cmd)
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
    if state.closing.load(Ordering::Acquire) {
        return Err("SPA is closing.".into());
    }
    if let Some((connection, _)) = read_connection() {
        if alive(connection.port) {
            return Ok(connection);
        }
    }
    let started = SystemTime::now();
    {
        let mut guard = state.child.lock().map_err(|e| e.to_string())?;
        if state.closing.load(Ordering::Acquire) {
            return Err("SPA is closing.".into());
        }
        let running = guard
            .as_mut()
            .map(|c| c.try_wait().ok().flatten().is_none());
        if running != Some(true) {
            let child = core_command(app)?
                .spawn()
                .map_err(|e| format!("could not start the SPA core (is uv installed?): {e}"))?;
            *guard = Some(child);
        }
    }
    let deadline = Instant::now() + Duration::from_secs(60);
    while Instant::now() < deadline {
        if state.closing.load(Ordering::Acquire) {
            return Err("SPA is closing.".into());
        }
        if let Some((connection, modified)) = read_connection() {
            if modified >= started && alive(connection.port) {
                return Ok(connection);
            }
        }
        std::thread::sleep(Duration::from_millis(250));
    }
    Err("the SPA core did not start within 60 seconds".into())
}

pub(crate) fn begin_quit(app: &AppHandle) -> bool {
    !app.state::<CoreProcess>()
        .closing
        .swap(true, Ordering::AcqRel)
}

pub(crate) fn stop_core(app: &AppHandle) {
    let state = app.state::<CoreProcess>();
    state.closing.store(true, Ordering::Release);
    let Ok(mut guard) = state.child.lock() else {
        return;
    };
    if let Some(mut child) = guard.take() {
        if let Some(mut input) = child.stdin.take() {
            let _ = input.write_all(b"quit\n");
        }
        let deadline = Instant::now() + Duration::from_secs(3);
        while Instant::now() < deadline {
            if matches!(child.try_wait(), Ok(Some(_))) {
                return;
            }
            std::thread::sleep(Duration::from_millis(40));
        }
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

pub(crate) fn stop_agent<R: tauri::Runtime>(app: &AppHandle<R>) -> bool {
    let state = app.state::<CoreProcess>();
    let Ok(mut guard) = state.child.lock() else {
        return false;
    };
    guard
        .as_mut()
        .and_then(|child| child.stdin.as_mut())
        .is_some_and(|input| input.write_all(b"stop\n").is_ok())
}
