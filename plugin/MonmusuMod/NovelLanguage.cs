using System.Text;
using MonmusuMod.Core;
using UnityEngine.UI;
using Utage;

namespace MonmusuMod;

// Keep the compiled Utage commands, selection callbacks and voice history untouched.
// A renderer receives the JP/KO pair for its own row, not a reverse lookup by KO.
internal static class NovelLanguage
{
    sealed record Line(string Japanese, string Korean);
    sealed class View
    {
        public readonly Text Label;
        readonly Line line;
        readonly string display;
        readonly KoreanFont font;
        readonly UguiNovelText? body;
        int nativeLength, translatedLength, nativeCount;
        bool setting;

        public View(Text label, Line line, KoreanFont font, UguiNovelText? body)
        {
            (Label, this.line, this.font, this.body) = (label, line, font, body);
            display = NovelDisplay.Korean(line.Korean);
            nativeCount = body == null ? -1 : body.LengthOfView;
        }

        public int Project(int count)
        {
            if (setting) return count;
            nativeCount = count;
            if (RuntimeLanguage.Korean || count <= 0 || nativeLength <= 0) return count;
            return count >= nativeLength ? translatedLength : (int)((long)count * translatedLength / nativeLength);
        }

        public void Apply()
        {
            string target = RuntimeLanguage.Korean ? display : line.Japanese;
            if (Label.text != target)
            {
                if (Label.text != line.Japanese && Label.text != line.Korean && Label.text != display) return;
                if (body != null && nativeLength == 0)
                {
                    nativeLength = new TextData(line.Korean).Length;
                    translatedLength = new TextData(line.Japanese).Length;
                }
                int count = Project(nativeCount);
                setting = true;
                try
                {
                    Label.text = target;
                    if (body != null) body.LengthOfView = count;
                }
                finally { setting = false; }
            }
            font.Apply(Label);
        }
    }

    static Plugin P => Plugin.Instance;
    static readonly Dictionary<IntPtr, Line> rows = new();
    static readonly Dictionary<IntPtr, Line> history = new();
    static readonly Dictionary<IntPtr, View> labels = new();
    static readonly Dictionary<IntPtr, View> bodies = new();
    static AdvBacklogManager? pendingLog;
    static readonly List<(IntPtr Page, Line?[] Lines)> pendingPages = new();

    public static void BeginScene()
    {
        rows.Clear();
        history.Clear();
        labels.Clear();
        bodies.Clear();
        pendingLog = null;
        pendingPages.Clear();
    }

    public static void BindRow(StringGridRow row, string jp, string ko) =>
        rows[row.Pointer] = new Line(jp, ko);

    static Line? Find(StringGridRow? row) => row == null ? null : rows.GetValueOrDefault(row.Pointer);

    static void Bind(Text? label, Line? line, KoreanFont font, UguiNovelText? body = null)
    {
        if (label == null) return;
        var key = label.Pointer;
        if (line == null || line.Japanese == line.Korean)
        {
            labels.Remove(key);
            bodies.Remove(key);
            font.Apply(label);
            return;
        }
        var view = labels[key] = new View(label, line, font, body);
        if (body != null) bodies[key] = view;
        view.Apply();
    }

    static void Speaker(Text? label, string? native)
    {
        if (label == null) return;
        string original = string.IsNullOrEmpty(native) ? label.text : native;
        var translated = string.IsNullOrEmpty(original) ? null : NovelDisplay.Speaker(original, P.Package?.TranslateName(original));
        Bind(label, translated == null ? null : new Line(original, translated), P.Fonts);
    }

    // Joined pages may contain line breaks or voice links inserted by Utage. Replace
    // only the corresponding text spans in order, leaving those wrappers in place.
    static Line? Page(string rendered, IEnumerable<Line?> parts)
    {
        if (string.IsNullOrEmpty(rendered)) return null;
        int at = 0;
        StringBuilder? result = null;
        foreach (var part in parts)
        {
            if (part == null) continue;
            if (part.Korean == rendered || (rendered.Contains("<ruby=", StringComparison.Ordinal) &&
                NovelDisplay.Korean(part.Korean) == rendered)) return part;
            int start = rendered.IndexOf(part.Korean, at, StringComparison.Ordinal);
            if (start < 0) continue;
            result ??= new StringBuilder();
            result.Append(rendered, at, start - at).Append(part.Japanese);
            at = start + part.Korean.Length;
        }
        return result == null ? null : new Line(result.Append(rendered, at, rendered.Length - at).ToString(), rendered);
    }

