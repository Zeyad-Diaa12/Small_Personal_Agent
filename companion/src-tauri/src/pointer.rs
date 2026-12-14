//! SPA's own pointer during computer use (ADR-0071): a small window that glides to the control
//! SPA is about to act on, shows the press, and hides when SPA stops. It never takes the mouse,
//! the focus or a click, and it is left out of screen captures.

use serde::Deserialize;
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::Duration;
use tauri::{
    AppHandle, Emitter, Manager, PhysicalPosition, WebviewUrl, WebviewWindow, WebviewWindowBuilder,
};

const LABEL: &str = "pointer";
/// The window, in logical pixels; the arrow's tip sits at (`TIP`, `TIP`) inside it.
const SIZE: f64 = 64.0;
const TIP: f64 = 16.0;
const GLIDE_MS: u64 = 280;
const STEP_MS: u64 = 16;
const HIDE_AFTER_MS: u64 = 1500;

/// Counts pointer events; a glide or a pending hide stops when a newer event arrives.
static TURN: AtomicU64 = AtomicU64::new(0);

/// What the core sent: where SPA is about to act (`aim`), or that it acted (`done`).
/// Only a place and a kind of action: never the text or the control's name.
#[derive(Debug, Deserialize)]
pub(crate) struct PointerEvent {
    phase: String,
    #[serde(default)]
    action: Option<String>,
    // Physical screen pixels; numbers, whole or not.
    #[serde(default)]
    x: Option<f64>,
    #[serde(default)]
    y: Option<f64>,
    #[serde(default)]
    width: Option<f64>,
    #[serde(default)]
    height: Option<f64>,
    #[serde(default)]
    ok: Option<bool>,
}

#[tauri::command]
pub(crate) async fn pointer_event(app: AppHandle, event: PointerEvent) -> Result<(), String> {
    let turn = TURN.fetch_add(1, Ordering::SeqCst) + 1;
    match event.phase.as_str() {
        "aim" => aim(&app, &event, turn),
        "done" => {
            if let Some(win) = app.get_webview_window(LABEL) {
                let _ = win.emit_to(LABEL, "pointer-done", event.ok.unwrap_or(false));
            }
            hide_later(app, turn);
            Ok(())
        }
        _ => Ok(()),
    }
}

impl PointerEvent {
    /// The middle of the control, in whole physical pixels; None without a real rectangle.
    fn centre(&self) -> Option<(i32, i32)> {
        let (x, y, w, h) = (self.x?, self.y?, self.width?, self.height?);
        if !(w > 0.0 && h > 0.0 && x.is_finite() && y.is_finite()) {
            return None;
        }
        Some(((x + w / 2.0).round() as i32, (y + h / 2.0).round() as i32))
    }
}

fn aim(app: &AppHandle, event: &PointerEvent, turn: u64) -> Result<(), String> {
    let Some((cx, cy)) = event.centre() else {
        return Ok(());
    };
    let win = window(app)?;
    let scale = win.scale_factor().unwrap_or(1.0);
    let tip = (TIP * scale).round() as i32;
    // The driver gives physical screen pixels; the tip lands on the middle of the control.
    let to = (cx - tip, cy - tip);
    let shown = win.is_visible().unwrap_or(false);
    let from = if shown {
        win.outer_position().map(|p| (p.x, p.y)).unwrap_or(to)
    } else {
        // Coming out of hiding: a short glide in from above and to the left of the control.
        let lead = (48.0 * scale).round() as i32;
        (to.0 - lead, to.1 - lead)
    };
    let _ = win.emit_to(
        LABEL,
        "pointer-aim",
        event.action.clone().unwrap_or_default(),
    );
    let _ = win.set_position(PhysicalPosition::new(from.0, from.1));
    if !shown {
        // Not focusable, so tao shows it without activating it (SW_SHOWNOACTIVATE).
        let _ = win.show();
    }
    std::thread::spawn(move || glide(win, from, to, turn));
    Ok(())
}

