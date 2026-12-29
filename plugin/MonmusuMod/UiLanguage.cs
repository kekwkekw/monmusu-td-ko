using System.Diagnostics;
using Il2CppInterop.Runtime;
using MonmusuMod.Core;
using TMPro;
using UnityEngine;
using UnityEngine.UI;

namespace MonmusuMod;

internal static class UiLanguage
{
    readonly record struct Pair(string Jp, string Ko)
    {
        public string Current => RuntimeLanguage.Korean ? Ko : Jp;
        public bool Matches(string value) => value == Jp || value == Ko;
    }
    readonly record struct Label(Graphic Renderer, string Path, MasterSlot Slot, Pair Pair, DecorativeCaption? Caption)
    {
        public bool PendingHelp => Pair.Jp == Pair.Ko && HelpBody.IsBody(Path);
        public bool Matches(string value) => Pair.Matches(value) || Caption?.Text == value;
        public string Current => RuntimeLanguage.Korean && Caption != null ? Caption.Text : Pair.Current;
        // A prefab can be enabled before it is attached to the final page.
        // Only carry a forward-verified UI pair across that move.
        // The same Korean label may have several different Japanese sources.
        public bool ValidAt(string path)
        {
            if (Path == path) return true;
            if (Slot != MasterSlot.None) return false;
            if (MissionLabels.IsConditionPath(Path) && MissionLabels.IsConditionPath(path) &&
                UiLanguageMaster.Ambiguous(Pair.Ko)) return true;
            // The popup animation reparents the entire carousel. Its labels
            // still belong to the same help body inside the new hierarchy.
            if (HelpBody.IsBody(Path) && HelpBody.IsBody(path) &&
                (PendingHelp || ResolveBody(Renderer, Pair.Jp, true) == (Pair.Jp, Pair.Ko))) return true;
            if (UiDisplayText.MatchesLabel(Pair.Jp, Pair.Ko, path,
                static key => Plugin.Instance.Package?.MasterUi.TranslateUi(key))) return true;
            if (Plugin.Instance.Package?.MasterUi.Missions.Resolve(path, Pair.Jp) == (Pair.Jp, Pair.Ko)) return true;
            return UiDisplayText.FormattedLabel(path, Pair.Jp, UiLanguageMaster.ToKorean,
                UiLanguageMaster.ToJapanese) == (Pair.Jp, Pair.Ko);
        }
    }
    static readonly Dictionary<int, Label> labels = new();
    static readonly Dictionary<int, (cUnitStatusDialog View, Pair Pair)> prefixes = new();
    // A newer language switch supersedes every pending write from the old one.
    static readonly Dictionary<int, (Graphic Renderer, string Path)> changed = new();
    static int revision;
    static int nextSweep;

    internal static bool ProtectedPath(string path) =>
        path.StartsWith("MM_", StringComparison.Ordinal) || path.Contains("/MM_", StringComparison.Ordinal) ||
        path.Contains("MonmusuOptions", StringComparison.Ordinal) ||
        path.Contains("UserName", StringComparison.OrdinalIgnoreCase) ||
        path.Contains("PlayerName", StringComparison.OrdinalIgnoreCase) ||
        MissionLabels.IsRowTemplate(path);

    internal static string Forget(Graphic text, string value)
    {
        int id = text.GetInstanceID();
        labels.Remove(id);
        changed.Remove(id);
        return value;
    }

    internal static bool TryRetain(Graphic text, string value, string path, out string selected)
    {
        if (labels.TryGetValue(text.GetInstanceID(), out var known) && known.Renderer == text &&
            !known.PendingHelp && known.Matches(value) && known.ValidAt(path) &&
            !NeedsMissionSource(path, value) &&
            // Recycled descriptions can share one Korean string. Resolve the
            // live table again when the game supplies a prelocalized value.
            !(known.Slot is MasterSlot.Ability or MasterSlot.UniqueWeapon && value == known.Pair.Ko))
        {
            if (known.Path != path) labels[text.GetInstanceID()] = known with { Path = path };
            selected = known.Current;
            return true;
        }
        selected = value;
        return false;
    }

