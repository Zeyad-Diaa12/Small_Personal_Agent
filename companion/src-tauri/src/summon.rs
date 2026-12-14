//! Global summon context capture (privacy-gated, push-only).
//!
//! Runs strictly in response to the user pressing the global Summon key (`shortcuts.rs`)
//! (never exposed as a pull-style JS command). Before reading any text, checks the foreground
//! window against the private-window blocklist matching
//! `packages/spa-core/src/spa_core/integrations/private_windows.py` plus user-configured
//! `excluded_apps`. Bounded UIA `TextPattern::GetSelection` capture (the focused control, then a
//! few of its parents in the same app) runs on a worker thread with a hard timeout and fails
//! closed on password fields, private windows, stale handles, or timeouts. Never touches the
//! clipboard or sends synthetic `Ctrl+C`.

use serde::Serialize;
use std::sync::Mutex;
use std::time::Duration;

/// Hard upper bound for foreground inspection + UIA selection capture. Chromium-based apps
/// build their accessibility tree on the first request, which can take a few hundred ms, so
/// this stays short enough to feel instant but long enough for that first read.
pub(crate) const CAPTURE_TIMEOUT: Duration = Duration::from_millis(600);
/// How many parents of the focused control are checked for the selection.
const MAX_SELECTION_ANCESTORS: usize = 12;
/// Maximum characters retained for captured text selection.
pub(crate) const MAX_SELECTION_CHARS: usize = 2000;
/// Maximum characters retained for a window title.
pub(crate) const MAX_TITLE_CHARS: usize = 160;

/// Executable names (lower case) matching `private_windows.py::PRIVATE_APPS`.
pub(crate) const PRIVATE_APPS: &[&str] = &[
    "1password.exe",
    "bitwarden.exe",
    "dashlane.exe",
    "enpass.exe",
    "keepass.exe",
    "keepassxc.exe",
    "keeper.exe",
    "lastpass.exe",
    "nordpass.exe",
    "proton pass.exe",
    "roboform.exe",
    "credentialuibroker.exe", // Windows credential prompt
    "consent.exe",            // UAC elevation prompt
    "logonui.exe",            // sign-in screen
];

/// Password-manager brand substrings matched in window titles (matching `private_windows.py`).
const PRIVATE_BRANDS: &[&str] = &[
    "1password",
    "bitwarden",
    "dashlane",
    "enpass",
    "keepass",
    "lastpass",
    "nordpass",
    "proton pass",
    "roboform",
];

/// Private-browsing title markers (case-insensitive word-boundary match, matching
/// `private_windows.py::PRIVATE_TITLES`).
const PRIVATE_TITLE_PHRASES: &[&str] = &[
    "inprivate",
    "incognito",
    "private browsing",
    "private window",
];

/// Managed Tauri state: whether Summon may read the selection, and the apps it never reads.
/// The Summon key itself lives in `shortcuts.rs` (ADR-0062).
#[derive(Default)]
pub(crate) struct SummonState(pub(crate) Mutex<SummonConfig>);

#[derive(Default)]
pub(crate) struct SummonConfig {
    pub(crate) read_selection: bool,
    pub(crate) excluded_apps: Vec<String>,
}

/// Set what Summon may read (the non-key half of the old `set_summon_shortcut`).
#[tauri::command]
pub(crate) fn set_summon_options(
    state: tauri::State<'_, SummonState>,
    read_selection: Option<bool>,
    excluded_apps: Option<Vec<String>>,
) {
    let mut cfg = state.0.lock().unwrap_or_else(|e| e.into_inner());
    if let Some(allow_read) = read_selection {
        cfg.read_selection = allow_read;
    }
    if let Some(list) = excluded_apps {
        cfg.excluded_apps = list;
    }
}

