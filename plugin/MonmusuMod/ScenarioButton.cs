using Il2CppInterop.Runtime;
using MonmusuMod.Core;
using UnityEngine;
using UnityEngine.UI;

namespace MonmusuMod;

internal static class ScenarioButton
{
    static Text? caption, reference;

    internal static void Style(Transform button)
    {
        var view = RuntimeControls.Scene;
        if (view == null || view.m_engine == null) return;
        var row = view.m_engine.transform.Find("UI/MessageWindowManager/MessageWindow/RootChildren");
        if (row == null) return;
        var skip = row.Find("Skip");
        var auto = row.Find("Auto");
        var log = row.Find("BackLogButton");
        if (skip == null || auto == null || log == null) return;
        var image = button.GetComponent(Il2CppType.Of<Image>())?.TryCast<Image>();
        var sample = log.GetComponent(Il2CppType.Of<Image>())?.TryCast<Image>();
        var text = button.Find("Label")?.GetComponent(Il2CppType.Of<Text>())?.TryCast<Text>();
        var original = log.Find("Label")?.GetComponent(Il2CppType.Of<Text>())?.TryCast<Text>();
        if (image == null || sample == null || sample.sprite == null || text == null || original == null) return;

        // Config lives on Canvas-AdvUI. The other buttons share its world
        // camera but belong to AdvEngine/UI. Keep the native button, parent,
        // click handler and hide/show behavior. Only borrow Log's visuals.
        image.sprite = sample.sprite;
        image.type = sample.type;
        image.pixelsPerUnitMultiplier = sample.pixelsPerUnitMultiplier;
        image.color = sample.color;
        var rect = image.rectTransform;
        rect.sizeDelta = sample.rectTransform.sizeDelta;
        rect.pivot = sample.rectTransform.pivot;
        // One Skip-to-Auto interval to the left. Before the letterbox
        // scaler initializes, the UI canvas has zero scale in level4.
        var interval = auto.position - skip.position;
        var center = rect.parent.InverseTransformPoint(skip.position - interval);
        rect.anchoredPosition = interval.sqrMagnitude > 0f
            ? new Vector2(center.x, center.y) : new Vector2(42f, 100f);

        text.rectTransform.sizeDelta = original.rectTransform.sizeDelta;
        text.rectTransform.anchoredPosition = original.rectTransform.anchoredPosition;
        text.color = original.color;
        text.alignment = original.alignment;
        text.fontStyle = original.fontStyle;
        caption = text;
        reference = original;
        StyleLabel(text);
    }

    // The same label survives F2. Follow its translated value without
    // letting the general fallback restore Config's original Arial.
    internal static bool StyleLabel(Text text)
    {
        if (text != caption || reference == null) return false;
        bool korean = UiDisplayText.ContainsHangul(text.text);
        var font = korean ? Plugin.Instance.MenuFonts.EnsureFont() : reference.font;
        if (font == null) return false;
        text.font = font;
        text.fontSize = reference.fontSize + (korean ? 1 : 0);
        return true;
    }
}
