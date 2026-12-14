//! Where the companion window is: the chat beside the character on the side facing the
//! screen centre, gliding to a corner to sleep and back, and the first-start position.

use serde::{Deserialize, Serialize};
use std::sync::Mutex;
use std::time::Duration;
use tauri::{AppHandle, Manager, PhysicalPosition, PhysicalSize, WebviewWindow};

/// Supported layout modes for the companion window (`closed`, compact `hud`, or full `chat`).
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub(crate) enum LayoutMode {
    #[default]
    Closed,
    Hud,
    Chat,
}

/// Where the companion window is: the layout mode, which side of the character any open panel
/// sits on, and where the character was before it went to sleep in a corner.
#[derive(Default)]
pub(crate) struct Placement(Mutex<PlacementState>);

#[derive(Default)]
pub(crate) struct PlacementState {
    mode: LayoutMode,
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
        place.mode = if chat {
            LayoutMode::Chat
        } else {
            LayoutMode::Closed
        };
        place.chat = chat;
        place.chat_left = chat_left;
        Ok(chat_left)
    })
    .await
    .map_err(|e| e.to_string())?
}

/// Physical work area rectangle `(x, y, width, height)`.
pub(crate) type WorkArea = (i32, i32, i32, i32);

/// Logical dimensions for the character stage and optional side panel (HUD or chat).
#[derive(Clone, Copy, Debug)]
pub(crate) struct LayoutDims {
    pub(crate) stage_w: f64,
    pub(crate) stage_h: f64,
    pub(crate) panel_w: f64,
    pub(crate) panel_h: f64,
}

/// Result of computing a physical window rectangle near a cursor point.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) struct CursorLayout {
    pub(crate) x: i32,
    pub(crate) y: i32,
    pub(crate) w: i32,
    pub(crate) h: i32,
    pub(crate) panel_left: bool,
}

/// Compute the physical window size and clamped position near `cursor` (in physical pixels)
/// for any of the three layout modes (`closed` | `hud` | `chat`), respecting multi-DPI scaling
/// and negative-coordinate multi-monitor work areas.
pub(crate) fn compute_near_cursor(
    cursor: (i32, i32),
    mode: LayoutMode,
    dims: LayoutDims,
    scale: f64,
    area: WorkArea,
) -> CursorLayout {
    let scale = if scale.is_finite() && scale > 0.0 {
        scale
    } else {
        1.0
    };
    let px = |v: f64| (v.max(0.0) * scale).round() as i32;
    let sw = px(dims.stage_w).max(1);
    let sh = px(dims.stage_h).max(1);
    let has_panel = mode != LayoutMode::Closed;
    let (pw, ph) = if has_panel {
        (px(dims.panel_w), px(dims.panel_h))
    } else {
        (0, 0)
    };

    let raw_w = if has_panel { sw + pw } else { sw };
    let raw_h = if has_panel { sh.max(ph) } else { sh };
    let w = raw_w.min(area.2.max(1));
    let h = raw_h.min(area.3.max(1));

    // Place the open panel facing the centre of the monitor containing the cursor.
    let panel_left = cursor.0 > area.0 + area.2 / 2;
    let offset = px(14.0);
    let raw_x = if panel_left {
        cursor.0 - w - offset
    } else {
        cursor.0 + offset
    };
    let raw_y = cursor.1 - h / 2;
    let (x, y) = clamp_into(raw_x, raw_y, w, h, area);
    CursorLayout {
        x,
        y,
        w,
        h,
        panel_left,
    }
}

/// Find the work area and DPI scale of the monitor containing physical point `(cx, cy)`.
fn monitor_for_cursor(win: &WebviewWindow, cx: i32, cy: i32) -> Result<(WorkArea, f64), String> {
    if let Ok(monitors) = win.available_monitors() {
        for m in monitors {
            let pos = m.position();
            let size = m.size();
            let in_x = cx >= pos.x && cx < pos.x + size.width as i32;
            let in_y = cy >= pos.y && cy < pos.y + size.height as i32;
            if in_x && in_y {
                let area = m.work_area();
                return Ok((
                    (
                        area.position.x,
                        area.position.y,
                        area.size.width as i32,
                        area.size.height as i32,
                    ),
                    m.scale_factor(),
                ));
            }
        }
    }
    let area = work_area(win)?;
    let scale = win.scale_factor().unwrap_or(1.0);
    Ok((area, scale))
}

