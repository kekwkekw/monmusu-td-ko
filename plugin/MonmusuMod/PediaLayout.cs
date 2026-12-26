using TMPro;
using UnityEngine;

namespace MonmusuMod;

internal static class PediaLayout
{
    const string StoryTitle = "/Story_Character(Clone)/LeftZone/ScrollView_Story/Viewport/Mask/Content/StoryContent(Clone)/Back/Name";
    const string ProfileBody = "/Story_Detail(Clone)/RightZone/Profile/ScrollView_Home/Viewport/Mask/Content/Text";

    readonly record struct NativeLayout(TMP_Text Text, bool Title, Vector4 Margin, bool Wrap, float LineSpacing);
    static readonly Dictionary<int, NativeLayout> originals = new();

    internal static void Apply(TMP_Text text, string path, bool enabled)
    {
        bool title = enabled && path.EndsWith(StoryTitle, StringComparison.Ordinal);
        bool profile = enabled && path.EndsWith(ProfileBody, StringComparison.Ordinal);
        if (!title && !profile && originals.Count == 0) return;

        int id = text.GetInstanceID();
        if (originals.TryGetValue(id, out var old) &&
            (old.Text != text || old.Title != title || !(title || profile)))
        {
            // F2, the original preset, and labels reused by another panel.
            originals.Remove(id);
            if (old.Text == text)
            {
                if (old.Title)
                {
                    text.margin = old.Margin;
                    text.enableWordWrapping = old.Wrap;
                }
                else text.lineSpacing = old.LineSpacing;
            }
        }
        if (!title && !profile) return;
        if (!originals.TryGetValue(id, out var native))
            originals[id] = native = new(text, title, text.margin, text.enableWordWrapping, text.lineSpacing);

        if (title)
        {
            // A 19 pt RHR line needs 27.52 units in the 21-unit slot. Grow
            // vertically around the same midline and let TMP fit long titles
            // within the native 10–19 range, clear of the reward badge.
            var margin = native.Margin;
            margin.y -= 3.5f;
            margin.w -= 3.5f;
            margin.z += 6f;
            if (text.margin != margin) text.margin = margin;
            if (text.enableWordWrapping) text.enableWordWrapping = false;
        }
        else
        {
            // RHR adds 0.448 em to each line. Bring the 18 pt profile's
            // baseline pitch from 31.46 to 24.26 units (Japanese 23.4).
            float spacing = native.LineSpacing - 40f;
            if (text.lineSpacing != spacing) text.lineSpacing = spacing;
        }
    }

    internal static void Prune()
    {
        foreach (int id in originals.Where(p => p.Value.Text == null).Select(p => p.Key).ToArray())
            originals.Remove(id);
    }
}
