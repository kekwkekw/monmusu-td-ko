using Il2CppInterop.Runtime;
using MonmusuMod.Core;
using TMPro;

namespace MonmusuMod;

internal static class DecorativeLayout
{
    sealed record State(TMP_Text View, DecorativeCaption Caption, DecorativeCaption.Metrics Metrics,
        float NativeSpacing, float NativeSize, bool Auto)
    {
        public float AppliedSize = NativeSize;

        public void Restore()
        {
            if (View.characterSpacing != NativeSpacing) View.characterSpacing = NativeSpacing;
            if (!Auto && AppliedSize != NativeSize && View.fontSize == AppliedSize)
                View.fontSize = NativeSize;
        }
    }

    static readonly Dictionary<int, State> states = new();

    internal static bool Eligible(TMP_Text text) =>
        text.font?.name.Contains("Kurokane", StringComparison.OrdinalIgnoreCase) == true && text.richText;

    // A second-generation clone may already contain the plain Korean caption
    // and its tracking. Never record that tracking as the Japanese baseline.
    internal static void RestoreCloneSpacing(TMP_Text text, string original)
    {
        if (text.characterSpacing <= 0 || states.ContainsKey(text.GetInstanceID())) return;
        var content = text.transform.parent.parent.parent;
        var source = content.Find("Node/Present_Btn/Image");
        if (source == null || source.gameObject.activeInHierarchy) return;
        var template = source.GetComponent(Il2CppType.Of<TextMeshProUGUI>())?.TryCast<TextMeshProUGUI>();
        if (template != null && template.text == original && template.font == text.font &&
            template.fontSize == text.fontSize && template.characterSpacing != text.characterSpacing)
            text.characterSpacing = template.characterSpacing;
    }

    internal static void Apply(TMP_Text text, DecorativeCaption? caption)
    {
        if (caption == null && states.Count == 0) return;
        int id = text.GetInstanceID();
        states.TryGetValue(id, out var state);
        if (state != null && (state.View != text || state.Caption != caption ||
            state.Auto != text.enableAutoSizing || (!state.Auto && state.AppliedSize != text.fontSize)))
        {
            if (state.View == text) state.Restore();
            states.Remove(id);
            state = null;
        }
        if (caption == null) return;
        if (state == null)
        {
            var fonts = Plugin.Instance.DecorativeFonts.TmpUnavailable ? Plugin.Instance.Fonts : Plugin.Instance.DecorativeFonts;
            var primary = text.font;
            var metrics = caption.Measure(ch => fonts.GlyphFor(ch, primary));
            bool auto = text.enableAutoSizing;
            float size = auto && text.fontSizeMax > 0 ? text.fontSizeMax : text.fontSize;
            states[id] = state = new(text, caption, metrics, text.characterSpacing, size, auto);
        }
        // Layout groups can change the usable width after OnEnable.
        var margin = text.margin;
        float width = text.rectTransform.rect.width - margin.x - margin.z;
        var (spacing, point) = state.Metrics.Fit(width, state.NativeSize, state.NativeSpacing, state.Auto);
        if (text.characterSpacing != spacing) text.characterSpacing = spacing;
        if (!state.Auto && text.fontSize != point) text.fontSize = point;
        state.AppliedSize = point;
    }

    internal static void Prune()
    {
        foreach (int id in states.Where(p => p.Value.View == null).Select(p => p.Key).ToArray())
            states.Remove(id);
    }
}