/// The Summon key was pressed: read what the user allowed, off the hotkey thread, and send it
/// to the companion window.
pub(crate) fn on_summon<R: tauri::Runtime>(app: &tauri::AppHandle<R>) {
    use tauri::{Emitter, Manager};
    let (read_selection, excluded_apps) = {
        let Some(state) = app.try_state::<SummonState>() else {
            return;
        };
        let cfg = state.0.lock().unwrap_or_else(|e| e.into_inner());
        (cfg.read_selection, cfg.excluded_apps.clone())
    };
    // Capture on a background thread so the OS hotkey hook returns immediately.
    let handle = app.clone();
    std::thread::spawn(move || {
        let payload = if read_selection {
            capture_foreground_context(excluded_apps)
        } else {
            cursor_only_payload()
        };
        // Meant for the companion window only (ADR-0059 §2). A webview's global `listen`
        // (target Any) still receives it, so no other window may subscribe.
        let _ = handle.emit_to("main", "summon-activated", payload);
    });
}

/// Sanitized payload emitted on `summon-activated`.
#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
pub(crate) struct SummonPayload {
    pub(crate) cursor: Option<(i32, i32)>,
    pub(crate) app: Option<String>,
    pub(crate) title: Option<String>,
    pub(crate) selection: Option<String>,
    pub(crate) blocked_reason: Option<String>,
}

fn normalize_exe_name(raw: &str) -> String {
    let trimmed = raw.trim().to_ascii_lowercase();
    let base = trimmed
        .rsplit(['\\', '/'])
        .next()
        .unwrap_or(trimmed.as_str());
    base.to_string()
}

fn strip_exe(name: &str) -> &str {
    name.strip_suffix(".exe").unwrap_or(name)
}

/// Whether `exe` (full path, filename, or stem) belongs to a blocked private app.
pub(crate) fn is_private_app(exe: &str) -> bool {
    let name = normalize_exe_name(exe);
    if name.is_empty() {
        return false;
    }
    let stem = strip_exe(&name);
    PRIVATE_APPS
        .iter()
        .any(|&p| name == p || stem == strip_exe(p))
}

fn is_word_byte(b: u8) -> bool {
    b.is_ascii_alphanumeric() || b == b'_'
}

fn contains_word_phrase_ci(haystack: &str, phrase_lower: &str) -> bool {
    let h = haystack.to_ascii_lowercase();
    let hb = h.as_bytes();
    let pb = phrase_lower.as_bytes();
    if pb.is_empty() || pb.len() > hb.len() {
        return false;
    }
    let mut start = 0;
    while let Some(rel) = h[start..].find(phrase_lower) {
        let idx = start + rel;
        let end = idx + pb.len();
        let left_ok = idx == 0 || !is_word_byte(hb[idx - 1]);
        let right_ok = end == hb.len() || !is_word_byte(hb[end]);
        if left_ok && right_ok {
            return true;
        }
        start = idx + 1;
    }
    false
}

/// Whether a window title indicates private browsing (InPrivate, Incognito, etc.).
pub(crate) fn is_private_title(title: &str) -> bool {
    PRIVATE_TITLE_PHRASES
        .iter()
        .any(|phrase| contains_word_phrase_ci(title, phrase))
}

/// Whether a window title names a known password manager brand.
pub(crate) fn is_private_brand_title(title: &str) -> bool {
    let lower = title.to_ascii_lowercase();
    PRIVATE_BRANDS.iter().any(|brand| lower.contains(brand))
}

/// Whether `exe` matches any entry in the user's `excluded_apps` list.
pub(crate) fn is_excluded_app(exe: &str, excluded_apps: &[String]) -> bool {
    let name = normalize_exe_name(exe);
    if name.is_empty() {
        return false;
    }
    let stem = strip_exe(&name);
    excluded_apps.iter().any(|entry| {
        let e = normalize_exe_name(entry);
        !e.is_empty() && (name == e || stem == strip_exe(&e))
    })
}

/// Evaluate the privacy blocklist BEFORE any UIA inspection or text capture.
pub(crate) fn check_privacy_block(
    exe: Option<&str>,
    title: &str,
    excluded_apps: &[String],
) -> Option<&'static str> {
    if is_private_title(title) {
        return Some("private_window");
    }
    if let Some(app) = exe {
        if is_private_app(app) {
            return Some("private_app");
        }
    }
    if is_private_brand_title(title) {
        return Some("private_app");
    }
    if let Some(app) = exe {
        if is_excluded_app(app, excluded_apps) {
            return Some("excluded_app");
        }
    }
    None
}

