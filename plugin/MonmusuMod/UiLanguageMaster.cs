using System.Diagnostics;
using Il2CppInterop.Runtime;
using Il2CppInterop.Runtime.InteropTypes;
using Field = Il2CppSystem.Reflection.FieldInfo;
using Native = Il2CppSystem.Object;
using NativeList = Il2CppSystem.Collections.IList;
using Asset = UnityEngine.Object;

namespace MonmusuMod;

// Only slots reached through MasterUiTranslations.ApplyMaster are registered.
// Keep both spellings by field, not by translating a Korean string backwards.
internal static class UiLanguageMaster
{
    internal sealed class Slot
    {
        readonly Il2CppObjectBase owner;
        readonly int index;
        readonly Field? field;
        readonly string? name;
        readonly Slot? parent;

        public Slot(Il2CppObjectBase owner, int index) => (this.owner, this.index) = (owner, index);
        public Slot(Native owner, Field field, string name, Slot? parent)
            => (this.owner, this.field, this.name, this.parent) = (owner, field, name, parent);

        public (IntPtr, int, string?) Key => (owner.Pointer, index, name);

        // A boxed struct is a copy. Fetch its current value to avoid writing back
        // old siblings when several columns on the same record change language.
        Native Container => parent == null ? (Native)owner : parent.Read();
        public bool MatchesHelp(string? group, int id) =>
            name == "body" && Container.TryCast<ntd.database.cHelpWindowData>() is { } record &&
            HelpBody.MatchesWindow(group, id, record.helpId, record.id);
        public Native Read() => field != null ? field.GetValue(Container)
            : owner is Il2CppSystem.Array a ? a.GetValue(index) : ((NativeList)owner)[index];

        void Write(Native value)
        {
            if (field != null)
            {
                var current = Container;
                field.SetValue(current, value);
                parent?.Write(current);
            }
            else if (owner is Il2CppSystem.Array a) a.SetValue(value, index);
            else ((NativeList)owner)[index] = value;
        }

        public void Set(string text) => Write(new Il2CppSystem.String(IL2CPP.ManagedStringToIl2Cpp(text)));
    }

    internal readonly record struct Cell(Slot Slot, string Japanese, string Korean);
    internal sealed class Table
    {
        public readonly Asset Asset;
        public readonly bool IsHelp;
        public readonly bool IsMission;
        public readonly Dictionary<(IntPtr, int, string?), Cell> Cells = new();
        public int Writes { get; private set; }
        public Table(Asset asset)
        {
            Asset = asset;
            IsHelp = asset.name == "help_window_data";
            IsMission = asset.name == "mission_data";
        }

        public void Bind(Slot slot, string jp, string ko)
        {
            var key = slot.Key;
            Cells[key] = new(slot, jp, ko);
            if (IsHelp && key.Item3 == "body") Help.Add(jp, ko);
            // A label already on screen has no table locator. Do not guess
            // its counterpart if distinct live fields disagree.
            Register(forward, jp, ko);
            Register(reverse, ko, jp);
            if (!RuntimeLanguage.Korean) return;
            slot.Set(ko);
            Writes++;
        }
    }

    static readonly Dictionary<int, Table> tables = new();
    internal static readonly HelpBody Help = new();
    static readonly Dictionary<string, string?> forward = new(StringComparer.Ordinal);
    static readonly Dictionary<string, string?> reverse = new(StringComparer.Ordinal);
    static IEnumerator<Cell>? changes;
    internal static bool Switching => changes != null;
    static int writes, skipped;
    static long started;

    static void Register(Dictionary<string, string?> map, string from, string to)
    {
        if (!map.TryAdd(from, to) && map[from] != to) map[from] = null;
    }

    internal static string? ToJapanese(string ko) => reverse.GetValueOrDefault(ko);
    internal static string? ToKorean(string jp) => forward.GetValueOrDefault(jp);

