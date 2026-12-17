# Nora desktop app

A Tauri 2 window around `../ui`, the same chat page Nora serves to browsers. All the chat logic is in `ui/app.js`; the Rust side is the stock Tauri entry point plus a "keep on top" permission. It connects to Nora over the network, so it runs on any machine that can reach her (e.g. over Tailscale).

## On the Nora machine

1. Make sure `server.listen` in `config.yaml` includes `"tailscale"`.
2. Run Nora as a service: `ops/nora/install.sh` (or `nora serve` in a terminal).
3. `nora token` prints the address (`http://100.x.y.z:8790`) and the token.

## Building on Windows

One-time setup:

- Rust: install from https://rustup.rs (the default MSVC toolchain).
- Microsoft C++ Build Tools: the "Desktop development with C++" workload (the Rust installer offers it).
- WebView2: already installed on Windows 10 and 11.
- The Tauri CLI: `cargo install tauri-cli --version "^2" --locked`

Then, from a copy of this repository (it needs both `app/` and `ui/`):

```powershell
cd app\src-tauri
cargo tauri dev      # run it
cargo tauri build    # installer: target\release\bundle\nsis\Nora_0.2.0_x64-setup.exe
```

The first build compiles a few hundred crates and takes a while; later builds are quick. Changes to `ui/` need a rebuild of the app (a browser pointed at Nora picks them up on reload).

On first launch, the settings dialog asks for the server address and token. **pin** in the status strip (top right) keeps the window on top.

Recent WebView2 runtimes may ask once whether the app can reach devices on your local network. Allow it: Nora's Tailscale address counts as local, and the app's page (`http://tauri.localhost`) needs that permission to connect. If you'd rather skip the Rust toolchain, `../app-dotnet` is the same window built with .NET 10 instead, and it grants this permission itself.

## Notes

- `security.csp` is off so the window can open a WebSocket to whatever address you give it. The page only loads its own bundled files; messages are shown as plain text.
- Linux and macOS builds should work from the same files (`cargo tauri build`) but are untested. Linux needs the WebKitGTK development packages first.
- Icons in `src-tauri/icons/` are rendered from the sprite's idle frame. To regenerate from your own artwork: `cargo tauri icon path\to\icon.png`.
