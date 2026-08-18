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
        // Still not enough on its own, even genuinely maximized: with
        // decorations:false, tao (the windowing layer under Tauri) does its
        // own resize hit-testing for `resizable:true` windows -- normally
        // handled for free by Windows' native window chrome, which
        // decorations:false removes. That custom hit-testing doesn't check
        // whether the window is currently maximized before offering a
        // resize-edge cursor, unlike a real decorated window, where Windows
        // itself suppresses edge-resize entirely once maximized (you can't
        // drag-resize a maximized window in any normal app either). The
        // result: the true screen corner kept reporting a resize handle
        // instead of a click landing on the close button underneath it,
        // even though the window was correctly maximized underneath.
        // Disabling `resizable` while maximized removes tao's phantom
        // hit-test region outright -- a maximized window has no business
        // being edge-resizable anyway. Re-enabled on restore by the
        // Resized listener below, which fires on every path back to a
        // normal window: the restore button, double-clicking the drag
        // region, or an OS snap shortcut.
        window.set_resizable(false)?;
      }
      Ok(())
    })
    .on_window_event(|window, event| {
      // Same event TitleBar.tsx listens to for its own maximize/restore
      // icon -- resize is what actually fires on every state change,
      // rather than needing to know which of Tauri's maximize-specific
      // events exists on which platform.
      if let tauri::WindowEvent::Resized(_) = event {
        if window.label() == "main" {
          let is_maximized = window.is_maximized().unwrap_or(false);
          let _ = window.set_resizable(!is_maximized);
        }
      }
    })
    .run(tauri::generate_context!())
    .expect("error while running tauri application");
}
