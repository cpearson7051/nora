// Nora's desktop window: a native shell around ../../ui (the same page Nora serves).
// All the chat logic lives in the web UI; it talks to Nora over a WebSocket.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

fn main() {
    tauri::Builder::default()
        .run(tauri::generate_context!())
        .expect("error while running Nora");
}
