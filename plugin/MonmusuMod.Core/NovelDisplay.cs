using System.Text.Json;
using System.Text.RegularExpressions;

namespace MonmusuMod.Core;

// Screen-only translations. Do not replace character IDs, original rows, or voice commands.
public static class NovelDisplay
{
    static Dictionary<string,string> Load(string name)
    {
        using var data = typeof(NovelDisplay).Assembly.GetManifestResourceStream("MonmusuMod.Core." + name + ".json");
        return JsonSerializer.Deserialize<Dictionary<string,string>>(data!)!;
    }
    static readonly Dictionary<string,string> Speakers = Load("NovelSpeakers");
    static readonly Dictionary<string,string> Readings = Load("NovelReadings");
    static readonly Regex Ruby = new(@"<ruby=([^<>]+)>([^<>]+)</ruby>", RegexOptions.CultureInvariant);

    public static string? Speaker(string jp, string? approved) => approved ?? Speakers.GetValueOrDefault(jp);

    public static string Korean(string text)
    {
        if (!text.Contains("<ruby=", StringComparison.Ordinal)) return text;
        // A timed number pun spans two commands, so its opening tag has no closing tag on this row.
        text = text.Replace("<ruby=シコシコイクイクドピュドピュ>４５４５１９１９<interval=0.8>１",
            "<ruby=시코시코이쿠이쿠도퓻도퓻>４５４５１９１９<interval=0.8>１", StringComparison.Ordinal);
        return Ruby.Replace(text, m => Readings.GetValueOrDefault(m.Value, m.Value));
    }
}