/// Sanitize and truncate captured selection text (preserving newlines/tabs, stripping NUL and
/// other control characters, bounded to `max_chars` Unicode scalar values).
pub(crate) fn sanitize_selection(raw: &str, max_chars: usize) -> Option<String> {
    let mut out = String::with_capacity(raw.len().min(max_chars));
    let mut chars = raw.chars().peekable();
    while let Some(c) = chars.next() {
        let mapped = match c {
            '\r' => {
                if chars.peek() == Some(&'\n') {
                    chars.next();
                }
                '\n'
            }
            '\n' | '\t' => c,
            c if c.is_control() => continue,
            other => other,
        };
        out.push(mapped);
    }
    let trimmed = out.trim();
    if trimmed.is_empty() {
        return None;
    }
    let truncated: String = trimmed.chars().take(max_chars).collect();
    Some(truncated)
}

/// Sanitize and truncate a single-line window title.
pub(crate) fn sanitize_title(raw: &str, max_chars: usize) -> Option<String> {
    let mut out = String::with_capacity(raw.len().min(max_chars));
    let mut prev_space = false;
    for c in raw.chars() {
        if c == '\r' || c == '\n' || c == '\t' || c == ' ' {
            if !prev_space && !out.is_empty() {
                out.push(' ');
                prev_space = true;
            }
        } else if !c.is_control() {
            out.push(c);
            prev_space = false;
        }
    }
    let trimmed = out.trim();
    if trimmed.is_empty() {
        return None;
    }
    let truncated: String = trimmed.chars().take(max_chars).collect();
    Some(truncated)
}

/// Build a cursor-only payload without reading any foreground window or UIA selection
/// when `summon_read_selection` is disabled (ADR-0059 §2).
pub(crate) fn cursor_only_payload() -> SummonPayload {
    SummonPayload {
        cursor: crate::input::cursor_position(),
        app: None,
        title: None,
        selection: None,
        blocked_reason: None,
    }
}

/// One-shot foreground window inspection + bounded UIA `TextPattern::GetSelection` capture
/// on a worker thread with a hard `CAPTURE_TIMEOUT`.
pub(crate) fn capture_foreground_context(excluded_apps: Vec<String>) -> SummonPayload {
    let cursor = crate::input::cursor_position();
    let (tx, rx) = std::sync::mpsc::channel();
    std::thread::spawn(move || {
        let res = capture_inner(cursor, &excluded_apps);
        let _ = tx.send(res);
    });
    match rx.recv_timeout(CAPTURE_TIMEOUT) {
        Ok(payload) => payload,
        Err(_) => SummonPayload {
            cursor,
            app: None,
            title: None,
            selection: None,
            blocked_reason: Some("timeout".to_string()),
        },
    }
}

#[cfg(not(windows))]
fn capture_inner(cursor: Option<(i32, i32)>, _excluded_apps: &[String]) -> SummonPayload {
    SummonPayload {
        cursor,
        app: None,
        title: None,
        selection: None,
        blocked_reason: Some("unsupported_platform".to_string()),
    }
}

