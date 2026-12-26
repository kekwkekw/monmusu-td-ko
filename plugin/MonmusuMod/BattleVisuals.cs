using Il2CppInterop.Runtime;
using TMPro;
using UnityEngine;
using UnityEngine.UI;

namespace MonmusuMod;

internal static class BattleVisuals
{
    internal static void Prime(PlayerActionView view)
    {
        if (view.m_EvacuateButton?.image is { } retreat) ImageHooks.PrimeButton(retreat);
        if (view.m_MoveButton?.image is { } move) ImageHooks.PrimeButton(move);
    }

    internal static bool IsSwap(Image image)
    {
        var button = image.GetComponent(Il2CppType.Of<Selectable>())?.TryCast<Selectable>();
        return button != null && button.transition == Selectable.Transition.SpriteSwap &&
            button.targetGraphic == image;
    }

    // Text embedded in the prefab never needs to pass through TMP_Text.set_text.
    // Skip frequently pooled damage numbers and use the normal reversible F2 binding.
    public static void WorldText(TextMeshPro __instance)
    {
        if (__instance == null || string.IsNullOrEmpty(__instance.text)) return;
        foreach (char c in __instance.text)
        {
            if (c is >= '\u3040' and <= '\u30ff' or >= '\u3400' and <= '\u9fff' or >= '\uac00' and <= '\ud7a3')
            {
                UiHooks.TmpReady(__instance);
                return;
            }
        }
    }

    // Only inspect the two dedicated pointer roots. No whole-scene renderer scans.
    static void Bind(GameObject? root)
    {
        if (root == null) return;
        try
        {
            var sprite = root.GetComponentInChildren(Il2CppType.Of<SpriteRenderer>(), true)?.TryCast<SpriteRenderer>();
            if (sprite != null) ImageHooks.World(sprite);
        }
        catch (Exception ex) { Plugin.Instance.Log.LogWarning("MM_POINTER_FAILED " + ex.Message); }
    }

    public static void Target(BattleObject __instance) => Bind(__instance.m_targetPointer);
    public static void Enemy(BattleObject __instance) => Bind(__instance.m_enemyTargetPointer);
    public static void Held(CharacterGraspIcon __instance) => Bind(__instance.m_enemyTargetPointer);
}
