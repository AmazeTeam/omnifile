#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
  tauri::Builder::default()
    // Native folder picker + "open/reveal file" -- backs
    // src/lib/platform/tauri.ts's PlatformAdapter implementation.
    .plugin(tauri_plugin_dialog::init())
    .plugin(tauri_plugin_opener::init())
    // OS notifications when a long task finishes while the window is in the
    // background -- see src/lib/notifications.ts.
    .plugin(tauri_plugin_notification::init())
    // Writing benchmark exports to the path chosen in the save dialog.
    .plugin(tauri_plugin_fs::init())
    .setup(|app| {
      if cfg!(debug_assertions) {
        app.handle().plugin(
          tauri_plugin_log::Builder::default()
            .level(log::LevelFilter::Info)
            .build(),
        )?;
      }
      Ok(())
    })
    .run(tauri::generate_context!())
    .expect("error while running tauri application");
}
