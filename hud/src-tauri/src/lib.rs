use tauri::{Manager, PhysicalPosition};

/// The HUD is a thin window: everything it shows comes from the Python core
/// over ws://127.0.0.1:8765/ws. The core owns the global hotkey and tells the
/// HUD to show itself; the HUD hides (never closes) between uses.
#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_opener::init())
        .setup(|app| {
            if let Some(window) = app.get_webview_window("main") {
                // Bottom-centre of the current monitor, clear of the taskbar.
                if let (Ok(Some(monitor)), Ok(size)) = (window.current_monitor(), window.outer_size()) {
                    let screen = monitor.size();
                    let origin = monitor.position();
                    let x = origin.x + (screen.width as i32 - size.width as i32) / 2;
                    let y = origin.y + screen.height as i32 - size.height as i32 - 56;
                    let _ = window.set_position(PhysicalPosition::new(x, y));
                }
            }
            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("error while running the Jarvis HUD");
}
