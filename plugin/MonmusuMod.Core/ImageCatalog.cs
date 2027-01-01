using System.Buffers.Binary;
using System.Text.Json.Serialization;

namespace MonmusuMod.Core;

// Adapted from the Korean gctrans image catalog and cache. See docs/IMAGE_PIPELINE_KO.md.
// Authoring provenance identifies original records; runtime selectors use observed
// component context and source texture identity as well as the sprite name/size.
public sealed partial class ImageCatalog
{
    [JsonPropertyName("schema")] public string Schema { get; set; } = "";
    [JsonPropertyName("asset_version")] public string? AssetVersion { get; set; }
    [JsonPropertyName("release_id")] public string? ReleaseId { get; set; }
    [JsonIgnore] public bool IsV2 => Schema == "monmusu-images-v2";
    [JsonPropertyName("entries")] public List<ImageEntry> Entries { get; set; } = new();
    readonly Dictionary<(string Kind, string Name, int Width, int Height), List<ImageEntry>> index = new();
    int indexed = -1;
    void BuildIndex()
    {
        index.Clear();
        foreach (var e in Entries)
        {
            var key = (e.Kind, e.Name, e.Width, e.Height);
            if (!index.TryGetValue(key, out var bucket)) index[key] = bucket = new();
            bucket.Add(e);
        }
        indexed = Entries.Count;
        IndexCommon();
    }
    public static ImageCatalog Parse(byte[] json, bool localPreview = false)
    {
        var catalog = TranslationPackage.Parse<ImageCatalog>(json);
        bool release = catalog.IsV2 && catalog.ReleaseId != null && IsHash(catalog.ReleaseId);
        if (catalog.Schema != "monmusu-images-v1" && !catalog.IsV2)
            throw new UnsupportedSchemaException("image", catalog.Schema);
        if (catalog.IsV2 && !localPreview && !release)
            throw new InvalidDataException("Unknown or local-only image catalog");
        if (catalog.IsV2 && string.IsNullOrWhiteSpace(catalog.AssetVersion))
            throw new InvalidDataException("Missing image source version");
        var ids = new HashSet<string>(StringComparer.Ordinal);
        foreach (var entry in catalog.Entries)
        {
            bool preview = (localPreview || release) && entry.ReviewStatus == "local_visual_review_passed";
            if (!ids.Add(entry.Id) || string.IsNullOrWhiteSpace(entry.Id) || entry.Kind != "sprite" && entry.Kind != "texture" ||
                string.IsNullOrWhiteSpace(entry.Name) || entry.Width <= 0 || entry.Height <= 0 || entry.Bytes < 33 ||
                !IsHash(entry.Sha256) || entry.File != "images/" + entry.Sha256 + ".png" ||
                !preview && entry.ReviewStatus != "reviewed" || string.IsNullOrWhiteSpace(entry.ReviewId) ||
                release && (string.IsNullOrEmpty(entry.Jp) || string.IsNullOrEmpty(entry.Ko)) ||
                !preview && (string.IsNullOrWhiteSpace(entry.Jp) || string.IsNullOrWhiteSpace(entry.Ko) || entry.ContextSuffixes.Length == 0) ||
                entry.SourceIds.Length == 0 || entry.SourceRgba != null && (entry.Kind != "texture" || entry.SourceRgba.Length != 32 * 16 * 4) ||
                entry.ContextSuffixes.Any(s => string.IsNullOrWhiteSpace(s) || s.StartsWith('/') || s.Contains('\\')) ||
                entry.SourceTextures.Length == 0 || entry.SourceTextures.Any(s => string.IsNullOrEmpty(s.Name) || s.Width <= 0 || s.Height <= 0))
                throw new InvalidDataException("Invalid/unreviewed image: " + entry.Id);
            if (catalog.IsV2) ValidateSources(entry);
        }
        catalog.BuildIndex();
        return catalog;
    }
    static bool IsHash(string value) => value.Length == 64 && value.All(c => c is >= '0' and <= '9' or >= 'a' and <= 'f');

    public bool Contains(string kind, string name, int width, int height)
    {
        if (indexed != Entries.Count) BuildIndex();
        return index.ContainsKey((kind, name, width, height));
    }

    public ImageEntry? Match(string kind, string name, int width, int height, string context, string textureName, int textureWidth, int textureHeight)
    {
        if (IsV2) return null; // v2 is resolved only with the full observation.
        if (indexed != Entries.Count) BuildIndex();
        if (!index.TryGetValue((kind, name, width, height), out var bucket)) return null;
        ImageEntry? match = null;
        if (Schema == "monmusu-images-v1" && (kind != "sprite" ||
            !Common(textureName) && !Pinned(textureName))) return null;
        foreach (var entry in bucket)
        {
            if (entry.ContextSuffixes.Length != 0 && !entry.ContextSuffixes.Any(s => context == s || context.EndsWith("/" + s, StringComparison.Ordinal)) ||
                !entry.SourceTextures.Any(s => s.Name == textureName && s.Width == textureWidth && s.Height == textureHeight)) continue;
            if (entry.SourceRgba != null) continue;
            if (match != null) return null; // Ambiguous contexts must not select arbitrarily.
            match = entry;
        }
        return match;
    }

}

