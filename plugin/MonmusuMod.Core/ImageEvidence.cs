using System.Text.Json;
using System.Text.Json.Serialization;

namespace MonmusuMod.Core;

public enum ImageDecision { Missing, Context, Mismatch, Pending, Unsupported, Ambiguous, Accepted }
public readonly record struct ImageRegion(int X, int Y, int W, int H, int OffsetX, int OffsetY, int Rotation)
{
    public static ImageRegion Full(int w, int h) => new(0, 0, w, h, 0, 0, 0);
    public bool Fits(int tw, int th, int cw, int ch) =>
        X >= 0 && Y >= 0 && W > 0 && H > 0 && X <= tw - W && Y <= th - H &&
        OffsetX >= 0 && OffsetY >= 0 && Rotation is >= 0 and <= 4 &&
        OffsetX <= cw - (Rotation == 4 ? H : W) && OffsetY <= ch - (Rotation == 4 ? W : H);
    public bool Compatible(int[] area, bool relocated) =>
        (relocated || (X == area[0] && Y == area[1])) &&
        W == area[2] && H == area[3] && OffsetX == area[4] && OffsetY == area[5] && Rotation == area[6];
}

public sealed partial class ImageCatalog
{
    // A family match alone is never sufficient. Only an explicit, unambiguous
    // reviewed pin may skip the readback on a previously unseen Common atlas.
    public static bool Common(string name)
    {
        if (!name.StartsWith("sactx-", StringComparison.Ordinal) || name.Length < 22) return false;
        int mark = name.Length - 16;
        if (!name.AsSpan(mark, 8).SequenceEqual("-Common-")) return false;
        foreach (var c in name.AsSpan(mark + 8)) if (!Uri.IsHexDigit(c)) return false;
        return true;
    }

    public static bool CheckWhole(string texture) => !texture.StartsWith("sactx-", StringComparison.Ordinal);

    public static bool Pinned(string name)
    {
        if (CheckWhole(name) || name.Length < 22 || name[^9] != '-') return false;
        var stem = name[..^9];
        if (!stem.EndsWith("-Battle", StringComparison.Ordinal) &&
            !stem.EndsWith("-BattleResult", StringComparison.Ordinal) &&
            !stem.EndsWith("-Event", StringComparison.Ordinal)) return false;
        foreach (char c in name.AsSpan(name.Length - 8)) if (!Uri.IsHexDigit(c)) return false;
        return true;
    }

    static void ValidateSources(ImageEntry entry)
    {
        if (entry.SourceRgba != null) throw new InvalidDataException("Legacy sample on v2 entry " + entry.Id);
        foreach (var s in entry.SourceTextures)
        {
            if (string.IsNullOrWhiteSpace(s.Evidence)) throw new InvalidDataException("Missing evidence " + entry.Id);
            if (s.Evidence.StartsWith("battle:", StringComparison.Ordinal) &&
                (entry.Kind != "sprite" || !Battle(s.Name) && !(RangePointer(entry.Name) &&
                    entry.Name == s.Name && entry.Width == 80 && entry.Height == 36 &&
                    s.Width == 80 && s.Height == 36 && s.Region != null && s.Region.SequenceEqual(new[] {0, 0, 80, 36, 0, 0, 0}))))
                throw new InvalidDataException("Invalid battle source " + entry.Id);
            if (s.Region is not { Length: 7 } a || s.Digests is not { Length: > 0 } ||
                s.Digests.Any(d => !IsHash(d))) throw new InvalidDataException("Invalid image evidence " + entry.Id);
            var region = new ImageRegion(a[0],a[1],a[2],a[3],a[4],a[5],a[6]);
            if (!region.Fits(s.Width, s.Height, entry.Width, entry.Height) ||
                (entry.Kind == "texture" && (entry.Width != s.Width || entry.Height != s.Height ||
                 region != ImageRegion.Full(s.Width, s.Height))))
                throw new InvalidDataException("Invalid image region " + entry.Id);
        }
    }

    public static bool RangePointer(string name) => name is "Btl_RangeTarget" or "Btl_EnemyRangeTarget";

    public static bool Battle(string name) => Pinned(name) &&
        (name.Contains("-Battle-", StringComparison.Ordinal) || name.Contains("-BattleResult-", StringComparison.Ordinal));

    [JsonPropertyName("common_policy")]
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public JsonElement? CommonPolicy { get; set; }

    readonly Dictionary<string, ImageEntry> fixedCommon = new(StringComparer.Ordinal);
    public int FixedCommonCount => fixedCommon.Count;

