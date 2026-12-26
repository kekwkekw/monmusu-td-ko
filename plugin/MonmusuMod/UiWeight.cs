using TMPro;
using UnityEngine;

namespace MonmusuMod;

// TMP keeps a Japanese primary material and creates a TMP_SubMeshUI for
// each fallback. The material on its renderer already includes the stencil.
// Never assign to sharedMaterial/fallbackMaterial: TMP owns their lifetimes.
internal static class UiWeight
{
    readonly record struct Label(TextMeshProUGUI Text, bool Decorative);
    sealed record Copy(Material Source, Material Styled)
    {
        // TMP can release its original stencil / fallback material while a
        // CanvasRenderer still displays our copy. Only the latter owns it.
        internal readonly HashSet<CanvasRenderer> Users = new();
        internal bool ReleaseIfUnused()
        {
            if (Styled == null) return true;
            Users.RemoveWhere(r => r == null || r.materialCount == 0 || r.GetMaterial(0) != Styled);
            if (Users.Count != 0) return false;
            UnityEngine.Object.Destroy(Styled);
            return true;
        }
    }
    static readonly Dictionary<int, Label> labels = new();
    static readonly Dictionary<(int, bool), Copy> copies = new();
    static readonly List<Copy> retired = new();
    static readonly HashSet<int> resume = new();
    static bool inStory;
    static readonly HashSet<string> logged = new();
    static bool warned;
    internal static bool Ready;
    internal static bool Enabled => Ready && RuntimeLanguage.Korean && RuntimeControls.Weight.Mode != 0;

    internal static void Track(TMP_Text text, bool korean)
    {
        if (!Ready) return;
        int id = text.GetInstanceID();
        if (!korean)
        {
            resume.Remove(id);
            if (labels.Remove(id, out var previous) && previous.Text == text)
                RefreshChildren(previous.Text);
            return;
        }
        var view = text.TryCast<TextMeshProUGUI>();
        if (view == null) return;
        var label = new Label(view, text.font?.name.Contains("Kurokane", StringComparison.OrdinalIgnoreCase) == true);
        if (labels.TryGetValue(id, out var old) && old == label)
        {
            // A pooled page can be enabled *after* the AdvScene teardown.
            // OnEnable / OnPreRenderCanvas already schedule its mesh update.
            if (!inStory && resume.Count != 0 && view.isActiveAndEnabled && resume.Remove(id))
            {
                RefreshChildren(view);
                view.havePropertiesChanged = true;
            }
            return;
        }
        resume.Remove(id);
        labels[id] = label;
        RefreshChildren(view);
    }

    static bool Korean(TMP_SubMeshUI sub)
    {
        var font = sub.fontAsset;
        return font != null && (Plugin.Instance.Fonts.Owns(font) || Plugin.Instance.DecorativeFonts.Owns(font));
    }

    // Force a fresh native material even when a pooled submesh has kept the
    // same preset across a language or F1 change. New submeshes are handled
    // by MaterialReady as soon as TMP assigns their first material.
    static int RefreshChildren(TextMeshProUGUI view, bool checkBinding = false)
    {
        int missing = 0;
        var children = view.m_subTextObjects;
        if (children == null) return 0;
        for (int i = 1; i < children.Length; i++)
        {
            var sub = children[i];
            if (sub == null || !sub.isActiveAndEnabled || !Korean(sub)) continue;
            if (sub.sharedMaterial == null) { missing++; continue; }
            if (checkBinding)
            {
                var renderer = sub.canvasRenderer;
                if (renderer.materialCount == 0 || renderer.GetMaterial(0) == null) missing++;
            }
            sub.UpdateMeshPadding(view.extraPadding, view.isUsingBold);
            sub.UpdateMaterial();
        }
        return missing;
    }

    // Static controls on the underlying page keep their text and instance ID
    // across AdvScene. Rebuild their fallback meshes once on return, even
    // when no setter runs. Do not search the scene or touch the JP labels.
    internal static void StoryTick()
    {
        if (!Ready) return;
        // Opening Utage's settings disables UtageScenarioMain temporarily.
        // Bind only records owners in AdvScene. Unity's native-null check
        // distinguishes an unloaded owner from a disabled one.
        bool active = RuntimeControls.Scene != null;
        if (inStory == active) return;
        inStory = active;
        if (active)
        {
            resume.Clear();
            resume.UnionWith(labels.Keys);
            return;
        }
        if (!RuntimeLanguage.Korean) { resume.Clear(); return; }
        int updated = 0, missing = 0;
        foreach (int id in resume.ToArray())
        {
            if (!labels.TryGetValue(id, out var label) || label.Text == null) { resume.Remove(id); continue; }
            var view = label.Text;
            if (!view.isActiveAndEnabled) continue;
            resume.Remove(id);
            UiHooks.Guard(() =>
            {
                missing += RefreshChildren(view, true);
                view.havePropertiesChanged = true;
                view.SetMaterialDirty();
                view.SetVerticesDirty();
                updated++;
            });
        }
        Plugin.Instance.Log.LogInfo($"MM_UI_STORY_RETURN rebuilt={updated} deferred={resume.Count} missingMaterials={missing}");
    }

