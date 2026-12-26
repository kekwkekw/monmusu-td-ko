using System.Text.RegularExpressions;

namespace MonmusuMod.Core;

// Work on the renderer's Korean copy only. The Japanese key and the tagged
// Korean master value are both needed when the game recycles a control.
public sealed record DecorativeCaption(string Text, string Plain)
{
    static readonly Regex Position = new(
        @"</?(?:cspace|scale|voffset|indent|line-indent|pos)(?:=[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:em|px|%)?)?>",
        RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);
    static readonly Regex Paint = new(@"</?(?:b|i|u|s|color(?:=[^<>]+)?)>|<#[\da-f]{6,8}>",
        RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);
    // Short Korean captions can have an acronym (EX 스킬) or a connector
    // between two words (육성&상세). Reject markup and format strings as a whole.
    static readonly Regex Words = new(@"\A(?:[A-Z]{1,3} )?[가-힣]+(?:[ &·/][가-힣]+)*\z");

    public static DecorativeCaption? Parse(string ko)
    {
        if (ko.Length > 512 || ko.Contains('\n') || ko.Contains('\r')) return null;
        string text = ko.Contains('<') ? Position.Replace(ko, "") : ko;
        string plain = text.Contains('<') ? Paint.Replace(text, "") : text;
        // Leave tables, inline sizes, icons, variables, counters and mixed
        // numeric labels to the game. Never strip their positioning in isolation.
        if (plain.Length is < 2 or > 12 || !Words.IsMatch(plain) ||
            plain.Count(c => c is >= '가' and <= '힣') < 2) return null;
        return new(text, plain);
    }

    public readonly record struct Glyph(float Advance, float Left, float Right);
    public readonly record struct Metrics(float Advance, float MinGap, int Spaces, int Letters)
    {
        // TMP characterSpacing uses hundredths of em. Leave room for both
        // outline edges, with another pixel of clearance on small labels.
        public (float Tracking, float Size) Fit(float width, float size, float native, bool auto)
        {
            if (size <= 0 || width <= 0) return (native, size);
            float target = Math.Clamp(19f - MinGap * 100, Letters == 2 ? 16f : 10f, 20f);
            if (size <= 19 && Letters == 2) target = Math.Max(target, 20);
            target = Math.Max(native, target);
            int gaps = Letters + Spaces - 1;
            float room = width / size - .24f - Advance;
            if (room >= .06f * gaps) return (Math.Min(target, 100 * room / gaps), size);
            // Fixed-size buttons sometimes depend on compressed JP text.
            // Protect the outline even here. Native auto-sized labels already
            // have their own size bounds. Do not turn vertical labels horizontal.
            if (auto) return (8, size);
            float fit = width / (Advance + .24f + .06f * gaps);
            return fit >= size * .75f ? (6, fit) : (native, size);
        }
    }

    public Metrics Measure(Func<char, Glyph> glyph)
    {
        float advance = 0, minGap = 1;
        int spaces = 0;
        Glyph? last = null;
        foreach (char ch in Plain)
        {
            if (ch == ' ') { advance += .265f; spaces++; last = null; continue; }
            var current = glyph(ch);
            advance += current.Advance;
            if (last is { } prev) minGap = Math.Min(minGap, prev.Right + current.Left);
            last = current;
        }
        return new(advance, minGap, spaces, Plain.Length - spaces);
    }
}