    // The game sometimes prefixes a translated character or quest name with
    // an index. Translate only the complete remaining field, retaining all digits.
    static string? Master(string value, bool korean, string? path = null)
    {
        string? Lookup(string source) => korean ? UiLanguageMaster.ToKorean(source) : UiLanguageMaster.ToJapanese(source);
        if (Lookup(value) is { } exact) return exact;
        if (path?.EndsWith("/BomListIcon(Clone)/AbilityNameText", StringComparison.Ordinal) == true &&
            value.StartsWith('【') && value.EndsWith('】') && Lookup(value[1..^1]) is { } ability)
            return "【" + ability + "】";
        if (path?.EndsWith("/Unit_StatusView/Class/SpeciesText", StringComparison.Ordinal) == true && value.Contains(','))
        {
            var names = value.Split(',');
            for (int n = 0; n < names.Length; n++)
            {
                if (Lookup(names[n]) is not { } translated) return null;
                names[n] = translated;
            }
            return string.Join(',', names);
        }
        if (value.Length == 0 || !char.IsDigit(value[0])) return null;
        int i = 1;
        while (i < value.Length && (char.IsDigit(value[i]) || value[i] is '-' or '.' or ' ' or '　')) i++;
        return i < value.Length && Lookup(value[i..]) is { } result ? value[..i] + result : null;
    }

    // A serialized ability label and its typed name can be in different
    // languages while a table switch is in progress.
    static Pair? Tribe(string path, string value)
    {
        if (prefixes.Count == 0 || !path.EndsWith("/StatusDialog/UnitTribeTextArea/Title/TitleText", StringComparison.Ordinal)) return null;
        foreach (var (_, prefix) in prefixes.Values)
        {
            string? head = value.StartsWith(prefix.Jp, StringComparison.Ordinal) ? prefix.Jp
                : value.StartsWith(prefix.Ko, StringComparison.Ordinal) ? prefix.Ko : null;
            if (head == null) continue;
            string tail = value[head.Length..];
            return new(prefix.Jp + (Master(tail, false) ?? tail), prefix.Ko + (Master(tail, true) ?? tail));
        }
        return null;
    }

    static (string Jp, string Ko)? ResolveBody(Graphic text, string value, bool complete = false)
    {
        var help = UiLanguageMaster.Help;
        if (!help.Ambiguous(value)) return help.Resolve(value);
        var content = text.transform.parent;
        var blocks = new List<string>();
        int index = -1;
        for (int i = 0; i < content.childCount; i++)
        {
            var child = content.GetChild(i);
            var label = child.GetComponent(Il2CppType.Of<TextMeshProUGUI>())?.TryCast<TextMeshProUGUI>();
            if (label == null) continue;
            string rendered = label == text ? value : label.text;
            if (string.IsNullOrWhiteSpace(rendered)) continue;
            if (label == text) index = blocks.Count;
            blocks.Add(rendered);
        }
        var resolved = help.ResolvePage(blocks, index);
        if (resolved != null || !complete) return resolved;
        var window = content.GetComponentInParent(Il2CppType.Of<WindowPageHelp>(), true)?.TryCast<WindowPageHelp>();
        if (window == null) return null;
        var group = window.m_helpWindowHelpId;
        int id = window.m_helpWindowId;
        if (string.IsNullOrEmpty(group) && id <= 0) return null;
        return help.ResolvePage(blocks, index, jp => UiLanguageMaster.InHelpWindow(jp, group, id));
    }

    static bool NeedsMissionSource(string path, string value) =>
        UiLanguageMaster.Ambiguous(value) && MissionLabels.IsConditionPath(path);

    internal static string Bind(Graphic text, string value, string rendered, string path,
        MasterSlot slot = MasterSlot.None, (string Jp, string Ko)? display = null)
    {
        int id = text.GetInstanceID();
        Pair pair;
        if (HelpBody.IsBody(path))
        {
            if (ResolveBody(text, value) is { } body) pair = new(body.Jp, body.Ko);
            // The game may not have instantiated subsequent text/image
            // siblings yet. Retain only the exact unresolved caption for F2.
            else if (UiLanguageMaster.Help.Ambiguous(value)) pair = new(value, value);
            else return Forget(text, value);
        }
        else if (display is { } resolved) pair = new(resolved.Jp, resolved.Ko);
        else if (Plugin.Instance.Package?.MasterUi.Missions.Resolve(path, value) is { } mission)
            pair = new(mission.Jp, mission.Ko);
        // The row may not yet have its data during OnEnable. In Korean mode
        // defer lookup until F2, when the visible row is fully initialized.
        else if (NeedsMissionSource(path, value))
            pair = new(RuntimeLanguage.Korean ? value : UiLanguageMaster.MissionSource(text, value) ?? value, value);
        else if (rendered != value) pair = new(UiDisplayText.ContainsHangul(value) ? Master(value, false) ?? value : value, rendered);
        else if (slot is MasterSlot.Ability or MasterSlot.UniqueWeapon)
        {
            // Never use another table's global reverse entry for these fields.
            Forget(text, value);
            if (UiLanguageMaster.Switching) changed[id] = (text, path);
            return value;
        }
        else if (Tribe(path, value) is { } tribe) pair = tribe;
        else if (Plugin.Instance.Package?.MasterUi.HeaderSource(path, value) is { } title)
            pair = new(title, value);
        else if (UiDisplayText.FormattedLabel(path, value, static s => UiLanguageMaster.ToKorean(s),
                 static s => UiLanguageMaster.ToJapanese(s)) is { } label) pair = new(label.Jp, label.Ko);
        else if (UiDisplayText.ContainsHangul(value) && Master(value, false, path) is { } jp) pair = new(jp, value);
        // In steady-state Korean mode the game receives localized typed fields.
        // A Japanese label from elsewhere must not acquire a translation just
        // because a master field happens to use the same source.
        else if ((!RuntimeLanguage.Korean || UiLanguageMaster.Switching) && Master(value, true, path) is { } ko) pair = new(value, ko);
        else return Forget(text, value);
        var caption = text is TMP_Text tmp && DecorativeLayout.Eligible(tmp)
            ? DecorativeCaption.Parse(pair.Ko) : null;
        if (caption != null && value == caption.Text && MissionLabels.IsClaimClone(path))
            DecorativeLayout.RestoreCloneSpacing((TMP_Text)text, pair.Jp);
        var binding = new Label(text, path, slot, pair, caption);
        labels[id] = binding;
        if (UiLanguageMaster.Switching) changed[id] = (text, path);
        return binding.Current;
    }