    static IEnumerable<Line?> Commands(AdvPage page)
    {
        var commands = page.TextDataList;
        if (commands != null && commands.Count > 0)
            for (int i = 0; i < commands.Count; i++) yield return Find(commands[i]?.RowData);
        else yield return Find(page.CurrentTextDataInPage?.RowData);
    }

    public static void Message(AdvUguiMessageWindow view, AdvMessageWindow data)
    {
        Speaker(view.nameText, data?.NameText);
        var body = view.Text;
        if (body == null) return;
        var page = view.Engine.Page;
        var commands = page == null ? Array.Empty<Line?>() : Commands(page).ToArray();
        var rendered = body.text;
        var manager = view.Engine.BacklogManager;
        if (page != null && !string.IsNullOrEmpty(rendered) &&
            manager != null && !manager.IgnoreLog)
        {
            // Repeated updates to a joined page extend the same log. Skip can
            // advance through several distinct pages before the next LateUpdate.
            pendingLog = manager;
            IntPtr id = page.CurrentData?.Pointer ?? IntPtr.Zero;
            if (pendingPages.Count > 0 && pendingPages[^1].Page == id)
                pendingPages[^1] = (id, commands);
            else pendingPages.Add((id, commands));
        }
        Bind(body, Page(rendered, commands), P.NovelBodyFonts, body);
    }

    static void Remember(AdvBacklog.AdvBacklogDataInPage entry, Line? line)
    {
        if (line == null || history.ContainsKey(entry.Pointer)) return;
        if (entry.LogText == line.Korean) history[entry.Pointer] = line;
        else
        {
            // The native log strips timing tags and may add markup around a voice.
            var clean = new Line(TextData.MakeLogText(line.Japanese), TextData.MakeLogText(line.Korean));
            if (!string.IsNullOrEmpty(clean.Korean) && entry.LogText.Contains(clean.Korean, StringComparison.Ordinal))
                history[entry.Pointer] = clean;
        }
    }

    // Pair commands with the log Utage finished appending in the same frame.
    public static void SyncHistory()
    {
        var manager = pendingLog;
        if (manager is null) return;
        pendingLog = null;
        try
        {
            if (manager == null) return;
            var logs = manager.Backlogs;
            int count = logs.Count;
            if (count == 0 || manager.LastLog is not { } last) return;
            bool reversed = pendingPages.Count > 1 && logs[0].Pointer == last.Pointer;
            for (int offset = 0; offset < Math.Min(count, pendingPages.Count); offset++)
            {
                var log = offset == 0 ? last : logs[reversed ? offset : count - 1 - offset];
                var entries = log.dataList;
                if (entries == null) continue;
                var lines = pendingPages[^(offset + 1)].Lines;
                for (int i = 0; i < Math.Min(entries.Count, lines.Length); i++)
                    Remember(entries[i], lines[i]);
            }
        }
        finally { pendingPages.Clear(); }
    }

    static IEnumerable<Line?> History(AdvBacklog log)
    {
        var entries = log.dataList;
        if (entries == null) yield break;
        for (int i = 0; i < entries.Count; i++) yield return history.GetValueOrDefault(entries[i].Pointer);
    }

    public static void Backlog(AdvUguiBacklog view, AdvBacklog log)
    {
        SyncHistory();
        Speaker(view.characterName, log.MainCharacterNameText);
        if (view.text != null) Bind(view.text, Page(view.text.text, History(log)), P.NovelBodyFonts);
    }

    public static void Choice(AdvUguiSelection view, AdvSelection selection) =>
        Bind(view.text, Find(selection.RowData), P.Fonts);

    public static int Reveal(UguiNovelText text, int count) =>
        bodies.TryGetValue(text.Pointer, out var body) ? body.Project(count) : count;

    public static void Refresh()
    {
        int updated = 0;
        foreach (var (key, view) in labels.ToArray())
        {
            if (view.Label == null) { labels.Remove(key); bodies.Remove(key); continue; }
            try { view.Apply(); updated++; }
            catch (Exception ex) { P.Log.LogWarning("MM_NOVEL_REFRESH_FAILED " + ex.Message); }
        }
        P.Log.LogInfo($"MM_NOVEL_REFRESH korean={RuntimeLanguage.Korean} labels={updated} bodies={bodies.Count} history={history.Count}");
    }
}