fn glide(win: WebviewWindow, from: (i32, i32), to: (i32, i32), turn: u64) {
    let steps = (GLIDE_MS / STEP_MS).max(1);
    for i in 1..=steps {
        if TURN.load(Ordering::SeqCst) != turn {
            return;
        }
        let t = i as f64 / steps as f64;
        let ease = 1.0 - (1.0 - t).powi(3);
        let x = from.0 + ((to.0 - from.0) as f64 * ease).round() as i32;
        let y = from.1 + ((to.1 - from.1) as f64 * ease).round() as i32;
        let _ = win.set_position(PhysicalPosition::new(x, y));
        std::thread::sleep(Duration::from_millis(STEP_MS));
    }
}

fn hide_later(app: AppHandle, turn: u64) {
    std::thread::spawn(move || {
        std::thread::sleep(Duration::from_millis(HIDE_AFTER_MS));
        if TURN.load(Ordering::SeqCst) == turn {
            if let Some(win) = app.get_webview_window(LABEL) {
                let _ = win.hide();
            }
        }
    });
}

fn window(app: &AppHandle) -> Result<WebviewWindow, String> {
    if let Some(win) = app.get_webview_window(LABEL) {
        return Ok(win);
    }
    let win = WebviewWindowBuilder::new(app, LABEL, WebviewUrl::App("index.html#pointer".into()))
        .title("SPA pointer")
        .inner_size(SIZE, SIZE)
        .resizable(false)
        .decorations(false)
        .transparent(true)
        .shadow(false)
        .always_on_top(true)
        .skip_taskbar(true)
        // WS_EX_NOACTIVATE: the app SPA works in keeps the focus.
        .focusable(false)
        .focused(false)
        .visible(false)
        .build()
        .map_err(|e| e.to_string())?;
    // WS_EX_TRANSPARENT | WS_EX_LAYERED: every click goes to the window underneath.
    let _ = win.set_ignore_cursor_events(true);
    exclude_from_capture(&win);
    Ok(win)
}

/// Left out of screenshots and recordings, so a model never sees SPA's pointer covering the
/// control it looks for (ADR-0071).
fn exclude_from_capture(win: &WebviewWindow) {
    #[cfg(windows)]
    if let Ok(raw) = win.hwnd() {
        use windows::Win32::Foundation::HWND;
        use windows::Win32::UI::WindowsAndMessaging::{
            SetWindowDisplayAffinity, WDA_EXCLUDEFROMCAPTURE,
        };
        // SAFETY: changes the display affinity of SPA's own, live window only.
        let _ = unsafe { SetWindowDisplayAffinity(HWND(raw.0 as _), WDA_EXCLUDEFROMCAPTURE) };
    }
    #[cfg(not(windows))]
    let _ = win;
}

#[cfg(test)]
mod tests {
    use super::PointerEvent;

    fn parse(json: &str) -> PointerEvent {
        serde_json::from_str(json).expect("a pointer event")
    }

    #[test]
    fn the_core_envelope_with_whole_or_fractional_pixels_is_read() {
        let event = parse(
            r#"{"schema":"1","seq":7,"timestamp":"t","session_id":"s","phase":"aim",
                "action":"click","pid":1,"window_id":2,"x":100.4,"y":50,"width":40,"height":20.6}"#,
        );
        assert_eq!(event.centre(), Some((120, 60)));
        let done = parse(r#"{"seq":8,"phase":"done","ok":true,"window_id":2}"#);
        assert_eq!((done.phase.as_str(), done.ok), ("done", Some(true)));
        assert_eq!(done.centre(), None);
    }

    #[test]
    fn an_empty_rectangle_is_not_pointed_at() {
        let event = parse(r#"{"phase":"aim","x":1,"y":1,"width":0,"height":20}"#);
        assert_eq!(event.centre(), None);
    }
}