public sealed class ImageEntry
{
    [JsonPropertyName("id")] public string Id { get; set; } = "";
    [JsonPropertyName("kind")] public string Kind { get; set; } = "";
    [JsonPropertyName("name")] public string Name { get; set; } = "";
    [JsonPropertyName("width")] public int Width { get; set; }
    [JsonPropertyName("height")] public int Height { get; set; }
    [JsonPropertyName("file")] public string File { get; set; } = "";
    [JsonPropertyName("sha256")] public string Sha256 { get; set; } = "";
    [JsonPropertyName("bytes")] public long Bytes { get; set; }
    [JsonPropertyName("source_ids")] public string[] SourceIds { get; set; } = Array.Empty<string>();
    [JsonPropertyName("source_rgba")] public byte[]? SourceRgba { get; set; }
    [JsonPropertyName("context_suffixes")] public string[] ContextSuffixes { get; set; } = Array.Empty<string>();
    [JsonPropertyName("source_textures")] public ImageTextureIdentity[] SourceTextures { get; set; } = Array.Empty<ImageTextureIdentity>();
    [JsonPropertyName("jp")] public string Jp { get; set; } = "";
    [JsonPropertyName("ko")] public string Ko { get; set; } = "";
    [JsonPropertyName("review_status")] public string ReviewStatus { get; set; } = "";
    [JsonPropertyName("review_id")] public string ReviewId { get; set; } = "";
    public bool Matches(byte[] bytes) => bytes.LongLength == Bytes && bytes.Length >= 33 &&
        bytes.AsSpan(0, 8).SequenceEqual(new byte[] { 137, 80, 78, 71, 13, 10, 26, 10 }) &&
        bytes.AsSpan(12, 4).SequenceEqual(new byte[] { 73, 72, 68, 82 }) &&
        BinaryPrimitives.ReadInt32BigEndian(bytes.AsSpan(16, 4)) == Width &&
        BinaryPrimitives.ReadInt32BigEndian(bytes.AsSpan(20, 4)) == Height && TranslationPackage.Hash(bytes) == Sha256;
}

public sealed class ImageTextureIdentity
{
    [JsonPropertyName("name")] public string Name { get; set; } = "";
    [JsonPropertyName("width")] public int Width { get; set; }
    [JsonPropertyName("height")] public int Height { get; set; }
    [JsonPropertyName("region")] public int[]? Region { get; set; }
    [JsonPropertyName("rgba_sha256")] public string[]? Digests { get; set; }
    [JsonPropertyName("evidence")] public string? Evidence { get; set; }
}

public sealed class ImagePackage
{
    public ImageCatalog Catalog { get; }
    readonly string root;
    readonly Dictionary<string, FileEntry> descriptors;
    public Func<FileEntry, CancellationToken, Task<byte[]>>? PayloadReader { get; set; }
    public ImagePackage(string root, ImageCatalog catalog, IReadOnlyList<FileEntry> files)
    {
        this.root = root; Catalog = catalog;
        var expected = catalog.Entries.GroupBy(e => e.File).ToDictionary(g => g.Key, g => g.First().Sha256, StringComparer.Ordinal);
        if (files.Count != expected.Count || files.Any(f => !expected.TryGetValue(f.Path, out var hash) || hash != f.Sha256))
            throw new InvalidDataException("Image payload manifest mismatch");
        descriptors = files.ToDictionary(f => f.Path, StringComparer.Ordinal);
    }
    public async Task<byte[]> ReadAsync(ImageEntry entry, CancellationToken token)
    {
        var reader = PayloadReader;
        byte[] bytes = reader != null
            ? await reader(descriptors[entry.File], token).ConfigureAwait(false)
            : await File.ReadAllBytesAsync(TranslationPackage.ResolvePath(root, entry.File), token).ConfigureAwait(false);
        if (!entry.Matches(bytes)) throw new InvalidDataException("Image content mismatch: " + entry.Id);
        return bytes;
    }
    public byte[] Read(ImageEntry entry)
    {
        byte[] bytes = File.ReadAllBytes(TranslationPackage.ResolvePath(root, entry.File));
        if (!entry.Matches(bytes)) throw new InvalidDataException("Image content mismatch: " + entry.Id);
        return bytes;
    }
}
