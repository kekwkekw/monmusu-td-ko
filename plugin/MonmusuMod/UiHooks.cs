using System.Text;
using Il2CppInterop.Runtime;
using MonmusuMod.Core;
using TMPro;
using UnityEngine;
using UnityEngine.UI;
using Utage;

namespace MonmusuMod;

internal static class UiHooks
{
    [ThreadStatic] static bool applying;
    static readonly HashSet<string> logged = new(StringComparer.Ordinal);
    // The generated generic overload has invalid Cast<T> constraints in this
    // game's interop. Use the retained native Type/Boolean overload instead.
    internal static bool Protected(Component text) => text == null || text.GetComponentInParent(Il2CppType.Of<InputField>(), true) != null ||
        text.GetComponentInParent(Il2CppType.Of<TMP_InputField>(), true) != null || text.GetComponentInParent(Il2CppType.Of<AdvUguiMessageWindow>(), true) != null ||
        text.GetComponentInParent(Il2CppType.Of<AdvUguiBacklog>(), true) != null || text.GetComponentInParent(Il2CppType.Of<AdvUguiSelection>(), true) != null ||
        text.TryCast<UguiNovelText>() != null;
    static bool Japanese(string value)
    {
        foreach (char c in value)
            if (c is >= '\u3040' and <= '\u30ff' or >= '\u3400' and <= '\u9fff') return true;
        return false;
    }
    static string Legacy(Text text, string value)
    {
        if (string.IsNullOrEmpty(value)) return UiLanguage.Forget(text, value);
        var path = Japanese(value) || UiDisplayText.ContainsHangul(value) ? UiPresentation.PathOf(text.transform) : null;
        if (path != null && UiLanguage.ProtectedPath(path)) return UiLanguage.Forget(text, value);
        if (path != null) return Render(text, value, path, "Text");
        if (Translate(value, "Text") is not { } direct) return UiLanguage.Forget(text, value);
        path = UiPresentation.PathOf(text.transform);
        return UiLanguage.ProtectedPath(path) ? UiLanguage.Forget(text, value) : UiLanguage.Bind(text, value, direct, path);
    }
    // This button can regenerate the countdown directly from its own formats.
    // Only observe the home instance and leave the portal and unknown formats alone.
    const string PeriodSuffix = "/HomeSugorokuEventButton/Period";
    static TMP_Text? periodText;
    static void ObservePeriod(TMP_Text text)
    {
        if (text == periodText) return;
        periodText = text;
        SetPeriodLanguage(text);
    }
    internal static void RefreshPeriod() => Guard(() =>
    {
        if (periodText != null && UiPresentation.PathOf(periodText.transform).EndsWith(PeriodSuffix, StringComparison.Ordinal))
            SetPeriodLanguage(periodText);
        else periodText = null;
    });
    static void SetPeriodLanguage(TMP_Text label)
    {
        var owner = label.GetComponentInParent(Il2CppType.Of<SugorokuPeriodButton>(), true)?.TryCast<SugorokuPeriodButton>();
        if (owner == null || owner.m_periodText != label) return;
        string? Lookup(string jp) => Plugin.Instance.Package?.MasterUi.TranslateUi(jp);
        string Select(string current, string jp) => Lookup(jp) is { } ko && (current == jp || current == ko)
            ? (RuntimeLanguage.Korean ? ko : jp) : current;
        var days = Select(owner.m_periodDayFormat, "あと {0}日");
        var time = Select(owner.m_periodTimeFormat, "あと {0:00}:{1:00}");
        if (days != owner.m_periodDayFormat) owner.m_periodDayFormat = days;
        if (time != owner.m_periodTimeFormat) owner.m_periodTimeFormat = time;
        if (!label.isActiveAndEnabled || !owner.isActiveAndEnabled || owner.m_data == null) return;
        owner.UpdatePeriod();
        if (RuntimeLanguage.Korean && !string.IsNullOrEmpty(label.text))
        {
            var translated = UiDisplayText.Render(label.text, PeriodSuffix, Lookup);
            if (label.text != translated) label.text = translated;
            Style(label, UiPresentation.PathOf(label.transform));
        }
    }
    static string Tmp(TMP_Text text, string value, string path)
    {
        if (string.IsNullOrEmpty(value) || UiLanguage.ProtectedPath(path)) return UiLanguage.Forget(text, value);
        return Render(text, value, path, "TMP");
    }
    static string Render(Graphic text, string value, string path, string renderer)
    {
        if (UiLanguage.TryRetain(text, value, path, out var previous)) return previous;
        var display = Plugin.Instance.Package?.MasterUi.Display;
        var slot = MasterSlot.None;
        var pair = display?.Resolve(path, value, out slot);
        if (pair != null && logged.Add("master:" + slot))
            Plugin.Instance.Log.LogInfo($"MM_MASTER_DISPLAY slot={slot} renderer={renderer}");
        var direct = pair?.Ko ?? Translate(value, renderer, path);
        if (direct == null && slot != MasterSlot.None && Japanese(value) && !UiDisplayText.ContainsHangul(value) &&
            logged.Add("master-miss:" + slot))
            Plugin.Instance.Log.LogInfo($"MM_MASTER_DISPLAY_MISS slot={slot} renderer={renderer} key={TranslationPackage.Hash(Encoding.UTF8.GetBytes(value))}");
        var rendered = direct != null && text is Text ? direct
            : UiDisplayText.Render(direct ?? value, path, s => Translate(s, renderer + "-format"));
        return UiLanguage.Bind(text, value, rendered, path, slot, pair);
    }
    static string? Translate(string value, string renderer, string? path = null)
    {
        var result = Plugin.Instance.Package?.MasterUi.TranslateUi(value);
        if (result != null)
        {
            result = UiDisplayText.ContextLabel(value, result, path);
            string key = TranslationPackage.Hash(Encoding.UTF8.GetBytes(value));
            if (logged.Add(renderer + key)) Plugin.Instance.Log.LogInfo($"MM_UI_APPLIED renderer={renderer} key={key}");
        }
        return result;
    }
    internal static void Guard(Action action)
    {
        if (applying) return;
        try { applying = true; action(); }
        catch (Exception ex) { Plugin.Instance.Log.LogWarning("MM_UI_FAILED: " + ex); }
        finally { applying = false; }
    }
    public static void LegacySet(Text __instance, ref string value)
    {
        if (applying) return;
        try { if (!Protected(__instance)) value = Legacy(__instance, value); }
        catch (Exception ex) { Plugin.Instance.Log.LogWarning("MM_UI_FAILED: " + ex.Message); }
    }
    public static void TmpSet(TMP_Text __instance, ref string value)
    {
        if (applying) return;
        try
        {
            if (Protected(__instance)) return;
            string path = UiPresentation.PathOf(__instance.transform);
            value = Tmp(__instance, value, path);
        }
        catch (Exception ex) { Plugin.Instance.Log.LogWarning("MM_UI_FAILED: " + ex.Message); }
    }
    public static void LegacyReady(Text __instance) => Guard(() =>
    {
        if (Protected(__instance) || __instance.name == "MM_Label") return;
        string current = __instance.text;
        string translated = Legacy(__instance, current);
        if (current != translated) __instance.text = translated;
        if (!ScenarioButton.StyleLabel(__instance)) Plugin.Instance.Fonts.Apply(__instance);
    });
    public static void TmpReady(TMP_Text __instance) => Guard(() =>
    {
        if (Protected(__instance)) return;
        string current = __instance.text;
        string path = UiPresentation.PathOf(__instance.transform);
        string translated = Tmp(__instance, current, path);
        if (current != translated) __instance.text = translated;
        Style(__instance, path);
        HomeOptions.Observe(__instance, path);
        if (path.EndsWith(PeriodSuffix, StringComparison.Ordinal)) ObservePeriod(__instance);
    });
    internal static void Style(TMP_Text __instance, string path)
    {
        bool decorative = __instance.font?.name.Contains("Kurokane", StringComparison.OrdinalIgnoreCase) == true;
        var regular = Plugin.Instance.Fonts;
        var maple = Plugin.Instance.DecorativeFonts;
        var fonts = decorative ? maple : regular;
        if (!fonts.TryApplyTmp(__instance) && !ReferenceEquals(regular, maple))
            (decorative ? regular : maple).TryApplyTmp(__instance);
        UiPresentation.Apply(__instance, path);
    }
    public static void StatusStarting(cUnitStatusDialog __instance) => Guard(() =>
    {
        string source = __instance.m_tribeTextPrefix;
        if (string.IsNullOrEmpty(source)) return;
        string translated = UiDisplayText.TribePrefix(source, value => Translate(value, "StatusPrefix"));
        UiLanguage.BindPrefix(__instance, source, translated);
    });
}
