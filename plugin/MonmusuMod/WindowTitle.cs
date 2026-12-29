using System.ComponentModel;
using System.Runtime.InteropServices;
using System.Text;

namespace MonmusuMod;

internal static class WindowTitle
{
    const string PlayerClass = "UnityWndClass";
    const string Original = Core.UiDisplayText.GameTitleJp;
    const string Localized = Core.UiDisplayText.GameTitleKo;
    const uint GwOwner = 4;
    static IntPtr owned;
    static string lastTitle = Original;
    static bool? lastKorean;
    static int lastFps = -1;
    static long nextCheck;

    [DllImport("user32.dll", CharSet = CharSet.Unicode, ExactSpelling = true)]
    static extern IntPtr FindWindowExW(IntPtr parent, IntPtr after, string className, string title);
    [DllImport("user32.dll")]
    static extern uint GetWindowThreadProcessId(IntPtr window, out uint processId);
    [DllImport("user32.dll")]
    static extern IntPtr GetWindow(IntPtr window, uint command);
    [DllImport("user32.dll", CharSet = CharSet.Unicode, ExactSpelling = true)]
    static extern int GetClassNameW(IntPtr window, StringBuilder buffer, int count);
    [DllImport("user32.dll", CharSet = CharSet.Unicode, ExactSpelling = true)]
    static extern int GetWindowTextW(IntPtr window, StringBuilder buffer, int count);
    [DllImport("user32.dll", CharSet = CharSet.Unicode, ExactSpelling = true, SetLastError = true)]
    static extern bool SetWindowTextW(IntPtr window, string title);

    static bool Matches(IntPtr window, string expected)
    {
        if (window == IntPtr.Zero || GetWindowThreadProcessId(window, out uint pid) == 0 ||
            pid != Environment.ProcessId || GetWindow(window, GwOwner) != IntPtr.Zero) return false;
        // MainWindowHandle may point at the BepInEx console. Check the Unity
        // class and leave room for extra characters so no prefix can match.
        var buffer = new StringBuilder(64);
        if (GetClassNameW(window, buffer, buffer.Capacity) != PlayerClass.Length ||
            buffer.ToString() != PlayerClass) return false;
        buffer.Clear();
        return GetWindowTextW(window, buffer, buffer.Capacity) == expected.Length && buffer.ToString() == expected;
    }

    static IntPtr FindPlayer()
    {
        IntPtr found = IntPtr.Zero, current = IntPtr.Zero;
        while ((current = FindWindowExW(IntPtr.Zero, current, PlayerClass, Original)) != IntPtr.Zero)
        {
            if (!Matches(current, Original)) continue;
            if (found != IntPtr.Zero) return IntPtr.Zero;
            found = current;
        }
        return found;
    }

    // Called from Update. A language change bypasses the periodic check for
    // a recreated Unity window or a native title reset during startup.
    internal static void Tick()
    {
        if (!OperatingSystem.IsWindows()) return;
        bool korean = RuntimeLanguage.Korean;
        long now = Environment.TickCount64;
        int fps = FrameLimit.Measured;
        if (now < nextCheck && (owned == IntPtr.Zero || (korean == lastKorean && fps == lastFps))) return;
        nextCheck = now + 1000;
        var title = korean ? Localized : Original;
        if (fps > 0) title += $" - {fps} FPS";
        if (!Matches(owned, lastTitle))
        {
            owned = FindPlayer();
            lastTitle = Original;
            if (!Matches(owned, Original)) return;
        }
        if (lastTitle != title) Set(owned, title);
        if (lastKorean != korean)
            Plugin.Instance.Log.LogInfo($"MM_WINDOW_TITLE korean={korean} title={title}");
        lastKorean = korean;
        lastFps = fps;
    }

    internal static void Restore()
    {
        // Never claim a window that already had a Korean title.
        if (OperatingSystem.IsWindows() && lastTitle != Original && Matches(owned, lastTitle))
            Set(owned, Original);
        owned = IntPtr.Zero;
        nextCheck = 0;
        lastKorean = null;
        lastFps = -1;
    }

    static void Set(IntPtr window, string title)
    {
        if (!SetWindowTextW(window, title))
            throw new Win32Exception(Marshal.GetLastWin32Error());
        lastTitle = title;
    }
}
