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
use tauri::{
    AppHandle, Emitter, Manager, PhysicalPosition, PhysicalSize, RunEvent, WebviewUrl,
    WebviewWindow, WebviewWindowBuilder,
};
use tauri_plugin_global_shortcut::{GlobalShortcutExt, ShortcutState};

/// Kill switch (ADR-0012 §6).
const KILL_SHORTCUT: &str = "ctrl+alt+shift+k";

#[derive(Default)]
struct CoreProcess(Mutex<Option<Child>>);

/// Where the companion window is: the chat open or not, which side of the character the chat
/// is on, and where the character was before it went to sleep in a corner.
#[derive(Default)]
struct Placement(Mutex<PlacementState>);

#[derive(Default)]
struct PlacementState {
    chat: bool,
    chat_left: bool,
    before_sleep: Option<PhysicalPosition<i32>>,
}

/// Counts window glides; a glide stops as soon as a newer one starts (waking mid-walk).
static GLIDE: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);

/// The rectangle of the screen not covered by the taskbar, for the window's monitor.
fn work_area(win: &WebviewWindow) -> Result<(i32, i32, i32, i32), String> {
    let monitor = win
        .current_monitor()
        .map_err(|e| e.to_string())?
        .or_else(|| win.primary_monitor().ok().flatten())
        .ok_or("no monitor")?;
    let area = monitor.work_area();
    Ok((
        area.position.x,
        area.position.y,
        area.size.width as i32,
        area.size.height as i32,
    ))
}

fn clamp_into(x: i32, y: i32, w: i32, h: i32, area: (i32, i32, i32, i32)) -> (i32, i32) {
    let (ax, ay, aw, ah) = area;
    (x.min(ax + aw - w).max(ax), y.min(ay + ah - h).max(ay))
}

fn main_window(app: &AppHandle) -> Result<WebviewWindow, String> {
    app.get_webview_window("main")
        .ok_or_else(|| "no main window".into())
}

/// Size the window for the character alone, or the character with the chat beside it, keeping
/// the character where it is on screen. The chat goes on the side facing the middle of the
/// screen. Returns true when the chat is on the character's left.
#[tauri::command]
async fn place_window(
    app: AppHandle,
    chat: bool,
    stage_w: f64,
    stage_h: f64,
    chat_w: f64,
    chat_h: f64,
) -> Result<bool, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let win = main_window(&app)?;
        let scale = win.scale_factor().map_err(|e| e.to_string())?;
        let pos = win.outer_position().map_err(|e| e.to_string())?;
        let size = win.outer_size().map_err(|e| e.to_string())?;
        let px = |v: f64| (v * scale).round() as i32;
        let (sw, sh) = (px(stage_w), px(stage_h));
        let state = app.state::<Placement>();
        let mut place = state.0.lock().map_err(|e| e.to_string())?;
        let stage_x = if place.chat && place.chat_left {
            pos.x + size.width as i32 - sw
        } else {
            pos.x
        };
        let bottom = pos.y + size.height as i32;
        let area = work_area(&win)?;
        let chat_left = stage_x + sw / 2 > area.0 + area.2 / 2;
        let (w, h, x) = if chat {
            let (cw, ch) = (px(chat_w), px(chat_h));
            let x = if chat_left { stage_x - cw } else { stage_x };
            (sw + cw, sh.max(ch), x)
        } else {
            (sw, sh, stage_x)
        };
        let (x, y) = clamp_into(x, bottom - h, w, h, area);
        win.set_size(PhysicalSize::new(w as u32, h as u32))
            .map_err(|e| e.to_string())?;
        win.set_position(PhysicalPosition::new(x, y))
            .map_err(|e| e.to_string())?;
        place.chat = chat;
        place.chat_left = chat_left;
        Ok(chat_left)
    })
    .await
    .map_err(|e| e.to_string())?
}

/// Walk the window to `to` at a steady pace (the character plays its walk cycle meanwhile), or
/// jump when `animate` is false (reduced motion). Stops early if a newer glide starts.
fn glide(win: &WebviewWindow, from: PhysicalPosition<i32>, to: (i32, i32), animate: bool) {
    use std::sync::atomic::Ordering;
    let me = GLIDE.fetch_add(1, Ordering::SeqCst) + 1;
    if !animate {
        let _ = win.set_position(PhysicalPosition::new(to.0, to.1));
        return;
    }
    let scale = win.scale_factor().unwrap_or(1.0);
    let (dx, dy) = (f64::from(to.0 - from.x), f64::from(to.1 - from.y));
    let distance = (dx * dx + dy * dy).sqrt() / scale; // logical pixels
    let seconds = (distance / 280.0).clamp(0.9, 4.0);
    let steps = (seconds * 60.0) as u32;
    for i in 1..=steps {
        if GLIDE.load(Ordering::SeqCst) != me {
            return;
        }
        let t = f64::from(i) / f64::from(steps);
        let e = t * t * (3.0 - 2.0 * t); // gentle start and stop, steady in the middle
        let x = f64::from(from.x) + dx * e;
        let y = f64::from(from.y) + dy * e;
        let _ = win.set_position(PhysicalPosition::new(x.round() as i32, y.round() as i32));
        std::thread::sleep(Duration::from_millis(16));
    }
}

