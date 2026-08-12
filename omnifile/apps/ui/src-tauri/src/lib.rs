use tauri::Manager;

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
      // tauri.conf.json's `"maximized": true` only sizes the window to the
      // work-area dimensions at creation -- with decorations:false it does
      // NOT reliably trigger a real OS-level maximize on Windows, which is
      // what makes DWM compensate for the invisible resize border so the
      // window's visible edge actually sits flush against the screen edge.
      // Without that compensation the window merely *looks* full-screen
      // while sitting a few px short of the top/right edge, which is why
      // hovering the true screen corner misses the custom close button in
      // TitleBar.tsx. Calling maximize() explicitly here goes through the
      // real native maximize path instead.
      if let Some(window) = app.get_webview_window("main") {
        window.maximize()?;
      }
      Ok(())
    })
    .run(tauri::generate_context!())
    .expect("error while running tauri application");
}
