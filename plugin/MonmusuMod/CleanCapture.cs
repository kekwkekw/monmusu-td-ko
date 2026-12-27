using System.Collections;
using BepInEx;
using BepInEx.Unity.IL2CPP.Utils.Collections;
using Il2CppInterop.Runtime;
using UnityEngine;
using Utage;
using Object = UnityEngine.Object;

namespace MonmusuMod;

internal static class CleanCapture
{
    static readonly List<(CanvasGroup Group, float Alpha, bool Temporary)> hidden = new();
    static int frame = -1;
    internal static bool Busy => frame >= 0;

    internal static void Start(ModControls host)
    {
        if (Busy) return;
        frame = Time.frameCount;
        try
        {
            ModMenu.HideNotice();
            var scene = RuntimeControls.Scene;
            if (scene != null && scene.isActiveAndEnabled && scene.m_engine != null &&
                scene.m_engine.UiManager != null &&
                scene.m_engine.UiManager.Status is AdvUiManager.UiStatus.Default or AdvUiManager.UiStatus.HideMessageWindow &&
                (scene.m_config == null || !scene.m_config.gameObject.activeInHierarchy))
            {
                // Hide visuals only. Keep Utage's input, auto mode, and hide-window state intact.
                // MessageWindow and Selection are siblings under AdvEngine/UI.
                Hide(scene.m_engine.UiManager.gameObject);
                Hide(scene.m_buttons);
            }
            host.StartCoroutine(Capture(frame).WrapToIl2Cpp());
        }
        catch (Exception ex) { Restore(); Failed(ex); }
    }

    static void Hide(GameObject target)
    {
        if (target == null || !target.activeInHierarchy) return;
        var group = target.GetComponent(Il2CppType.Of<CanvasGroup>())?.TryCast<CanvasGroup>();
        bool temporary = group == null;
        if (temporary) group = target.AddComponent(Il2CppType.Of<CanvasGroup>()).Cast<CanvasGroup>();
        hidden.Add((group!, group!.alpha, temporary));
        group.alpha = 0;
    }

    static IEnumerator Capture(int request)
    {
        yield return new WaitForEndOfFrame();
        if (frame != request) yield break;
        int count = hidden.Count;
        Texture2D? pixels = null;
        try
        {
            int w = Screen.width, h = Screen.height;
            pixels = new Texture2D(w, h, TextureFormat.RGB24, false);
            var previous = RenderTexture.active;
            try
            {
                RenderTexture.active = null;
                pixels.ReadPixels(new Rect(0, 0, w, h), 0, 0, false);
            }
            finally { RenderTexture.active = previous; }
            byte[] png = ImageConversion.EncodeToPNG(pixels);
            if (png == null || png.Length == 0) throw new IOException("PNG encoding failed");
            string directory = Path.Combine(Paths.GameRootPath, "Screenshots");
            Directory.CreateDirectory(directory);
            string file = $"MonmusuTD_{DateTime.Now:yyyyMMdd_HHmmss_fff}.png";
            File.WriteAllBytes(Path.Combine(directory, file), png);
            Plugin.Instance.Log.LogInfo($"MM_CAPTURE file={file} size={w}x{h} hidden={count}");
            RuntimeControls.Notify("Screenshots 폴더에 저장했습니다");
        }
        catch (Exception ex) { Failed(ex); }
        finally
        {
            Restore();
            if (pixels != null) Object.Destroy(pixels);
        }
    }

    static void Failed(Exception ex)
    {
        Plugin.Instance.Log.LogWarning("MM_CAPTURE_FAILED " + ex);
        RuntimeControls.Notify("스크린샷 저장 실패");
    }

    internal static void Watchdog()
    {
        if (!Busy || Time.frameCount == frame) return;
        Restore();
        Failed(new TimeoutException("End-of-frame capture did not run"));
    }

    internal static void Restore()
    {
        frame = -1;
        foreach (var (group, alpha, temporary) in hidden)
        {
            if (group == null) continue;
            if (group.alpha == 0) group.alpha = alpha;
            if (temporary) Object.Destroy(group);
        }
        hidden.Clear();
    }
}
