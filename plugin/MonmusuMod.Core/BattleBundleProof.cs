using System.Security.Cryptography;

namespace MonmusuMod.Core;

// Paths are stable logical keys, not Unity content hashes. Only the game's
// current file list may supply the hash half of a cache key.
public sealed class BattleBundleProof
{
    public const string Battle = "654ec5cde320326ad7e483862035d53e.bytes";
    public const string Result = "2064436ebc49d95f9dc598f9a26899cf.bytes";
    public const string Range = "cd9eb678c8f230ff37a7388b6482c344.bytes";
    public readonly record struct Bundle(string Path, string Hash, long Size);
    readonly HashSet<ImageTextureIdentity> allowed = new();
    readonly string version;
    public int Count => allowed.Count;
    public int Expected { get; private set; }
    public bool Retryable { get; private set; }
    BattleBundleProof(string version) => this.version = version;

    internal bool Allows(string? active, ImageTextureIdentity source) => version == active && allowed.Contains(source);

    static byte[] Digest(string path, long? expected = null)
    {
        using var stream = File.OpenRead(path);
        if (expected.HasValue && expected.Value != stream.Length) throw new InvalidDataException("size mismatch");
        using var sha = SHA256.Create();
        return sha.ComputeHash(stream);
    }

    static string Builtin(string data)
    {
        string path = Path.Combine(data, "sharedassets1.assets");
        byte[] digest = Digest(path);
        if (File.Exists(path + ".resS"))
            digest = SHA256.HashData(digest.Concat(Digest(path + ".resS")).ToArray());
        return Convert.ToHexString(digest).ToLowerInvariant();
    }

    static string Remote(string data, Bundle item)
    {
        if (item.Hash is not { Length: 32 } || !item.Hash.All(Uri.IsHexDigit) || item.Size <= 0)
            throw new InvalidDataException("invalid bundle metadata");
        string key = item.Hash + item.Path[..32];
        var path = Path.Combine(data, "Caches", key, item.Hash, "__data");
        return Convert.ToHexString(Digest(path, item.Size)).ToLowerInvariant();
    }

    public static BattleBundleProof Verify(string data, string active, ImageCatalog catalog,
        IReadOnlyList<Bundle> files, Action<string> log)
    {
        var proof = new BattleBundleProof(active);
        if (string.IsNullOrWhiteSpace(active) || string.IsNullOrWhiteSpace(catalog.AssetVersion)) return proof;
        var hashes = new Dictionary<string, string>();
        foreach (var key in new[] { Battle, Result, Range, "builtin" })
        {
            try
            {
                hashes[key] = key == "builtin" ? Builtin(data) : Remote(data, files.Single(b => b.Path == key));
            }
            catch (Exception error)
            {
                // A missing key will change the loader snapshot when it arrives.
                // Only transient file access needs another attempt with the same keys.
                if (error is IOException or UnauthorizedAccessException) proof.Retryable = true;
                log($"MM_BATTLE_SOURCE unavailable={key} reason={error.GetType().Name}");
            }
        }
        foreach (var entry in catalog.Entries)
        {
            if (entry.Kind != "sprite" || entry.SourceTextures.Length != 1) continue;
            var source = entry.SourceTextures[0];
            string evidence = source.Evidence ?? "";
            if (!evidence.StartsWith("battle:", StringComparison.Ordinal)) continue;
            proof.Expected++;
            if (entry.SourceIds.Length != 1) continue;
            var parts = evidence.Split(':');
            if (parts.Length != 4 || parts[1] != catalog.AssetVersion || !long.TryParse(parts[3], out _)) continue;
            string origin = entry.SourceIds[0];
            string key = ImageCatalog.RangePointer(entry.Name) ? Range :
                source.Name.Contains("-BattleResult-", StringComparison.Ordinal) ? Result :
                origin.Contains('_') ? Battle : "builtin";
            if (!hashes.TryGetValue(key, out string? sha) || sha != parts[2] ||
                !origin.StartsWith(sha + ":", StringComparison.Ordinal)) continue;
            string id = origin[(sha.Length + 1)..];
            if (id[(id.LastIndexOf('_') + 1)..] != parts[3]) continue;
            proof.allowed.Add(source);
        }
        return proof;
    }
}
