using Il2CppInterop.Runtime;
using TMPro;
using UnityEngine;
using UnityEngine.UI;

namespace MonmusuMod;

internal static class HomeOptions
{
    const string EntryName = "MM_HomeOptions";
    static TMP_Text? pending;

    // TMP can notify us during parent activation or a canvas rebuild. Defer
    // changing the GridLayoutGroup's children until the next Update.
    internal static void Observe(TMP_Text text, string path)
    {
        if (ModMenu.Ready && path.EndsWith("/RightZone/Layout/ApplicationQuitButton/Image", StringComparison.Ordinal))
            pending = text;
    }

    internal static void Tick()
    {
        if (pending is null) return;
        var sample = pending;
        pending = null;
        if (sample == null || !sample.isActiveAndEnabled) return;
        var neighbor = sample.transform.parent;
        var grid = neighbor.parent;
        if (grid.Find(EntryName) != null) return;
        var source = neighbor.GetComponent(Il2CppType.Of<Image>())?.TryCast<Image>();
        if (source == null || source.sprite == null) return;

        // The neighbor has a serialized OnApplicationQuitButton listener.
        // Create a clean button and copy only its visual properties. The
        // native two-column grid places this last child in slot 12 on PC.
        var entry = new GameObject(EntryName, new[] { Il2CppType.Of<RectTransform>() });
        try
        {
            entry.SetActive(false);
            entry.transform.SetParent(grid, false);
            var image = entry.AddComponent(Il2CppType.Of<Image>()).Cast<Image>();
            image.sprite = source.sprite;
            image.type = source.type;
            image.pixelsPerUnitMultiplier = source.pixelsPerUnitMultiplier;
            image.color = source.color;
            var button = entry.AddComponent(Il2CppType.Of<Button>()).Cast<Button>();
            button.targetGraphic = image;
            button.onClick.AddListener((UnityEngine.Events.UnityAction)(Action)(
                () => RuntimeControls.Run("HomeOptionsClick", ModMenu.Open)));

            var caption = new GameObject("Label", new[] { Il2CppType.Of<RectTransform>() });
            var rect = caption.transform.Cast<RectTransform>();
            rect.SetParent(entry.transform, false);
            var original = sample.rectTransform;
            rect.anchorMin = original.anchorMin;
            rect.anchorMax = original.anchorMax;
            rect.sizeDelta = original.sizeDelta;
            rect.anchoredPosition = original.anchoredPosition;
            rect.localScale = original.localScale;
            var label = caption.AddComponent(Il2CppType.Of<TextMeshProUGUI>()).Cast<TextMeshProUGUI>();
            label.raycastTarget = false;
            label.font = sample.font;
            label.fontSharedMaterial = sample.fontSharedMaterial;
            label.fontSize = sample.fontSize;
            label.color = sample.color;
            label.alignment = sample.alignment;
            label.margin = sample.margin;
            label.enableWordWrapping = false;
            label.text = "모드 설정";
            entry.SetActive(true);
        }
        catch
        {
            UnityEngine.Object.Destroy(entry);
            throw;
        }
    }
}
