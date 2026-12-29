using System.Text.Json.Serialization;
using System.Text.RegularExpressions;

namespace MonmusuMod.Core;

public interface IMasterNode
{
    IMasterNode? Field(string name);
    IEnumerable<IMasterNode>? Elements();
    string? Text { get; set; }
}

public sealed class MasterBinding
{
    [JsonPropertyName("class")] public string Class { get; set; } = "";
    [JsonPropertyName("source_id")] public string SourceId { get; set; } = "";
}
public sealed class MasterBindings
{
    [JsonPropertyName("schema_version")] public int SchemaVersion { get; set; }
    [JsonPropertyName("tables")] public Dictionary<string, MasterBinding> Tables { get; set; } = new();
}

public sealed class MasterUiTranslations
{
    readonly Dictionary<string, string> ui;
    readonly Dictionary<string, Dictionary<string, Dictionary<string, string>>> master;
    readonly MasterBindings bindings;
    readonly HashSet<string> displayMessages = new(StringComparer.Ordinal);
    static readonly Regex Segment = new(@"^[A-Za-z_][A-Za-z_0-9]*(?:\[\])*$");
    static readonly Regex Numeric = new(@"\d+(?:[.,]\d+)*");
    public MasterDisplay Display { get; } = new();
    public MissionLabels Missions { get; }
    public int UiCount => ui.Count;
    public int MasterCount => master.Values.Sum(t => t.Values.Sum(f => f.Count));
    public IEnumerable<string> KoreanTexts => ui.Values.Concat(master.Values.SelectMany(t => t.Values).SelectMany(f => f.Values));
    public MasterUiTranslations(Dictionary<string, string> ui,
        Dictionary<string, Dictionary<string, Dictionary<string, string>>> master, MasterBindings bindings)
    {
        this.ui = ui; this.master = master; this.bindings = bindings;
        if (bindings.SchemaVersion != 1) throw new InvalidDataException("Invalid master binding schema");
        foreach (var pair in ui) ValidatePair(pair.Key, pair.Value);
        foreach (var table in master)
        {
            if (!bindings.Tables.TryGetValue(table.Key, out var binding) || string.IsNullOrWhiteSpace(binding.Class))
                throw new InvalidDataException("Missing master class binding: " + table.Key);
            foreach (var field in table.Value)
            {
                if (!field.Key.Split('.').All(p => Segment.IsMatch(p)) || Structural(field.Key))
                    throw new InvalidDataException("Invalid/display-ineligible master field: " + field.Key);
                foreach (var pair in field.Value) ValidatePair(pair.Key, pair.Value);
            }
        }
        // Distinct static labels (e.g. 確認 and O K) can share one Korean
        // spelling. Let the UI hook retain their individual Japanese sources
        // only when it can translate every label in the group exactly.
        if (master.TryGetValue("message_data", out var messages))
            foreach (var group in messages.Values.SelectMany(f => f).Distinct().GroupBy(p => p.Value))
                if (group.Count() > 1 && group.All(p => !p.Key.Contains('{') && TranslateUi(p.Key) == p.Value))
                    displayMessages.Add(group.Key);
        Missions = new(ui, messages?.GetValueOrDefault("table[].message"),
            master.GetValueOrDefault("wallet_template")?.GetValueOrDefault("table[].wallet_name"));
    }
    public static bool Structural(string path)
    {
        string leaf = path.Split('.').Last().Replace("[]", "").ToLowerInvariant();
        return new[] { "id", "key", "code", "kana", "scenario_name", "m_name", "m_script" }.Contains(leaf) ||
            leaf.EndsWith("_id") || leaf.EndsWith("_ids") || leaf.EndsWith("_rid");
    }
    public static void ValidatePair(string jp, string ko)
    {
        static IEnumerable<string> Numbers(string text) => Numeric.Matches(text.Normalize(System.Text.NormalizationForm.FormKC)).Select(m => m.Value);
        if (string.IsNullOrEmpty(jp) || string.IsNullOrWhiteSpace(ko) || jp == ko || ko.Contains('\0') ||
            !ControlTokens.Read(jp).SequenceEqual(ControlTokens.Read(ko)) || !Numbers(jp).SequenceEqual(Numbers(ko)))
            throw new InvalidDataException("Invalid Master/UI pair or changed controls/numbers");
    }
    public string? TranslateUi(string exact) => ui.TryGetValue(exact, out var result) ? result : null;
    // Header titles use half-width kana even when menus use the same Korean
    // spelling for full-width labels. Never guess across tables or tied titles.
    public string? HeaderSource(string path, string displayed)
    {
        if (!path.EndsWith("/HeaderTitleCommon(Clone)/Text", StringComparison.Ordinal) ||
            !master.TryGetValue("header_message_data", out var fields) ||
            !fields.TryGetValue("table[].title", out var titles)) return null;
        string? source = null;
        foreach (var pair in titles)
        {
            if (pair.Value != displayed) continue;
            if (source != null) return null;
            source = pair.Key;
        }
        return source;
    }
    public bool HasMasterAsset(string name) => master.ContainsKey(name);
    public bool HasMaster(string name, string className) => master.ContainsKey(name) && bindings.Tables[name].Class == className;
    // Keep legacy snapshots from writing lookup keys excluded by tools/ui_workflow.py.
    static bool Lookup(string table, string field) => (table, field) is
        ("help_window_data", "table[].helpId") or
        ("mission_data", "table[].target") or
        ("ability_data", "table[].talentList[].activeData[].option[]" or "table[].talentList[].triggerData[].option[]") or
        ("charm_ability_meta_data", "table[].searchName");

    public int ApplyMaster(string name, string className, IMasterNode root, Action<string>? missingField = null,
        bool displayEnabled = false)
    {
        if (!HasMaster(name, className)) return 0;
        int count = 0;
        foreach (var field in master[name])
        {
            if (Lookup(name, field.Key)) continue;
            var slot = displayEnabled ? MasterDisplay.Source(name, className, field.Key) : MasterSlot.None;
            var nodes = new List<IMasterNode> { root };
            foreach (string segment in field.Key.Split('.'))
            {
                string fieldName = segment.Replace("[]", "");
                int arrays = (segment.Length - fieldName.Length) / 2;
                var children = new List<IMasterNode>();
                foreach (var parent in nodes)
                {
                    var child = parent.Field(fieldName);
                    if (child == null) { missingField?.Invoke(field.Key); continue; }
                    children.Add(child);
                }
                for (int i = 0; i < arrays; i++)
                    children = children.SelectMany(n =>
                    {
                        var elements = n.Elements();
                        if (elements == null) missingField?.Invoke(field.Key);
                        return elements ?? Array.Empty<IMasterNode>();
                    }).ToList();
                nodes = children;
            }
            foreach (var node in nodes)
                if (node.Text is { } text && !UiDisplayText.IsDateFormat(text) && field.Value.TryGetValue(text, out var translated))
                {
                    if (displayEnabled && name == "message_data" && displayMessages.Contains(translated)) continue;
                    // Ability tables also feed native formatters outside the
                    // observed panels. Index them without disabling those writes.
                    if (slot != MasterSlot.None && Display.Register(slot, text, translated) &&
                        slot is not (MasterSlot.Ability or MasterSlot.UniqueWeapon)) continue;
                    node.Text = translated;
                    count++;
                }
        }
        return count;
    }
    public static MasterUiTranslations Empty { get; } = new(new(), new(), new() { SchemaVersion = 1 });
}