/// Go to sleep in a corner of the work area. The bottom corners put the window's bottom edge
/// on the taskbar, so the character can sink behind it; "stay" sleeps in place.
#[tauri::command]
async fn sleep_move(app: AppHandle, corner: String, animate: bool) -> Result<(), String> {
    tauri::async_runtime::spawn_blocking(move || {
        let win = main_window(&app)?;
        let pos = win.outer_position().map_err(|e| e.to_string())?;
        let size = win.outer_size().map_err(|e| e.to_string())?;
        let state = app.state::<Placement>();
        state.0.lock().map_err(|e| e.to_string())?.before_sleep = Some(pos);
        if corner == "stay" {
            return Ok(());
        }
        let (ax, ay, aw, ah) = work_area(&win)?;
        let (w, h) = (size.width as i32, size.height as i32);
        let margin = (12.0 * win.scale_factor().unwrap_or(1.0)) as i32;
        let x = if corner.ends_with("left") {
            ax + margin
        } else {
            ax + aw - w - margin
        };
        let y = if corner.starts_with("top") {
            ay
        } else {
            ay + ah - h
        };
        glide(&win, pos, (x, y), animate);
        Ok(())
    })
    .await
    .map_err(|e| e.to_string())?
}

/// Come back from the sleeping corner to where the character was.
#[tauri::command]
async fn wake_move(app: AppHandle, animate: bool) -> Result<(), String> {
    tauri::async_runtime::spawn_blocking(move || {
        let win = main_window(&app)?;
        let state = app.state::<Placement>();
        let Some(back) = state
            .0
            .lock()
            .map_err(|e| e.to_string())?
            .before_sleep
            .take()
        else {
            return Ok(());
        };
        let pos = win.outer_position().map_err(|e| e.to_string())?;
        let size = win.outer_size().map_err(|e| e.to_string())?;
        let to = clamp_into(
            back.x,
            back.y,
            size.width as i32,
            size.height as i32,
            work_area(&win)?,
        );
        glide(&win, pos, to, animate);
        Ok(())
    })
    .await
    .map_err(|e| e.to_string())?
}

/// Whether the left mouse button is held. While the OS drags the window the web view gets no
/// pointer events, so the companion asks this to know when the user lets go.
#[tauri::command]
fn primary_button_down() -> bool {
    #[cfg(windows)]
    {
        #[link(name = "user32")]
        extern "system" {
            fn GetAsyncKeyState(key: i32) -> i16;
        }
        const VK_LBUTTON: i32 = 0x01;
        // SAFETY: GetAsyncKeyState takes a virtual-key code and only reads input state.
        unsafe { GetAsyncKeyState(VK_LBUTTON) < 0 }
    }
    #[cfg(not(windows))]
    {
        false
    }
}

/// First start: the character stands at the bottom right, above the taskbar.
fn home(app: &AppHandle) {
    let Ok(win) = main_window(app) else { return };
    let (Ok(size), Ok(area)) = (win.outer_size(), work_area(&win)) else {
        return;
    };
    let margin = (24.0 * win.scale_factor().unwrap_or(1.0)) as i32;
    let x = area.0 + area.2 - size.width as i32 - margin;
    let y = area.1 + area.3 - size.height as i32;
    let _ = win.set_position(PhysicalPosition::new(x, y));
}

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

/// Async, so waiting for the core never blocks the window's thread.
#[tauri::command]
async fn core_connection(app: AppHandle) -> Result<Connection, String> {
    tauri::async_runtime::spawn_blocking(move || connect_or_start(&app))
        .await
        .map_err(|e| e.to_string())?
}

fn connect_or_start(app: &AppHandle) -> Result<Connection, String> {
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

/// Async: creating a window from a synchronous command deadlocks on Windows.
#[tauri::command]
async fn open_settings(app: AppHandle) -> Result<(), String> {
    show_settings(&app)
}

fn show_settings(app: &AppHandle) -> Result<(), String> {
    if let Some(win) = app.get_webview_window("settings") {
        win.show().map_err(|e| e.to_string())?;
        return win.set_focus().map_err(|e| e.to_string());
    }
    WebviewWindowBuilder::new(
        app,
        "settings",
        WebviewUrl::App("index.html#settings".into()),
    )
    .title("SPA settings")
    .inner_size(960.0, 700.0)
    .min_inner_size(720.0, 520.0)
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
        .manage(Placement::default())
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
            home(app.handle());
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
                    let _ = show_settings(app);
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
            quit_app,
            place_window,
            sleep_move,
            wake_move,
            primary_button_down
        ])
        .build(tauri::generate_context!())
        .expect("failed to build the SPA companion")
        .run(|app, event| {
            if let RunEvent::Exit = event {
                stop_core(app);
            }
        });
}
