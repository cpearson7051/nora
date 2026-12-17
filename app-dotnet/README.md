# Nora for Windows (.NET 10)

A small Windows app for Nora: a WinForms window with a WebView2 control that shows the same chat page (`../ui`) that Nora serves to browsers. The page is built into the exe, and it connects to Nora over the network (e.g. Tailscale) like the browser version does.

It's the .NET counterpart of the Tauri app in `../app`. Use whichever toolchain you already have. This one only needs the .NET 10 SDK, and it only runs on Windows.

## Build

Requirements: the .NET 10 SDK and Windows 10 or 11. The WebView2 runtime ships with both.

From a copy of this repository (it needs both `app-dotnet/` and `ui/`):

```powershell
cd app-dotnet
dotnet run                     # try it
dotnet publish -c Release      # one self-contained Nora.exe, about 50 MB
```

The exe ends up in `bin\Release\net10.0-windows\win-x64\publish\Nora.exe`. Copy it anywhere and pin it to the taskbar.

For a 2 MB exe that uses the installed .NET 10 Desktop Runtime instead of carrying its own:

```powershell
dotnet publish -c Release -p:SelfContained=false
```

The page is built into the exe, so changes to `ui/` need a rebuild. A browser pointed at Nora picks them up on reload.

## First launch

The settings dialog asks for two things. Run `nora token` on the Nora machine to get them:

- **Server address**: e.g. `http://100.x.y.z:8790`
- **Token**

## What the window does

- **pin** in the status strip (top right) keeps the window on top.
- The taskbar button flashes when Nora replies or asks for approval while the window is in the background. The title shows how many you haven't seen.
- It remembers its size and position.
- It has a dark title bar. On Windows 11 the caption and border use Night Relay's colours.
- Links open in your browser, never in the window.
- Below 720px wide it switches to the compact layout: the portrait becomes a header, chat below.

Its data lives in `%LOCALAPPDATA%\Nora`: the WebView2 profile (which holds the address and token you entered) and `window.json`. Delete that folder to reset the app.

## Notes

- The page is served from `http://nora.localhost`, straight from the exe's resources. On a `*.localhost` page, Chromium allows the plain `ws://` connection Nora's server uses.
- Recent WebView2 runtimes have Chromium's Local Network Access check: a page that isn't itself on the local network needs permission to reach local addresses such as a Tailscale IP. The app grants that permission to its own page only.
- Developer tools (F12) are on in Debug builds (`dotnet run`) and off in Release builds.