/// Place and size the companion window near the cursor (in physical coordinates) for one of
/// the three layout modes (`closed` | `hud` | `chat`). Returns true when the panel sits on the
/// character's left.
#[tauri::command]
#[allow(clippy::too_many_arguments)]
pub(crate) async fn place_near_cursor(
    app: AppHandle,
    cursor_x: Option<i32>,
    cursor_y: Option<i32>,
    mode: LayoutMode,
    stage_w: f64,
    stage_h: f64,
    panel_w: Option<f64>,
    panel_h: Option<f64>,
) -> Result<bool, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let win = main_window(&app)?;
        let (cx, cy) = match (cursor_x, cursor_y) {
            (Some(x), Some(y)) => (x, y),
            _ => crate::input::cursor_position().ok_or("cursor position unknown")?,
        };
        GLIDE.fetch_add(1, std::sync::atomic::Ordering::SeqCst);
        let (area, scale) = monitor_for_cursor(&win, cx, cy)?;
        let layout = compute_near_cursor(
            (cx, cy),
            mode,
            LayoutDims {
                stage_w,
                stage_h,
                panel_w: panel_w.unwrap_or(0.0),
                panel_h: panel_h.unwrap_or(0.0),
            },
            scale,
            area,
        );
        // Move first: crossing to a monitor with another scale makes Windows rescale the
        // window (WM_DPICHANGED). The size, in the target monitor's pixels, is set once the
        // window is there, and the position again in case the rescale shifted it.
        let at = PhysicalPosition::new(layout.x, layout.y);
        win.set_position(at).map_err(|e| e.to_string())?;
        win.set_size(PhysicalSize::new(layout.w as u32, layout.h as u32))
            .map_err(|e| e.to_string())?;
        win.set_position(at).map_err(|e| e.to_string())?;
        let state = app.state::<Placement>();
        let mut place = state.0.lock().map_err(|e| e.to_string())?;
        place.mode = mode;
        place.chat = mode != LayoutMode::Closed;
        place.chat_left = layout.panel_left;
        Ok(layout.panel_left)
    })
    .await
    .map_err(|e| e.to_string())?
}

/// How fast the character walks: logical pixels a second, and the shortest and longest walk in
/// seconds whatever the distance.
#[derive(Clone, Copy)]
pub(crate) struct Pace {
    speed: f64,
    shortest: f64,
    longest: f64,
}

/// Strolling off to bed, and back at a trot: someone is waiting for it then.
const TO_BED: Pace = Pace {
    speed: 900.0,
    shortest: 0.35,
    longest: 1.3,
};
const BACK: Pace = Pace {
    speed: 1500.0,
    shortest: 0.25,
    longest: 0.7,
};

impl Pace {
    fn seconds(self, distance: f64) -> f64 {
        (distance / self.speed).clamp(self.shortest, self.longest)
    }
}

/// How far along a walk is (0 to 1) after `elapsed` of `seconds`: a gentle start and stop.
fn progress(elapsed: f64, seconds: f64) -> f64 {
    let t = (elapsed / seconds).clamp(0.0, 1.0);
    t * t * (3.0 - 2.0 * t)
}