    internal static bool Ambiguous(string ko) => reverse.TryGetValue(ko, out var source) && source == null;

    // Read the original captured at preload, even while F2 is rewriting the
    // live table. A recycled row can show the same Korean for a different ID.
    internal static string? MissionSource(UnityEngine.UI.Graphic label, string ko)
    {
        var row = label.GetComponentInParent(Il2CppType.Of<cMissionListContent>(), true)?.TryCast<cMissionListContent>();
        var record = row != null && row.m_MissionName == label ? row.m_MissionData?.m_MissionData : null;
        if (row == null)
        {
            var beginner = label.GetComponentInParent(Il2CppType.Of<cBeginnerPanelMissionListContent>(), true)
                ?.TryCast<cBeginnerPanelMissionListContent>();
            if (beginner != null && beginner.m_MissionName == label)
                record = beginner.m_MissionData?.m_MissionData;
        }
        if (record == null) return null;
        foreach (var table in tables.Values)
            if (table.IsMission && table.Asset != null &&
                table.Cells.TryGetValue((record.Pointer, 0, "text"), out var cell) && cell.Korean == ko)
                return cell.Japanese;
        return null;
    }

    // Only when complete text blocks are still ambiguous. Consult the live
    // record of the matching source, without holding extra native references.
    internal static bool InHelpWindow(string source, string? group, int id)
    {
        foreach (var table in tables.Values)
        {
            if (!table.IsHelp || table.Asset == null) continue;
            foreach (var cell in table.Cells.Values)
                if (cell.Japanese == source && cell.Slot.MatchesHelp(group, id)) return true;
        }
        return false;
    }

    internal static Table ForAsset(Asset asset)
    {
        int id = asset.GetInstanceID();
        if (!tables.TryGetValue(id, out var table) || table.Asset != asset)
            tables[id] = table = new Table(asset);
        return table;
    }

    internal static void Prune()
    {
        foreach (var id in tables.Where(p => p.Value.Asset == null).Select(p => p.Key).ToArray())
            tables.Remove(id);
    }

    static IEnumerable<Cell> Enumerate()
    {
        foreach (var table in tables.Values.ToArray())
        {
            if (table.Asset == null) continue;
            foreach (var cell in table.Cells.Values.ToArray())
            {
                if (table.Asset == null) break;
                yield return cell;
            }
        }
    }

    internal static void Refresh()
    {
        changes?.Dispose();
        Prune();
        changes = Enumerate().GetEnumerator();
        writes = skipped = 0;
        started = Stopwatch.GetTimestamp();
    }

    // The regular preload writes over 120,000 strings. Switch visible labels
    // immediately and let the backing tables catch up in bounded main-thread slices.
    internal static void Tick()
    {
        if (changes == null) return;
        long end = Stopwatch.GetTimestamp() + Stopwatch.Frequency / 500;
        bool korean = RuntimeLanguage.Korean;
        do
        {
            if (!changes.MoveNext())
            {
                changes.Dispose();
                changes = null;
                long elapsed = (Stopwatch.GetTimestamp() - started) * 1000 / Stopwatch.Frequency;
                Plugin.Instance.Log.LogInfo($"MM_MASTER_LANGUAGE korean={korean} written={writes} skipped={skipped} elapsed_ms={elapsed}");
                break;
            }
            var c = changes.Current;
            try
            {
                var target = korean ? c.Korean : c.Japanese;
                var original = korean ? c.Japanese : c.Korean;
                var current = c.Slot.Read()?.ToString();
                if (current == original)
                {
                    c.Slot.Set(target);
                    writes++;
                }
                else if (current != target) skipped++;
            }
            catch (Exception ex)
            {
                if (skipped++ == 0) Plugin.Instance.Log.LogWarning("MM_MASTER_LANGUAGE_SKIPPED " + ex.Message);
            }
        } while (Stopwatch.GetTimestamp() < end);
    }
}
