using Il2CppInterop.Runtime;
using Il2CppInterop.Runtime.InteropTypes.Arrays;
using UnityEngine;
using UnityEngine.U2D;
using UnityEngine.UI;

namespace MonmusuMod;

// Menu_Option, Menu_Sub_Menu and the rest of the HUD use the same Common
// atlas. Use its loaded sprites, without loading the menu scene or a bundle.
internal static class OptionArt
{
    // Zero means Simple. Otherwise match the prefab's sliced image multiplier.
    static readonly Dictionary<string, (string Name, float Slice)> roles = new()
    {
        ["panel"] = ("Common_ImageDialogWindowBaseBg1", 1.5f),
        ["header"] = ("Common_ImageDialogWindowBaseBg2", 1.5f),
        ["frame"] = ("Common_ImageDialogWindowBaseFrame", 1.5f),
        ["cap"] = ("Common_ImageDialogWindowTitleBase3", 1.5f),
        ["notice"] = ("Common_ImageDialogWindowTitleBase2", 1.5f),
        ["close"] = ("Common_BtnDialogWindowCloseOff", 0),
        ["button"] = ("Filter_BtnOff2", 1.5f),
        ["minus"] = ("Common_BtnMinusOff", 0),
        ["plus"] = ("Common_BtnPlusOff", 0),
        ["track"] = ("Common_ImageBarBase", 1.5f),
        ["ruler"] = ("Option_ImageBarRuler", 0),
        ["fill"] = ("Option_Gauge", 1.5f),
        ["handle"] = ("Common_ImageBar", 1.5f),
        ["scroll"] = ("Common_ImageScrollBarBase2", 1.5f),
        ["thumb"] = ("Common_ScrollBar", 1.5f),
        ["left"] = ("Option_BtnLeftOff", 1),
        ["leftOn"] = ("Option_BtnLeftOn", 1),
        ["middle"] = ("Option_BtnCenterOff", 1),
        ["middleOn"] = ("Option_BtnCenterOn", 1),
        ["right"] = ("Option_BtnRightOff", 1),
        ["rightOn"] = ("Option_BtnRightOn", 1)
    };

    static readonly HashSet<string> wanted = new(roles.Values.Select(r => r.Name), StringComparer.Ordinal);
    static readonly Dictionary<string, Sprite> sprites = new(StringComparer.Ordinal);
    static int searched = -1, nextProbe, reportedCount = -1;
    static bool warned;

    static bool Remember(Sprite sprite)
    {
        if (sprite == null) return false;
        string name = sprite.name;
        if (name.EndsWith("(Clone)", StringComparison.Ordinal)) name = name[..^7];
        if (!wanted.Contains(name) || (sprites.TryGetValue(name, out var old) && old != null)) return false;
        sprites[name] = sprite;
        return true;
    }

    // The game preloads Common while entering the main UI. Keep only our
    // own copies resident for AdvScene, even if no menu was opened yet.
    internal static void Prime()
    {
        if (sprites.Count == wanted.Count || Time.frameCount < nextProbe) return;
        nextProbe = Time.frameCount + 120;
        try { FindAtlas(); }
        catch (Exception ex) { Warn(ex); }
    }

    static void FindAtlas()
    {
        foreach (var obj in Resources.FindObjectsOfTypeAll(Il2CppType.Of<SpriteAtlas>()))
        {
            if (obj == null || obj.name != "Common") continue;
            var atlas = obj.Cast<SpriteAtlas>();
            // Only the bulk overload is retained in the IL2CPP game. It
            // creates copies, so release the ones we don't use immediately.
            var copies = new Il2CppReferenceArray<Sprite>(atlas.spriteCount);
            int count = atlas.GetSprites(copies);
            for (int i = 0; i < count; ++i)
            {
                var copy = copies[i];
                if (copy == null) continue;
                if (Remember(copy)) copy.hideFlags |= HideFlags.DontUnloadUnusedAsset;
                else UnityEngine.Object.Destroy(copy);
            }
            Report();
            break;
        }
    }

    static void FindSprites()
    {
        searched = Time.frameCount;
        try { FindAtlas(); }
        catch (Exception ex) { Warn(ex); }
        // On scene transitions a prefab can outlive its atlas object.
        // These are the game's own references, never destroy or modify them.
        if (sprites.Count < wanted.Count || sprites.Values.Any(s => s == null))
        {
            foreach (var obj in Resources.FindObjectsOfTypeAll(Il2CppType.Of<Sprite>()))
                if (obj != null) Remember(obj.Cast<Sprite>());
        }
        Report();
    }

    static void Report()
    {
        int count = sprites.Values.Count(s => s != null);
        if (reportedCount == count) return;
        reportedCount = count;
        Plugin.Instance.Log.LogInfo($"MM_OPTION_ART sprites={count}/{wanted.Count}");
    }

    static void Warn(Exception ex)
    {
        if (!warned) Plugin.Instance.Log.LogWarning("MM_OPTION_ART_FAILED " + ex);
        warned = true;
    }

    internal static bool Apply(Image image, string role)
    {
        if (!roles.TryGetValue(role, out var style)) return false;
        try
        {
            if (!sprites.TryGetValue(style.Name, out var sprite) || sprite == null)
            {
                if (searched != Time.frameCount) FindSprites();
                if (!sprites.TryGetValue(style.Name, out sprite) || sprite == null) return false;
            }
            image.sprite = sprite;
            image.type = style.Slice == 0 ? Image.Type.Simple : Image.Type.Sliced;
            if (style.Slice != 0) image.pixelsPerUnitMultiplier = style.Slice;
            image.color = Color.white;
            return true;
        }
        catch (Exception ex)
        {
            Warn(ex);
            return false;
        }
    }
}
