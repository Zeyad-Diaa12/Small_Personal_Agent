//! Attaching images and files to a chat message (ADR-0049): the Windows Open dialog, and
//! reading an image file the user picked or dropped so the web view can shrink it before it is
//! sent. The web view gets no dialog or file permission of its own, only these two commands,
//! and `read_image` reads only a path the user chose: one picked in the dialog or dropped on
//! the window, which this shell records itself.

use std::collections::HashSet;
use std::path::{Path, PathBuf};
use std::sync::Mutex;
use tauri::{ipc::Response, AppHandle, DragDropEvent, Manager, Window, WindowEvent};
use tauri_plugin_dialog::DialogExt;

/// Bigger image files are refused; the web view shrinks what it reads to 1280 pixels anyway.
const MAX_IMAGE_FILE: u64 = 25 * 1024 * 1024;
const IMAGE_EXTENSIONS: [&str; 6] = ["png", "jpg", "jpeg", "gif", "bmp", "webp"];

/// Paths the user picked or dropped: the only ones `read_image` will read.
#[derive(Default)]
pub(crate) struct Chosen(Mutex<HashSet<PathBuf>>);

impl Chosen {
    fn add(&self, paths: impl IntoIterator<Item = PathBuf>) {
        if let Ok(mut set) = self.0.lock() {
            set.extend(paths);
        }
    }

    fn take(&self, path: &Path) -> bool {
        self.0
            .lock()
            .map(|mut set| set.remove(path))
            .unwrap_or(false)
    }
}

/// Record files dropped on the window, so the web view may read the images among them.
pub(crate) fn on_window_event(window: &Window, event: &WindowEvent) {
    if let WindowEvent::DragDrop(DragDropEvent::Drop { paths, .. }) = event {
        window.state::<Chosen>().add(paths.iter().cloned());
    }
}

/// Whether the path names an image file the web view can decode.
fn is_image(path: &Path) -> bool {
    path.extension()
        .and_then(|e| e.to_str())
        .is_some_and(|e| IMAGE_EXTENSIONS.contains(&e.to_ascii_lowercase().as_str()))
}

/// Open the Windows Open dialog over the companion and return the full paths the user picked
/// (none if they cancelled).
#[tauri::command]
pub(crate) async fn pick_attachments(app: AppHandle) -> Result<Vec<String>, String> {
    let mut dialog = app.dialog().file().set_title("Attach to your message");
    if let Some(win) = app.get_webview_window("main") {
        dialog = dialog.set_parent(&win);
    }
    let picked = tauri::async_runtime::spawn_blocking(move || dialog.blocking_pick_files())
        .await
        .map_err(|e| e.to_string())?;
    let paths: Vec<PathBuf> = picked
        .unwrap_or_default()
        .into_iter()
        .filter_map(|p| p.into_path().ok())
        .collect();
    app.state::<Chosen>().add(paths.iter().cloned());
    Ok(paths.iter().map(|p| p.display().to_string()).collect())
}

/// The bytes of an image file the user picked or dropped, for the web view to shrink. Only
/// image files by their extension, up to 25 MB, and each chosen path once.
#[tauri::command]
pub(crate) async fn read_image(app: AppHandle, path: String) -> Result<Response, String> {
    let path = PathBuf::from(path);
    if !is_image(&path) {
        return Err("SPA can only show the model PNG, JPEG, GIF, BMP or WebP images.".into());
    }
    if !app.state::<Chosen>().take(&path) {
        return Err("SPA reads only images you picked or dropped.".into());
    }
    let bytes = tauri::async_runtime::spawn_blocking(move || {
        let size = std::fs::metadata(&path).map_err(|e| e.to_string())?.len();
        if size > MAX_IMAGE_FILE {
            return Err("That image is over 25 MB.".to_string());
        }
        std::fs::read(&path).map_err(|e| e.to_string())
    })
    .await
    .map_err(|e| e.to_string())??;
    Ok(Response::new(bytes))
}

#[cfg(test)]
mod tests {
    use super::{is_image, Chosen};
    use std::path::{Path, PathBuf};

    #[test]
    fn only_image_extensions_count_as_images() {
        assert!(is_image(Path::new(r"C:\pics\Shot.PNG")));
        assert!(is_image(Path::new(r"C:\pics\photo.jpeg")));
        assert!(!is_image(Path::new(r"C:\docs\report.pdf")));
        assert!(!is_image(Path::new(r"C:\docs\noext")));
    }

    #[test]
    fn only_chosen_paths_are_read_and_each_once() {
        let chosen = Chosen::default();
        let shot = PathBuf::from(r"C:\pics\shot.png");
        assert!(!chosen.take(&shot));
        chosen.add([shot.clone()]);
        assert!(!chosen.take(Path::new(r"C:\pics\other.png")));
        assert!(chosen.take(&shot));
        assert!(!chosen.take(&shot));
    }
}
