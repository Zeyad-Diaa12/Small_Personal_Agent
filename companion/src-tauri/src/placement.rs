//! Where the companion window is: the chat beside the character on the side facing the
//! screen centre, gliding to a corner to sleep and back, and the first-start position.

use std::sync::Mutex;
use std::time::Duration;
use tauri::{AppHandle, Manager, PhysicalPosition, PhysicalSize, WebviewWindow};

/// Where the companion window is: the chat open or not, which side of the character the chat
/// is on, and where the character was before it went to sleep in a corner.
#[derive(Default)]
pub(crate) struct Placement(Mutex<PlacementState>);

#[derive(Default)]
pub(crate) struct PlacementState {
    chat: bool,
    chat_left: bool,
    before_sleep: Option<PhysicalPosition<i32>>,
}

/// Counts window glides; a glide stops as soon as a newer one starts (waking mid-walk).
pub(crate) static GLIDE: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);

/// The rectangle of the screen not covered by the taskbar, for the window's monitor.
pub(crate) fn work_area(win: &WebviewWindow) -> Result<(i32, i32, i32, i32), String> {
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

pub(crate) fn clamp_into(x: i32, y: i32, w: i32, h: i32, area: (i32, i32, i32, i32)) -> (i32, i32) {
    let (ax, ay, aw, ah) = area;
    (x.min(ax + aw - w).max(ax), y.min(ay + ah - h).max(ay))
}

pub(crate) fn main_window(app: &AppHandle) -> Result<WebviewWindow, String> {
    app.get_webview_window("main")
        .ok_or_else(|| "no main window".into())
}

/// Size the window for the character alone, or the character with the chat beside it, keeping
/// the character where it is on screen. The chat goes on the side facing the middle of the
/// screen. Returns true when the chat is on the character's left.
#[tauri::command]
pub(crate) async fn place_window(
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
        let (w, h) = (w.min(area.2.max(1)), h.min(area.3.max(1)));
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
pub(crate) fn glide(
    win: &WebviewWindow,
    from: PhysicalPosition<i32>,
    to: (i32, i32),
    animate: bool,
) {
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
pub(crate) async fn sleep_move(
    app: AppHandle,
    corner: String,
    animate: bool,
) -> Result<(), String> {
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
pub(crate) async fn wake_move(app: AppHandle, animate: bool) -> Result<(), String> {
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

/// Where the window goes when the cursor has moved from `start_cursor` to `cursor`: it keeps
/// the offset it had from the cursor when the drag began.
fn follow(start_window: (i32, i32), start_cursor: (i32, i32), cursor: (i32, i32)) -> (i32, i32) {
    (
        start_window.0 + cursor.0 - start_cursor.0,
        start_window.1 + cursor.1 - start_cursor.1,
    )
}

/// The user's drag: move the window with the cursor while the left button is held, and return
/// when it is released. SPA moves the window itself rather than handing it to the system's
/// move loop (`start_dragging`), which stopped moving this window after a WebView2 update.
/// Fails where the cursor position is unknown, so the caller can fall back to that loop.
#[tauri::command]
pub(crate) async fn follow_drag(app: AppHandle) -> Result<(), String> {
    tauri::async_runtime::spawn_blocking(move || {
        let win = main_window(&app)?;
        let start_cursor = crate::input::cursor_position().ok_or("cursor position unknown")?;
        let start = win.outer_position().map_err(|e| e.to_string())?;
        GLIDE.fetch_add(1, std::sync::atomic::Ordering::SeqCst); // stop a walk in progress
        let mut at = (start.x, start.y);
        // A drag never outlasts two minutes, even if the button state reads wrong.
        let deadline = std::time::Instant::now() + Duration::from_secs(120);
        while crate::input::primary_button_down() && std::time::Instant::now() < deadline {
            if let Some(cursor) = crate::input::cursor_position() {
                let to = follow((start.x, start.y), start_cursor, cursor);
                if to != at {
                    let _ = win.set_position(PhysicalPosition::new(to.0, to.1));
                    at = to;
                }
            }
            std::thread::sleep(Duration::from_millis(8));
        }
        Ok(())
    })
    .await
    .map_err(|e| e.to_string())?
}

/// First start: the character stands at the bottom right, above the taskbar.
pub(crate) fn home(app: &AppHandle) {
    let Ok(win) = main_window(app) else { return };
    let (Ok(size), Ok(area)) = (win.outer_size(), work_area(&win)) else {
        return;
    };
    let margin = (24.0 * win.scale_factor().unwrap_or(1.0)) as i32;
    let x = area.0 + area.2 - size.width as i32 - margin;
    let y = area.1 + area.3 - size.height as i32;
    let _ = win.set_position(PhysicalPosition::new(x, y));
}

#[cfg(test)]
mod tests {
    use super::follow;

    #[test]
    fn the_window_keeps_its_offset_from_the_cursor() {
        assert_eq!(follow((100, 200), (150, 260), (150, 260)), (100, 200));
        assert_eq!(follow((100, 200), (150, 260), (90, 300)), (40, 240));
        assert_eq!(follow((-50, 10), (0, 0), (-20, -5)), (-70, 5));
    }
}
