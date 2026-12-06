//! Attaching images and files to a chat message (ADR-0049): the Windows Open dialog, and
//! reading an image file the user picked or dropped so the web view can shrink it before it is
//! sent. The web view gets no dialog or file permission of its own, only these two commands.

use std::path::{Path, PathBuf};
use tauri::{ipc::Response, AppHandle, Manager};
use tauri_plugin_dialog::DialogExt;

/// Bigger image files are refused; the web view shrinks what it reads to 1280 pixels anyway.
const MAX_IMAGE_FILE: u64 = 25 * 1024 * 1024;
const IMAGE_EXTENSIONS: [&str; 6] = ["png", "jpg", "jpeg", "gif", "bmp", "webp"];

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
    Ok(picked
        .unwrap_or_default()
        .into_iter()
        .filter_map(|p| p.into_path().ok())
        .map(|p| p.display().to_string())
        .collect())
}

/// The bytes of an image file the user attached, for the web view to shrink. Only image files
/// by their extension, given by full path, up to 25 MB.
#[tauri::command]
pub(crate) async fn read_image(path: String) -> Result<Response, String> {
    let path = PathBuf::from(path);
    if !path.is_absolute() || !is_image(&path) {
        return Err("SPA can only show the model PNG, JPEG, GIF, BMP or WebP images.".into());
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
    use super::is_image;
    use std::path::Path;

    #[test]
    fn only_image_extensions_count_as_images() {
        assert!(is_image(Path::new(r"C:\pics\Shot.PNG")));
        assert!(is_image(Path::new(r"C:\pics\photo.jpeg")));
        assert!(!is_image(Path::new(r"C:\docs\report.pdf")));
        assert!(!is_image(Path::new(r"C:\docs\noext")));
    }
}
