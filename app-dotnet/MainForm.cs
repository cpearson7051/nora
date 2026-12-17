using System.Diagnostics;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text.Json;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

namespace Nora;

/// <summary>
/// Nora's chat page (ui/, built into the exe) in a WebView2 window. The page does all the talking
/// to Nora's server; this window serves its files, remembers its size and position, keeps itself
/// on top when the page's pin button asks, and flashes the taskbar when Nora wants attention.
/// </summary>
sealed class MainForm : Form
{
    // Pages on *.localhost may open ws:// connections, which Nora's server uses.
    const string Origin = "http://nora.localhost";
    const string Title = "Nora";

    static readonly string DataDir = Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Nora");
    static readonly string WindowFile = Path.Combine(DataDir, "window.json");

    // Lets the page tell this window it's in the .NET app and pin it on top.
    const string HostScript = """
        if (location.origin === "http://nora.localhost") {
          window.noraHost = {
            setAlwaysOnTop(on) {
              window.chrome.webview.postMessage(JSON.stringify({ type: "pin", on: !!on }));
              return Promise.resolve();
            },
          };
        }
        """;

    static readonly Color Ink1 = Color.FromArgb(0x14, 0x16, 0x1c);

    readonly WebView2 web = new() { Dock = DockStyle.Fill, DefaultBackgroundColor = Ink1 };
    readonly Dictionary<string, byte[]> files = LoadUi();

    public MainForm()
    {
        Text = Title;
        BackColor = Ink1;
        StartPosition = FormStartPosition.CenterScreen;
        ClientSize = new Size(Px(980), Px(680));
        MinimumSize = new Size(Px(360), Px(480));
        try { Icon = Icon.ExtractAssociatedIcon(Environment.ProcessPath!); } catch { /* default icon */ }
        Controls.Add(web);
        RestoreWindow();
        Load += async (_, _) => await StartAsync();
        FormClosing += (_, _) => SaveWindow();
    }

    int Px(int logical) => logical * DeviceDpi / 96;

    async Task StartAsync()
    {
        try
        {
            var env = await CoreWebView2Environment.CreateAsync(null, Path.Combine(DataDir, "WebView2"));
            await web.EnsureCoreWebView2Async(env);
        }
        catch (WebView2RuntimeNotFoundException)
        {
            MessageBox.Show(this, "Nora needs the Microsoft Edge WebView2 Runtime, which comes with Windows 10 and 11. " +
                "The download page will open now.", Title, MessageBoxButtons.OK, MessageBoxIcon.Error);
            OpenExternal("https://developer.microsoft.com/microsoft-edge/webview2/");
            Close();
            return;
        }
        catch (Exception ex)
        {
            MessageBox.Show(this, "Couldn't start the web view:\n\n" + ex.Message, Title,
                MessageBoxButtons.OK, MessageBoxIcon.Error);
            Close();
            return;
        }

        var core = web.CoreWebView2;
        core.Settings.IsStatusBarEnabled = false;
#if !DEBUG
        core.Settings.AreDevToolsEnabled = false;
#endif
        core.AddWebResourceRequestedFilter(Origin + "/*", CoreWebView2WebResourceContext.All);
        core.WebResourceRequested += Serve;
        // Links never take over the window: anything outside the page opens in the browser.
        core.NavigationStarting += (_, e) =>
        {
            if (IsOurs(e.Uri)) return;
            e.Cancel = true;
            OpenExternal(e.Uri);
        };
        core.NewWindowRequested += (_, e) =>
        {
            e.Handled = true;
            OpenExternal(e.Uri);
        };
        // Chromium's Local Network Access check stops a page that isn't itself on the local network
        // (this one is served from memory) from reaching local addresses such as Nora's Tailscale IP
        // without permission. Grant it to this page up front, and answer any request the same way.
        try
        {
            await core.Profile.SetPermissionStateAsync(CoreWebView2PermissionKind.LocalNetwork, Origin, CoreWebView2PermissionState.Allow);
            await core.Profile.SetPermissionStateAsync(CoreWebView2PermissionKind.LoopbackNetwork, Origin, CoreWebView2PermissionState.Allow);
        }
        catch (Exception) { /* older WebView2 runtimes don't have the check */ }
        core.PermissionRequested += (_, e) =>
        {
            if (IsOurs(e.Uri) && e.PermissionKind is CoreWebView2PermissionKind.LocalNetwork or CoreWebView2PermissionKind.LoopbackNetwork)
                e.State = CoreWebView2PermissionState.Allow;
        };
        core.DocumentTitleChanged += (_, _) => OnTitle(core.DocumentTitle);
        core.WebMessageReceived += OnMessage;
        await core.AddScriptToExecuteOnDocumentCreatedAsync(HostScript);
        core.Navigate(Origin + "/index.html");
    }

    static bool IsOurs(string uri) =>
        Uri.TryCreate(uri, UriKind.Absolute, out var u) && u.Scheme == "http" && u.Host == "nora.localhost";

    static void OpenExternal(string uri)
    {
        if (!Uri.TryCreate(uri, UriKind.Absolute, out var u) || (u.Scheme != "http" && u.Scheme != "https")) return;
        try { Process.Start(new ProcessStartInfo(u.AbsoluteUri) { UseShellExecute = true }); } catch { /* no browser */ }
    }

    // ── The page's files ──────────────────────────────────────────────────