    internal static DecorativeCaption? Caption(TMP_Text text) =>
        labels.TryGetValue(text.GetInstanceID(), out var label) && label.Renderer == text ? label.Caption : null;

    internal static void BindPrefix(cUnitStatusDialog view, string source, string translated)
    {
        int id = view.GetInstanceID();
        if (source != translated) prefixes[id] = (view, new(source, translated));
        if (prefixes.TryGetValue(id, out var known) && known.View == view && known.Pair.Matches(source))
            view.m_tribeTextPrefix = known.Pair.Current;
    }

    static void Prune()
    {
        UiPresentation.Prune();
        foreach (int key in labels.Where(p => p.Value.Renderer == null).Select(p => p.Key).ToArray())
            labels.Remove(key);
        foreach (int key in prefixes.Where(p => p.Value.View == null).Select(p => p.Key).ToArray())
            prefixes.Remove(key);
    }

    internal static void Tick()
    {
        UiLanguageMaster.Tick();
        if (!UiLanguageMaster.Switching && changed.Count > 0)
        {
            int current = revision;
            var pending = changed.ToArray();
            changed.Clear();
            foreach (var (id, entry) in pending)
            {
                if (revision != current) break;
                var renderer = entry.Renderer;
                if (renderer == null || !renderer.isActiveAndEnabled ||
                    entry.Path != UiPresentation.PathOf(renderer.transform)) continue;
                if (renderer is Text text) UiHooks.LegacyReady(text);
                else if (renderer is TMP_Text tmp) UiHooks.TmpReady(tmp);
            }
        }
        UiWeight.StoryTick();
        if (Time.frameCount < nextSweep) return;
        nextSweep = Time.frameCount + 600;
        Prune();
    }

    // Each carousel page owns its vertical ScrollRect. Its VerticalLayoutGroup
    // places the text and images but does not control the children's heights.
    // Reflow once after all blocks have their new glyphs and font metrics.
    readonly record struct HelpPage(RectTransform Content, ScrollRect? Scroll, float Position)
    {
        public readonly List<TextMeshProUGUI> Views = new();

        internal static HelpPage Capture(RectTransform content)
        {
            var scroll = content.GetComponentInParent(Il2CppType.Of<ScrollRect>(), true)?.TryCast<ScrollRect>();
            if (scroll == null || scroll.content != content || !scroll.vertical) return new(content, null, 1);
            float position = content.rect.height > scroll.viewport.rect.height
                ? Mathf.Clamp01(scroll.verticalNormalizedPosition) : 1;
            return new(content, scroll, position);
        }

        internal void Reflow()
        {
            LayoutRebuilder.ForceRebuildLayoutImmediate(Content);
            if (Scroll != null)
            {
                Scroll.StopMovement();
                Scroll.verticalNormalizedPosition = Content.rect.height > Scroll.viewport.rect.height ? Position : 1;
            }
            // A JP-first carousel can already have culled its neighbours when
            // TMP adds their first Korean fallback mesh. With no change to the
            // parent's cull state, those children would remain visible.
            foreach (var view in Views)
            {
                view.ForceMeshUpdate();
                view.RecalculateClipping();
            }
            if (Scroll != null)
                Scroll.viewport.GetComponent(Il2CppType.Of<RectMask2D>())?.TryCast<RectMask2D>()?.PerformClipping();
            foreach (var view in Views)
            {
                var children = view.m_subTextObjects;
                if (children == null) continue;
                bool culled = view.canvasRenderer.cull;
                for (int i = 1; i < children.Length; i++)
                {
                    var child = children[i];
                    if (child == null || !child.isActiveAndEnabled) continue;
                    child.canvasRenderer.cull = culled;
                }
            }
        }
    }