/// Walk the window to `to` (the character plays its walk cycle meanwhile), or jump when
/// `animate` is false (reduced motion). Follows the clock, so a slow frame never makes the walk
/// longer. Stops early if a newer glide starts.
pub(crate) fn glide(
    win: &WebviewWindow,
    from: PhysicalPosition<i32>,
    to: (i32, i32),
    animate: bool,
    pace: Pace,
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
    if distance < 1.0 {
        return;
    }
    let seconds = pace.seconds(distance);
    let start = std::time::Instant::now();
    let mut at = (from.x, from.y);
    while GLIDE.load(Ordering::SeqCst) == me {
        let elapsed = start.elapsed().as_secs_f64();
        let e = progress(elapsed, seconds);
        let next = (
            (f64::from(from.x) + dx * e).round() as i32,
            (f64::from(from.y) + dy * e).round() as i32,
        );
        if next != at {
            let _ = win.set_position(PhysicalPosition::new(next.0, next.1));
            at = next;
        }
        if elapsed >= seconds {
            return;
        }
        std::thread::sleep(Duration::from_millis(8));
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
        glide(&win, pos, (x, y), animate, TO_BED);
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
        glide(&win, pos, to, animate, BACK);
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
    use super::{
        clamp_into, compute_near_cursor, follow, progress, LayoutDims, LayoutMode, BACK, TO_BED,
    };

    #[test]
    fn a_walk_is_short_at_any_distance_and_quicker_on_the_way_back() {
        assert_eq!(TO_BED.seconds(10.0), 0.35);
        assert_eq!(BACK.seconds(5_000.0), 0.7);
        for distance in [50.0, 600.0, 1_500.0, 5_000.0] {
            assert!(BACK.seconds(distance) < TO_BED.seconds(distance));
        }
    }

    #[test]
    fn a_walk_starts_and_stops_gently_and_ends_on_the_spot() {
        assert_eq!(progress(0.0, 0.7), 0.0);
        assert_eq!(progress(0.35, 0.7), 0.5);
        assert_eq!(progress(2.0, 0.7), 1.0); // a late frame lands, it does not overshoot
        assert!(progress(0.07, 0.7) < 0.1);
    }

    #[test]
    fn the_window_keeps_its_offset_from_the_cursor() {
        assert_eq!(follow((100, 200), (150, 260), (150, 260)), (100, 200));
        assert_eq!(follow((100, 200), (150, 260), (90, 300)), (40, 240));
        assert_eq!(follow((-50, 10), (0, 0), (-20, -5)), (-70, 5));
    }

    #[test]
    fn clamps_into_negative_coordinate_left_monitor() {
        // Secondary 1920x1040 monitor to the left of primary (x = -1920..0).
        let area = (-1920, 0, 1920, 1040);
        // Cursor near the far-left edge on the negative monitor.
        let left_edge = compute_near_cursor(
            (-1910, 50),
            LayoutMode::Hud,
            LayoutDims {
                stage_w: 200.0,
                stage_h: 230.0,
                panel_w: 300.0,
                panel_h: 180.0,
            },
            1.0,
            area,
        );
        assert!(!left_edge.panel_left);
        assert!(left_edge.x >= area.0);
        assert!(left_edge.y >= area.1);
        assert!(left_edge.x + left_edge.w <= area.0 + area.2);
        assert!(left_edge.y + left_edge.h <= area.1 + area.3);

        // Cursor near the right-bottom edge of the negative monitor.
        let right_bottom = compute_near_cursor(
            (-10, 1030),
            LayoutMode::Chat,
            LayoutDims {
                stage_w: 200.0,
                stage_h: 230.0,
                panel_w: 360.0,
                panel_h: 540.0,
            },
            1.0,
            area,
        );
        assert!(right_bottom.panel_left);
        assert!(right_bottom.x >= area.0);
        assert!(right_bottom.y >= area.1);
        assert_eq!(right_bottom.x + right_bottom.w, -24);
        assert_eq!(right_bottom.y + right_bottom.h, 1040);
    }

    #[test]
    fn supports_multi_dpi_and_all_three_layout_modes() {
        // High-DPI (1.5x) monitor above primary (negative Y).
        let area = (0, -1440, 2560, 1400);
        let closed = compute_near_cursor(
            (400, -700),
            LayoutMode::Closed,
            LayoutDims {
                stage_w: 200.0,
                stage_h: 230.0,
                panel_w: 360.0,
                panel_h: 540.0,
            },
            1.5,
            area,
        );
        assert_eq!(closed.w, 300);
        assert_eq!(closed.h, 345);
        assert!(!closed.panel_left);

        let hud = compute_near_cursor(
            (400, -700),
            LayoutMode::Hud,
            LayoutDims {
                stage_w: 200.0,
                stage_h: 230.0,
                panel_w: 320.0,
                panel_h: 160.0,
            },
            1.5,
            area,
        );
        assert_eq!(hud.w, 300 + 480);
        assert_eq!(hud.h, 345);

        let chat = compute_near_cursor(
            (2200, -1430),
            LayoutMode::Chat,
            LayoutDims {
                stage_w: 200.0,
                stage_h: 230.0,
                panel_w: 360.0,
                panel_h: 540.0,
            },
            1.5,
            area,
        );
        assert_eq!(chat.w, 300 + 540);
        assert_eq!(chat.h, 810);
        assert!(chat.panel_left);
        assert_eq!(chat.y, -1440);
    }

    #[test]
    fn oversized_window_clamps_to_work_area() {
        let small = (100, 100, 400, 300);
        let res = compute_near_cursor(
            (250, 200),
            LayoutMode::Chat,
            LayoutDims {
                stage_w: 200.0,
                stage_h: 230.0,
                panel_w: 360.0,
                panel_h: 540.0,
            },
            1.0,
            small,
        );
        assert_eq!((res.x, res.y, res.w, res.h), (100, 100, 400, 300));
        assert_eq!(clamp_into(-50, 500, 100, 100, small), (100, 300));
    }
}