#[cfg(windows)]
fn capture_inner(cursor: Option<(i32, i32)>, excluded_apps: &[String]) -> SummonPayload {
    use windows::core::PWSTR;
    use windows::Win32::Foundation::{CloseHandle, HWND};
    use windows::Win32::System::Com::{
        CoCreateInstance, CoInitializeEx, CoUninitialize, CLSCTX_INPROC_SERVER,
        COINIT_MULTITHREADED,
    };
    use windows::Win32::System::Threading::{
        OpenProcess, QueryFullProcessImageNameW, PROCESS_NAME_WIN32,
        PROCESS_QUERY_LIMITED_INFORMATION,
    };
    use windows::Win32::UI::Accessibility::{
        CUIAutomation, IUIAutomation, IUIAutomationElement, IUIAutomationTextPattern,
        UIA_TextPatternId,
    };
    use windows::Win32::UI::WindowsAndMessaging::{
        GetForegroundWindow, GetGUIThreadInfo, GetWindowLongW, GetWindowTextLengthW,
        GetWindowTextW, GetWindowThreadProcessId, IsWindow, ES_PASSWORD, GUITHREADINFO, GWL_STYLE,
    };

    struct ComGuard(bool);
    impl Drop for ComGuard {
        fn drop(&mut self) {
            if self.0 {
                // SAFETY: matches a successful CoInitializeEx on this worker thread.
                unsafe { CoUninitialize() };
            }
        }
    }

    // SAFETY: GetForegroundWindow and IsWindow read OS window state only.
    let hwnd: HWND = unsafe { GetForegroundWindow() };
    if hwnd.0.is_null() || unsafe { !IsWindow(Some(hwnd)).as_bool() } {
        return SummonPayload {
            cursor,
            app: None,
            title: None,
            selection: None,
            blocked_reason: Some("no_window".to_string()),
        };
    }

    let mut pid: u32 = 0;
    // SAFETY: pid is a valid out-pointer; hwnd was validated by IsWindow.
    let thread_id = unsafe { GetWindowThreadProcessId(hwnd, Some(&mut pid)) };
    if pid == 0 {
        return SummonPayload {
            cursor,
            app: None,
            title: None,
            selection: None,
            blocked_reason: Some("stale_window".to_string()),
        };
    }
    if pid == std::process::id() {
        return SummonPayload {
            cursor,
            app: None,
            title: None,
            selection: None,
            blocked_reason: Some("self_window".to_string()),
        };
    }

    // Read process image name (always closed via CloseHandle).
    let exe_name: Option<String> = unsafe {
        OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, false, pid)
            .ok()
            .and_then(|handle| {
                let mut buf = vec![0u16; 1024];
                let mut len = buf.len() as u32;
                let ok = QueryFullProcessImageNameW(
                    handle,
                    PROCESS_NAME_WIN32,
                    PWSTR(buf.as_mut_ptr()),
                    &mut len,
                )
                .is_ok();
                let _ = CloseHandle(handle);
                if ok && len > 0 {
                    let full = String::from_utf16_lossy(&buf[..len as usize]);
                    Some(normalize_exe_name(&full))
                } else {
                    None
                }
            })
    };

    // Read window title.
    let raw_title: String = unsafe {
        let len = GetWindowTextLengthW(hwnd);
        if len > 0 {
            let mut buf = vec![0u16; (len as usize) + 1];
            let read = GetWindowTextW(hwnd, &mut buf);
            if read > 0 {
                String::from_utf16_lossy(&buf[..read as usize])
            } else {
                String::new()
            }
        } else {
            String::new()
        }
    };

    // Privacy gate BEFORE any focus/UIA inspection or text capture.
    if let Some(reason) = check_privacy_block(exe_name.as_deref(), &raw_title, excluded_apps) {
        return SummonPayload {
            cursor,
            app: if reason == "excluded_app" {
                exe_name
            } else {
                None
            },
            title: None,
            selection: None,
            blocked_reason: Some(reason.to_string()),
        };
    }

    let safe_title = sanitize_title(&raw_title, MAX_TITLE_CHARS);

    // Check focused control for classic Win32 ES_PASSWORD style before UIA.
    if thread_id != 0 {
        let mut gui = GUITHREADINFO {
            cbSize: std::mem::size_of::<GUITHREADINFO>() as u32,
            ..Default::default()
        };
        // SAFETY: cbSize is set to size_of::<GUITHREADINFO>().
        if unsafe { GetGUIThreadInfo(thread_id, &mut gui) }.is_ok() && !gui.hwndFocus.0.is_null() {
            let style = unsafe { GetWindowLongW(gui.hwndFocus, GWL_STYLE) } as u32;
            if (style & (ES_PASSWORD as u32)) != 0 {
                return SummonPayload {
                    cursor,
                    app: exe_name,
                    title: safe_title,
                    selection: None,
                    blocked_reason: Some("password_field".to_string()),
                };
            }
        }
    }

    // Initialize COM on this dedicated worker thread and read UIA TextPattern::GetSelection.
    let com_hr = unsafe { CoInitializeEx(None, COINIT_MULTITHREADED) };
    let _com_guard = ComGuard(com_hr.is_ok());

    let automation: IUIAutomation =
        match unsafe { CoCreateInstance(&CUIAutomation, None, CLSCTX_INPROC_SERVER) } {
            Ok(a) => a,
            Err(_) => {
                return SummonPayload {
                    cursor,
                    app: exe_name,
                    title: safe_title,
                    selection: None,
                    blocked_reason: None,
                };
            }
        };

    // Verify the foreground handle is still alive before inspecting focus.
    if unsafe { !IsWindow(Some(hwnd)).as_bool() } {
        return SummonPayload {
            cursor,
            app: exe_name,
            title: safe_title,
            selection: None,
            blocked_reason: Some("stale_window".to_string()),
        };
    }

    let focused = match unsafe { automation.GetFocusedElement() } {
        Ok(el) => el,
        Err(_) => {
            return SummonPayload {
                cursor,
                app: exe_name,
                title: safe_title,
                selection: None,
                blocked_reason: None,
            };
        }
    };

    // Fail closed if focused UIA element belongs to another process (stale or cross-window race).
    match unsafe { focused.CurrentProcessId() } {
        Ok(el_pid) if el_pid as u32 == pid => {}
        _ => {
            return SummonPayload {
                cursor,
                app: exe_name,
                title: safe_title,
                selection: None,
                blocked_reason: Some("stale_window".to_string()),
            };
        }
    }

    // Fail closed on UIA IsPassword controls (Chromium/Electron/XAML/UWP password fields).
    match unsafe { focused.CurrentIsPassword() } {
        Ok(b) if b.as_bool() => {
            return SummonPayload {
                cursor,
                app: exe_name,
                title: safe_title,
                selection: None,
                blocked_reason: Some("password_field".to_string()),
            };
        }
        Err(_) => {
            return SummonPayload {
                cursor,
                app: exe_name,
                title: safe_title,
                selection: None,
                blocked_reason: Some("password_check_failed".to_string()),
            };
        }
        Ok(_) => {}
    }

    // Bounded UIA TextPattern::GetSelection only — never touches clipboard or sends Ctrl+C.
    // `None`: the element offers no text pattern; `Some(None)`: it does, but nothing is selected.
    let read_selection = |el: &IUIAutomationElement| -> Option<Option<String>> {
        let ranges = unsafe {
            let pattern = el
                .GetCurrentPatternAs::<IUIAutomationTextPattern>(UIA_TextPatternId)
                .ok()?;
            match pattern.GetSelection() {
                Ok(ranges) => ranges,
                Err(_) => return Some(None),
            }
        };
        let count = unsafe { ranges.Length() }.unwrap_or(0).clamp(0, 16);
        let mut combined = String::new();
        for i in 0..count {
            let remaining = MAX_SELECTION_CHARS.saturating_sub(combined.chars().count());
            if remaining == 0 {
                break;
            }
            let Ok(range) = (unsafe { ranges.GetElement(i) }) else {
                continue;
            };
            if let Ok(bstr) = unsafe { range.GetText(remaining as i32) } {
                let part = bstr.to_string();
                if !part.is_empty() {
                    if !combined.is_empty() {
                        combined.push('\n');
                    }
                    combined.push_str(&part);
                }
            }
        }
        Some(sanitize_selection(&combined, MAX_SELECTION_CHARS))
    };

    // The focused control often is not the one that owns the selection: in a browser or a
    // document app, keyboard focus sits on a link, a cell or a pane while the selected text
    // belongs to the document around it. Walk up a bounded number of parents in the same
    // process and use the first selection found. Every parent is password-checked too.
    let walker = unsafe { automation.ControlViewWalker() }.ok();
    let mut element = Some(focused);
    let mut saw_text_pattern = false;
    let mut selection: Option<String> = None;
    for _ in 0..=MAX_SELECTION_ANCESTORS {
        let Some(el) = element.take() else {
            break;
        };
        match unsafe { el.CurrentIsPassword() } {
            Ok(b) if b.as_bool() => {
                return SummonPayload {
                    cursor,
                    app: exe_name,
                    title: safe_title,
                    selection: None,
                    blocked_reason: Some("password_field".to_string()),
                };
            }
            Ok(_) => {}
            Err(_) => break,
        }
        if let Some(found) = read_selection(&el) {
            saw_text_pattern = true;
            if found.is_some() {
                selection = found;
                break;
            }
        }
        element = walker
            .as_ref()
            .and_then(|w| unsafe { w.GetParentElement(&el) }.ok())
            .filter(
                |parent| matches!(unsafe { parent.CurrentProcessId() }, Ok(p) if p as u32 == pid),
            );
    }

    SummonPayload {
        cursor,
        app: exe_name,
        title: safe_title,
        selection,
        // Say so when nothing around the focus shares its text with Windows accessibility, so
        // the user is not left guessing; an app that can share it but has nothing selected
        // stays silent.
        blocked_reason: (!saw_text_pattern).then(|| "no_text_access".to_string()),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn matches_private_apps_with_paths_and_case() {
        assert!(is_private_app("1Password.exe"));
        assert!(is_private_app(r"C:\Program Files\KeePassXC\keepassxc.exe"));
        assert!(is_private_app("Bitwarden"));
        assert!(is_private_app("CredentialUIBroker.exe"));
        assert!(is_private_app("consent.exe"));
        assert!(is_private_app("LogonUI.exe"));
        assert!(is_private_app("Proton Pass.exe"));
        assert!(!is_private_app("notepad.exe"));
        assert!(!is_private_app("code.exe"));
        assert!(!is_private_app(""));
    }

    #[test]
    fn matches_private_titles_with_word_boundaries() {
        assert!(is_private_title("New Tab - InPrivate - Microsoft Edge"));
        assert!(is_private_title("Google Chrome (Incognito)"));
        assert!(is_private_title("Mozilla Firefox Private Browsing"));
        assert!(is_private_title("Brave - Private window"));
        assert!(!is_private_title("My Privateer Game - Steam"));
        assert!(!is_private_title("quarterly-report.docx - Word"));
    }

    #[test]
    fn custom_excluded_apps_block_before_reading() {
        let excluded = vec!["Slack.exe".to_string(), "signal".to_string()];
        assert_eq!(
            check_privacy_block(Some(r"C:\Apps\slack.exe"), "Team chat", &excluded),
            Some("excluded_app")
        );
        assert_eq!(
            check_privacy_block(Some("signal.exe"), "Messages", &excluded),
            Some("excluded_app")
        );
        assert_eq!(
            check_privacy_block(Some("notepad.exe"), "Notes", &excluded),
            None
        );
    }

    #[test]
    fn privacy_block_prioritizes_private_titles_and_brands() {
        let excluded = vec![];
        assert_eq!(
            check_privacy_block(Some("msedge.exe"), "Bank - InPrivate", &excluded),
            Some("private_window")
        );
        assert_eq!(
            check_privacy_block(Some("msedge.exe"), "Bitwarden - Vault", &excluded),
            Some("private_app")
        );
        assert_eq!(
            check_privacy_block(Some("keepass.exe"), "Passwords.kdbx", &excluded),
            Some("private_app")
        );
    }

    #[test]
    fn sanitizes_and_truncates_selection_and_titles() {
        assert_eq!(sanitize_selection("   \0\x07  ", 100), None);
        assert_eq!(
            sanitize_selection("  hello\r\nworld\x00!\t\x1b[31mok  ", 100),
            Some("hello\nworld!\t[31mok".to_string())
        );
        let long = "a".repeat(50);
        assert_eq!(sanitize_selection(&long, 10), Some("a".repeat(10)));

        // Multi-byte UTF-8 truncation never splits a char.
        let unicode = "é".repeat(20);
        assert_eq!(sanitize_selection(&unicode, 5), Some("é".repeat(5)));

        assert_eq!(
            sanitize_title("  My\tTitle\r\nLine 2\x00  ", 40),
            Some("My Title Line 2".to_string())
        );
        assert_eq!(sanitize_title("abcdef", 4), Some("abcd".to_string()));
    }
}