    internal static void Refresh()
    {
        foreach (var (view, _) in labels.Values.ToArray())
        {
            if (view == null || !view.isActiveAndEnabled) continue;
            UiHooks.Guard(() =>
            {
                UiPresentation.Apply(view, UiPresentation.PathOf(view.transform));
                view.UpdateMeshPadding();
                RefreshChildren(view);
                view.havePropertiesChanged = true;
                view.SetVerticesDirty();
            });
        }
        Plugin.Instance.Log.LogInfo($"MM_UI_WEIGHT_REFRESH mode={RuntimeControls.Weight.Mode} korean={RuntimeLanguage.Korean} labels={labels.Count} materials={copies.Count}");
    }

    public static void MaterialReady(TMP_SubMeshUI __instance)
    {
        if (!Enabled) return;
        try
        {
            if (!Korean(__instance)) return;
            var view = __instance.m_TextComponent;
            if (view == null || !labels.TryGetValue(view.GetInstanceID(), out var label) || label.Text != view) return;
            var renderer = __instance.canvasRenderer;
            if (renderer == null || renderer.materialCount == 0) return;
            var source = renderer.GetMaterial(0);
            if (source == null || !source.HasProperty("_FaceDilate") || !source.HasProperty("_OutlineWidth")) return;
            float width = source.GetFloat("_OutlineWidth"), face = source.GetFloat("_FaceDilate");
            var (targetFace, targetWidth) = RuntimeControls.Weight.Resolve(face, width, label.Decorative);
            if (Mathf.Approximately(face, targetFace) && Mathf.Approximately(width, targetWidth)) return;

            // Share a copy only when the native, mask-specific source and
            // role match. Re-sync colors, keywords and the atlas on rebuild.
            var key = (source.GetInstanceID(), label.Decorative);
            if (!copies.TryGetValue(key, out var copy) || copy.Source == null || copy.Source != source || copy.Styled == null ||
                copy.Styled.shader != source.shader)
            {
                if (copy != null && !copy.ReleaseIfUnused()) retired.Add(copy);
                var clone = new Material(source) { name = "Monmusu_Hangul_" + key.Item1, hideFlags = HideFlags.DontUnloadUnusedAsset };
                copies[key] = copy = new(source, clone);
            }
            else copy.Styled.CopyPropertiesFromMaterial(source);
            copy.Styled.SetFloat("_FaceDilate", targetFace);
            copy.Styled.SetFloat("_OutlineWidth", targetWidth);
            __instance.padding = ShaderUtilities.GetPadding(copy.Styled, view.extraPadding, view.isUsingBold);
            // GetPadding recalculates RatioC and shortens the shadow as the
            // face grows. Only correct the game's downward Kurokane shadow
            // on our Maple copy. Keep the shadow inside the 8 texel gutter.
            bool shadow = RuntimeControls.Weight.TuneShadow(label.Decorative, width) &&
                __instance.fontAsset.name == "Maple" && copy.Styled.IsKeywordEnabled("UNDERLAY_ON") &&
                copy.Styled.HasProperty("_ScaleRatioC") && copy.Styled.GetFloat("_UnderlayOffsetY") == -1f &&
                Mathf.Approximately(copy.Styled.GetFloat("_UnderlayDilate"), .4f);
            if (shadow) copy.Styled.SetFloat("_ScaleRatioC", .53f);
            renderer.SetMaterial(copy.Styled, 0);
            copy.Users.Add(renderer);
            string role = width <= 0 ? "plain" : label.Decorative ? "decorative" : "general";
            if (logged.Add(role + RuntimeControls.Weight.Mode))
                Plugin.Instance.Log.LogInfo($"MM_UI_WEIGHT role={role} mode={RuntimeControls.Weight.Mode} font={__instance.fontAsset.name} source={face}/{width} applied={copy.Styled.GetFloat("_FaceDilate")}/{copy.Styled.GetFloat("_OutlineWidth")} padding={__instance.padding} shadow={shadow}");
        }
        catch (Exception ex)
        {
            if (!warned) Plugin.Instance.Log.LogWarning("MM_UI_WEIGHT_FAILED " + ex);
            warned = true;
        }
    }

    internal static void Prune()
    {
        foreach (int key in labels.Where(p => p.Value.Text == null).Select(p => p.Key).ToArray()) labels.Remove(key);
        resume.RemoveWhere(id => !labels.ContainsKey(id));
        retired.RemoveAll(copy => copy.ReleaseIfUnused());
        foreach (var (key, copy) in copies.ToArray())
        {
            if (copy.ReleaseIfUnused()) copies.Remove(key);
            else if (copy.Source == null)
            {
                copies.Remove(key);
                retired.Add(copy);
                var active = copy.Users.Where(r => r.gameObject.activeInHierarchy).ToArray();
                string path = active.Length == 0 ? "-" : UiPresentation.PathOf(active[0].transform);
                Plugin.Instance.Log.LogInfo($"MM_UI_WEIGHT_RETAIN source={key.Item1} renderers={copy.Users.Count} active={active.Length} sample={path}");
            }
        }
    }
}