    internal static void Refresh()
    {
        var watch = Stopwatch.StartNew();
        revision++;
        changed.Clear();
        UiLanguageMaster.Refresh();
        long master = watch.ElapsedTicks;
        Prune();
        int updated = 0;
        Dictionary<int, HelpPage>? pages = null;
        foreach (var (view, pair) in prefixes.Values)
            if (pair.Matches(view.m_tribeTextPrefix)) view.m_tribeTextPrefix = pair.Current;
        foreach (var entry in labels.Values.ToArray())
        {
            var renderer = entry.Renderer;
            UiHooks.Guard(() =>
            {
                var label = entry;
                // Inactive pooled objects get their language on the next OnEnable.
                if (renderer == null) return;
                if (!renderer.isActiveAndEnabled || UiHooks.Protected(renderer))
                {
                    if (label.Slot is MasterSlot.Ability or MasterSlot.UniqueWeapon) labels.Remove(renderer.GetInstanceID());
                    return;
                }
                string path = UiPresentation.PathOf(renderer.transform);
                if (ProtectedPath(path) || !label.ValidAt(path))
                {
                    labels.Remove(renderer.GetInstanceID());
                    return;
                }
                if (!RuntimeLanguage.Korean && renderer is TMP_Text condition &&
                    NeedsMissionSource(path, label.Pair.Ko) && condition.text == label.Pair.Ko)
                {
                    if (UiLanguageMaster.MissionSource(renderer, condition.text) is not { } jp) return;
                    labels[renderer.GetInstanceID()] = label = label with { Pair = new(jp, condition.text) };
                }
                if (label.PendingHelp)
                {
                    if (renderer is not TMP_Text pending || !label.Matches(pending.text) ||
                        ResolveBody(renderer, pending.text, true) is not { } resolved) return;
                    labels[renderer.GetInstanceID()] = label = label with { Pair = new(resolved.Jp, resolved.Ko) };
                }
                if (label.Path != path) labels[renderer.GetInstanceID()] = label with { Path = path };
                if (renderer is Text text && label.Matches(text.text))
                {
                    text.text = label.Current;
                    if (!ScenarioButton.StyleLabel(text)) Plugin.Instance.Fonts.Apply(text);
                    updated++;
                }
                else if (renderer is TMP_Text tmp && label.Matches(tmp.text))
                {
                    bool body = HelpBody.IsBody(path);
                    if (body && tmp.rectTransform.parent.TryCast<RectTransform>() is { } content)
                    {
                        pages ??= new();
                        int id = content.GetInstanceID();
                        if (!pages.ContainsKey(id)) pages.Add(id, HelpPage.Capture(content));
                        if (tmp.TryCast<TextMeshProUGUI>() is { } view) pages[id].Views.Add(view);
                    }
                    tmp.text = label.Current;
                    UiHooks.Style(tmp, path);
                    if (body && tmp.preferredHeight is > 0 and < float.PositiveInfinity)
                        tmp.rectTransform.SetSizeWithCurrentAnchors(RectTransform.Axis.Vertical, tmp.preferredHeight);
                    updated++;
                }
                else labels.Remove(renderer.GetInstanceID());
            });
        }
        if (pages != null)
            foreach (var page in pages.Values) UiHooks.Guard(page.Reflow);
        // Mixed master fragments may have Hangul but no reversible pair.
        // Their material and geometry must still follow the F2 state.
        long labelsDone = watch.ElapsedTicks;
        UiHooks.RefreshPeriod();
        UiPresentation.RefreshWeight();
        watch.Stop();
        static long Us(long ticks) => ticks * 1000000L / Stopwatch.Frequency;
        Plugin.Instance.Log.LogInfo($"MM_UI_LANGUAGE korean={RuntimeLanguage.Korean} tracked={labels.Count} visible={updated} elapsed_ms={watch.ElapsedMilliseconds} master_start_us={Us(master)} labels_us={Us(labelsDone-master)} weight_us={Us(watch.ElapsedTicks-labelsDone)}");
    }
}