    // Parse separately so a malformed optional policy can't disable the strict catalog.
    void IndexCommon()
    {
        fixedCommon.Clear();
        if (!IsV2 || CommonPolicy is not { ValueKind: JsonValueKind.Object } policy) return;
        try
        {
            if (policy.GetProperty("schema").GetString() != "common-fixed-v1") return;
            foreach (var pair in policy.GetProperty("fixed").EnumerateObject())
            {
                var pin = pair.Value;
                var width = pin.GetProperty("width").GetInt32();
                var height = pin.GetProperty("height").GetInt32();
                if (!index.TryGetValue(("sprite", pair.Name, width, height), out var bucket)) continue;
                var id = pin.GetProperty("id").GetString();
                var chosen = bucket.Find(e => e.Id == id);
                if (chosen == null || chosen.ReviewId != pin.GetProperty("review").GetString() ||
                    chosen.Sha256 != pin.GetProperty("png").GetString()) continue;
                var shape = pin.GetProperty("shape").EnumerateArray().Select(v => v.GetInt32()).ToArray();
                var paths = pin.GetProperty("context").EnumerateArray().Select(v => v.GetString()).ToArray();
                if (shape.Length != 5 || bucket.Any(e => e.Sha256 != chosen.Sha256 ||
                    !e.ContextSuffixes.SequenceEqual(paths) || e.SourceTextures.Any(s =>
                    !Common(s.Name) || s.Region == null || !s.Region.Skip(2).SequenceEqual(shape)))) continue;
                if (!fixedCommon.TryAdd(pair.Name, chosen)) { fixedCommon.Clear(); return; }
            }
        }
        catch (Exception ex) when (ex is InvalidOperationException or KeyNotFoundException or FormatException)
        {
            fixedCommon.Clear();
        }
    }

    public ImageDecision Choose(string kind, string name, int w, int h, string context,
        string textureName, int tw, int th, ImageRegion region, string? digest, out ImageEntry? selected,
        string? activeVersion = null, BattleBundleProof? proof = null)
    {
        selected = null;
        if (!IsV2) return ImageDecision.Unsupported;
        if (indexed != Entries.Count) BuildIndex();
        if (!index.TryGetValue((kind, name, w, h), out var bucket)) return ImageDecision.Missing;
        bool common = kind == "sprite" && Common(textureName);
        bool known = common && bucket.Any(e => e.SourceTextures.Any(s => s.Name == textureName));
        if (common && !known && digest == null && fixedCommon.TryGetValue(name, out var pin) &&
            pin.Width == w && pin.Height == h && region.Fits(tw, th, w, h) &&
            region.Compatible(pin.SourceTextures[0].Region!, true) &&
            (pin.ContextSuffixes.Length == 0 || pin.ContextSuffixes.Any(s =>
                context == s || context.EndsWith("/" + s, StringComparison.Ordinal))))
        {
            selected = pin;
            return ImageDecision.Accepted;
        }
        bool path = false, pending = false;
        ImageEntry? match = null;
        foreach (var entry in bucket)
        {
            if (entry.ContextSuffixes.Length > 0 && !entry.ContextSuffixes.Any(s =>
                context == s || context.EndsWith("/" + s, StringComparison.Ordinal))) continue;
            path = true;
            foreach (var source in entry.SourceTextures)
            {
                bool moved = common && !known && Common(source.Name);
                if (!moved && (source.Name != textureName || source.Width != tw || source.Height != th)) continue;
                if (source.Region is not { } area || !region.Fits(tw, th, w, h) || !region.Compatible(area, moved))
                    continue;
                // The combat atlases and map pointers are bound offline to their exact revision
                // and packed geometry. Never initiate a GPU read during combat.
                if (digest == null)
                {
                    if (source.Evidence!.StartsWith("battle:", StringComparison.Ordinal))
                    {
                        if (string.IsNullOrEmpty(activeVersion)) continue;
                        if (activeVersion == AssetVersion)
                        {
                            if (!source.Evidence.StartsWith("battle:" + activeVersion + ":", StringComparison.Ordinal)) continue;
                        }
                        else if (proof?.Allows(activeVersion, source) != true) continue;
                    }
                    else { pending = true; continue; }
                }
                else if (!source.Digests!.Contains(digest, StringComparer.Ordinal)) continue;
                if (match != null && match.Sha256 != entry.Sha256) return ImageDecision.Ambiguous;
                match = entry;
                break;
            }
        }
        if (pending) return ImageDecision.Pending;
        if (match == null) return path ? ImageDecision.Mismatch : ImageDecision.Context;
        selected = match;
        return ImageDecision.Accepted;
    }
}