    static Dictionary<string, byte[]> LoadUi()
    {
        var asm = Assembly.GetExecutingAssembly();
        var files = new Dictionary<string, byte[]>(StringComparer.OrdinalIgnoreCase);
        foreach (var name in asm.GetManifestResourceNames())
        {
            var path = name.Replace('\\', '/');
            if (!path.StartsWith("ui/")) continue;
            using var stream = asm.GetManifestResourceStream(name)!;
            using var copy = new MemoryStream();
            stream.CopyTo(copy);
            files[path["ui/".Length..]] = copy.ToArray();
        }
        return files;
    }

    void Serve(object? sender, CoreWebView2WebResourceRequestedEventArgs e)
    {
        var env = web.CoreWebView2.Environment;
        var path = new Uri(e.Request.Uri).AbsolutePath.TrimStart('/');
        if (path.Length == 0) path = "index.html";
        if (!files.TryGetValue(path, out var bytes))
        {
            e.Response = env.CreateWebResourceResponse(null, 404, "Not Found", "");
            return;
        }
        var headers = $"Content-Type: {ContentType(path)}\r\nCache-Control: no-cache";
        e.Response = env.CreateWebResourceResponse(new MemoryStream(bytes, writable: false), 200, "OK", headers);
    }

    static string ContentType(string path) => Path.GetExtension(path).ToLowerInvariant() switch
    {
        ".html" => "text/html; charset=utf-8",
        ".js" => "text/javascript; charset=utf-8",
        ".css" => "text/css; charset=utf-8",
        ".png" => "image/png",
        ".svg" => "image/svg+xml",
        ".json" => "application/json",
        _ => "application/octet-stream",
    };

    // ── Messages from the page ────────────────────────────────────────────

    void OnMessage(object? sender, CoreWebView2WebMessageReceivedEventArgs e)
    {
        if (!IsOurs(e.Source)) return;
        try
        {
            using var doc = JsonDocument.Parse(e.TryGetWebMessageAsString());
            var msg = doc.RootElement;
            if (msg.GetProperty("type").GetString() == "pin")
                TopMost = msg.GetProperty("on").GetBoolean();
        }
        catch (Exception) { /* not a message we know */ }
    }

    // The page puts "(2) Nora" in its title for replies and approval requests you haven't seen.
    void OnTitle(string title)
    {
        var text = string.IsNullOrWhiteSpace(title) ? Title : title;
        var newAttention = text != Title && text != Text;
        Text = text;
        if (newAttention && ActiveForm != this) Flash();
    }

    // ── Window chrome ─────────────────────────────────────────────────────

    protected override void OnHandleCreated(EventArgs e)
    {
        base.OnHandleCreated(e);
        // Dark title bar (Windows 10 20H1+); Night Relay caption, text and border colours (Windows 11).
        // COLORREF is 0x00BBGGRR. Older Windows ignores the attributes it doesn't know.
        SetDwm(20, 1);
        SetDwm(35, 0x00140F0E); // --vrf-ink-0 #0e0f14
        SetDwm(36, 0x00E8DCD8); // --vrf-text  #d8dce8
        SetDwm(34, 0x0040302B); // --vrf-line  #2b3040
    }

    void SetDwm(int attribute, int value) => DwmSetWindowAttribute(Handle, attribute, ref value, sizeof(int));

    void Flash()
    {
        var info = new FLASHWINFO
        {
            cbSize = (uint)Marshal.SizeOf<FLASHWINFO>(),
            hwnd = Handle,
            dwFlags = FLASHW_TRAY | FLASHW_TIMERNOFG,
        };
        FlashWindowEx(ref info);
    }

    sealed record SavedWindow(int X, int Y, int Width, int Height, bool Maximized);

    void RestoreWindow()
    {
        try
        {
            var saved = JsonSerializer.Deserialize<SavedWindow>(File.ReadAllText(WindowFile));
            if (saved is null) return;
            var bounds = new Rectangle(saved.X, saved.Y, saved.Width, saved.Height);
            // Skip it if that spot is off every screen now (a monitor was unplugged).
            if (!Screen.AllScreens.Any(s => s.WorkingArea.IntersectsWith(bounds))) return;
            StartPosition = FormStartPosition.Manual;
            Bounds = bounds;
            if (saved.Maximized) WindowState = FormWindowState.Maximized;
        }
        catch (Exception) { /* first run, or an unreadable file: use the defaults */ }
    }

    void SaveWindow()
    {
        try
        {
            var bounds = WindowState == FormWindowState.Normal ? Bounds : RestoreBounds;
            Directory.CreateDirectory(DataDir);
            File.WriteAllText(WindowFile, JsonSerializer.Serialize(new SavedWindow(
                bounds.X, bounds.Y, bounds.Width, bounds.Height, WindowState == FormWindowState.Maximized)));
        }
        catch (Exception) { /* not worth bothering anyone about */ }
    }

    // ── Win32 ─────────────────────────────────────────────────────────────

    [DllImport("dwmapi.dll")]
    static extern int DwmSetWindowAttribute(IntPtr hwnd, int attribute, ref int value, int size);

    [StructLayout(LayoutKind.Sequential)]
    struct FLASHWINFO
    {
        public uint cbSize;
        public IntPtr hwnd;
        public uint dwFlags;
        public uint uCount;
        public uint dwTimeout;
    }

    const uint FLASHW_TRAY = 0x2, FLASHW_TIMERNOFG = 0xC;

    [DllImport("user32.dll")]
    [return: MarshalAs(UnmanagedType.Bool)]
    static extern bool FlashWindowEx(ref FLASHWINFO info);
}
