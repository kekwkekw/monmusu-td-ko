namespace MonmusuMod;

// WindowPageHelp emits one TextSource per block between local_image records
// and appends CRLF to each line, even the last line of the master field.
internal sealed class HelpBody
{
    readonly Dictionary<string, (string Jp, string Ko)?> fragments = new(StringComparer.Ordinal);

    readonly Dictionary<string, (string Jp, string Ko)[]> pages = new(StringComparer.Ordinal);

    internal static bool IsBody(string path) =>
        (path.EndsWith("/ScrollContent/TextSource(Clone)", StringComparison.Ordinal) ||
         path.EndsWith("/ScrollContent/TextSource", StringComparison.Ordinal)) &&
        (path.Contains("/Common_HelpWindow(Clone)/Common_Carousel/", StringComparison.Ordinal) ||
         path.Contains("/Common_HelpWindow/Common_Carousel/", StringComparison.Ordinal));

    void Register(string jp, string ko, List<(string Jp, string Ko)> page)
    {
        if (string.IsNullOrWhiteSpace(jp) || string.IsNullOrWhiteSpace(ko) || jp == ko) return;
        var pair = (jp, ko);
        page.Add(pair);
        if (!fragments.TryAdd(jp, pair) && fragments[jp] != pair) fragments[jp] = null;
        if (!fragments.TryAdd(ko, pair) && fragments[ko] != pair) fragments[ko] = null;
    }

    internal void Add(string jp, string ko)
    {
        if (pages.ContainsKey(jp)) return;
        var original = jp.Replace("\r\n", "\n").Split('\n');
        var translated = ko.Replace("\r\n", "\n").Split('\n');
        if (original.Length != translated.Length) return;
        var page = new List<(string Jp, string Ko)>();
        int start = 0;
        for (int i = 0; i <= original.Length; i++)
        {
            if (i < original.Length && !original[i].TrimStart().StartsWith("{\"local_image\"", StringComparison.Ordinal)) continue;
            if (i > start)
                Register(string.Join("\r\n", original, start, i - start) + "\r\n",
                         string.Join("\r\n", translated, start, i - start) + "\r\n", page);
            start = i + 1;
        }
        if (page.Count > 0) pages.Add(jp, page.ToArray());
    }

    internal (string Jp, string Ko)? Resolve(string value) => fragments.GetValueOrDefault(value);
    internal bool Ambiguous(string value) => fragments.TryGetValue(value, out var pair) && pair == null;

    // A repeated caption is reversible only if the other text blocks on the
    // same page agree on the exact source. Ignore stale neighbouring pages.
    internal (string Jp, string Ko)? ResolvePage(IReadOnlyList<string> blocks, int index,
        Func<string, bool>? matchesWindow = null)
    {
        if ((uint)index >= blocks.Count) return null;
        (string Jp, string Ko)? found = null;
        foreach (var (source, page) in pages)
        {
            if (page.Length != blocks.Count) continue;
            int i = 0;
            while (i < page.Length && (blocks[i] == page[i].Jp || blocks[i] == page[i].Ko)) i++;
            if (i != page.Length || (matchesWindow != null && !matchesWindow(source))) continue;
            if (found != null && found != page[index]) return null;
            found = page[index];
        }
        return found;
    }

    // Some windows use a page group, others specify the record directly.
    // A zero ID carries no evidence. Require every available key to agree.
    internal static bool MatchesWindow(string? group, int id, string? recordGroup, int recordId) =>
        (!string.IsNullOrEmpty(group) || id > 0) &&
        (string.IsNullOrEmpty(group) || group == recordGroup) &&
        (id <= 0 || id == recordId);
}
