using System.Text.RegularExpressions;

namespace MonmusuMod.Core;

// Mission rows receive already formatted strings. Rebuild the two presentations
// together so a recycled row can start in either language, even mid-switch.
public sealed class MissionLabels
{
    const string List = "/MissionListView/";
    const string Content = "/ScrollView_Mission/Viewport/Mask/Content/";
    const string Row = List + "CommonMissionScroll" + Content + "Node(Clone)/";
    const string EventRow = List + "EventMissionScroll" + Content + "Node(Clone)/";
    const string Hierarchy = "ScrollContent_MissionHierarchy(Clone)/";
    const string MainRow = List + "CommonMissionScroll" + Content + Hierarchy + "MainContent/";
    const string Receive = "<cspace=0>受け<cspace=-2>取る";
    const string Button = "Present_Btn/Image";

    // Unity briefly enables the source rows before hiding and cloning them.
    // Leave the serialized caption and typography intact on the source only.
    public static bool IsRowTemplate(string path) =>
        path.Contains(List, StringComparison.Ordinal) &&
        (path.Contains(Content + "Node/", StringComparison.Ordinal) ||
         path.Contains(Content + "ScrollContent_MissionHierarchy/", StringComparison.Ordinal));

    public static bool IsClaimClone(string path) =>
        path.EndsWith(Row + Button, StringComparison.Ordinal) ||
        path.EndsWith(EventRow + Button, StringComparison.Ordinal);
    // A cheap filter for potentially ambiguous captions. The owning list
    // component must also identify the exact label and its bound record.
    public static bool IsConditionPath(string path)
    {
        if (path.Contains("/ScrollView_Mission_Panel/Viewport/Mask/Content/", StringComparison.Ordinal)
            || (path.Contains("Beginner", StringComparison.Ordinal) && path.Contains("Mission", StringComparison.Ordinal)
                && path.EndsWith("/Mission", StringComparison.Ordinal))) return true;
        if (!path.EndsWith("/Mission", StringComparison.Ordinal)) return false;
        if (path.EndsWith(Row + "Mission", StringComparison.Ordinal) ||
            path.EndsWith(EventRow + "Mission", StringComparison.Ordinal)) return true;
        return (path.Contains(List + "CommonMissionScroll" + Content + Hierarchy, StringComparison.Ordinal) ||
                path.Contains(List + "EventMissionScroll" + Content + Hierarchy, StringComparison.Ordinal)) &&
               (path.EndsWith("/MainContent/Mission", StringComparison.Ordinal) ||
                path.EndsWith("/ChildContent(Clone)/Mission", StringComparison.Ordinal));
    }
    readonly string? receiveKo;
    readonly Dictionary<string,string> messages;
    readonly Dictionary<string,(string Jp, string Ko)?> items = new(StringComparer.Ordinal);

    internal MissionLabels(Dictionary<string,string> ui, Dictionary<string,string>? messages,
        Dictionary<string,string>? wallet)
    {
        this.messages = messages ?? new();
        receiveKo = ui.GetValueOrDefault(Receive);
        if (wallet == null) return;
        foreach (var (jp, ko) in wallet)
        {
            if (!items.TryAdd(jp, (jp, ko))) items[jp] = null;
            if (!items.TryAdd(ko, (jp, ko))) items[ko] = null;
        }
    }

    public (string Jp, string Ko)? Resolve(string path, string value)
    {
        if (!path.Contains(List, StringComparison.Ordinal)) return null;
        bool Ends(string suffix) => path.EndsWith(suffix, StringComparison.Ordinal);
        // A clone may inherit the caption after Korean spacing was applied.
        // Restore only this button's exact marked-up source, never any "받기".
        if (IsClaimClone(path) && receiveKo != null &&
            (value == Receive || value == receiveKo || value == DecorativeCaption.Parse(receiveKo)?.Text))
            return (Receive, receiveKo);
        // The same formatted reward can be assigned on either side of F2.
        // Match live rows only, not templates, headers or unrelated Present fields.
        if (Ends(Row + "Present") || Ends(EventRow + "Present") || Ends(MainRow + "Present"))
            return Rewards(value);
        if (Ends(Row + "Progress") || Ends(EventRow + "Progress") || Ends(MainRow + "Progress"))
            return Counts(value, "進行度:{0}/{1}");
        if (Ends(List + "Time_Limit/Limit_Day/Frame/Day"))
        {
            const string hour = "{0}時間", minute = "{0}分";
            if (messages.TryGetValue(hour, out var h) && messages.TryGetValue(minute, out var m))
                return Counts(value, hour + minute.Replace("{0}", "{1}"), h + m.Replace("{0}", "{1}"))
                    ?? Counts(value, hour) ?? Counts(value, minute);
        }
        return null;
    }

    (string Jp, string Ko)? Counts(string value, string jp, string? ko = null)
    {
        ko ??= messages.GetValueOrDefault(jp);
        if (ko == null) return null;
        var numbers = Regex.Matches(value, "[0-9]+");
        if (numbers.Count != (jp.Contains("{1}") ? 2 : 1)) return null;
        string Expand(string template) => template.Replace("{0}", numbers[0].Value)
            .Replace("{1}", numbers.Count == 2 ? numbers[1].Value : "");
        var pair = (Jp: Expand(jp), Ko: Expand(ko));
        return value == pair.Jp || value == pair.Ko ? pair : null;
    }

    (string Jp, string Ko)? Rewards(string value)
    {
        const string format = "報酬:{0}";
        if (!messages.TryGetValue(format, out var ko) || !ko.EndsWith("{0}", StringComparison.Ordinal)) return null;
        var prefix = value.StartsWith(format[..^3], StringComparison.Ordinal) ? format[..^3] : ko[..^3];
        if (prefix.Length == 0 || !value.StartsWith(prefix, StringComparison.Ordinal)) return null;
        var jpItems = value[prefix.Length..].Split(',');
        var koItems = new string[jpItems.Length];
        for (int i = 0; i < jpItems.Length; i++)
        {
            string part = jpItems[i];
            int at = part.LastIndexOf('×');
            if (at <= 0 || at == part.Length - 1 || part[(at + 1)..].Any(c => c is < '0' or > '9')) return null;
            string name = part[..at];
            // Event MP and pass MoP are literal counters, unlike the translated shop tab.
            if (name is "MoP" or "MP") { koItems[i] = part; continue; }
            if (items.GetValueOrDefault(name) is not { } item) return null;
            jpItems[i] = item.Jp + part[at..];
            koItems[i] = item.Ko + part[at..];
        }
        return (format.Replace("{0}", string.Join(",", jpItems)), ko.Replace("{0}", string.Join(",", koItems)));
    }
}
