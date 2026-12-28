using System.Collections.Concurrent;
using System.Net.Http;

namespace MonmusuMod.Core;

public static class PackageCache
{
    static readonly ConcurrentDictionary<string, SemaphoreSlim> locks = new(StringComparer.Ordinal);
    public static string StateRoot(string cacheRoot, Uri origin) => new ReleaseSource(origin).StateRoot(cacheRoot);

    public static TranslationPackage LoadPreferred(string bundledRoot, string cacheRoot, Uri origin,
        Action<string> warning, bool includeNovels = true, Action<string>? log = null)
    {
        var source = new ReleaseSource(origin);
        var state = source.StateRoot(cacheRoot);
        CacheMaintenance.Selected(cacheRoot, state, warning);
        string receipt = Path.Combine(state, "bundled.txt");
        string manifest = Path.Combine(bundledRoot, "manifest.json");
        // An absent receipt is a first launch. Never acknowledge a changed bundle
        // until a validated refresh has actually replaced this origin's pointer.
        if (File.Exists(manifest))
        {
            string? seen = null;
            try { if (File.Exists(receipt)) seen = File.ReadAllText(receipt).Trim(); }
            catch (Exception ex) { warning("Bundle receipt unavailable: " + ex.Message); }
            try
            {
                if (seen == null || seen != TranslationPackage.Hash(File.ReadAllBytes(manifest)))
                {
                    var local = TranslationPackage.Load(bundledRoot, includeNovels);
                    log?.Invoke("MM_BUNDLE_SELECTED first_or_changed=" + local.Identity);
                    return local;
                }
            }
            catch (Exception ex) { warning("Bundle comparison failed: " + ex.Message); }
        }
        // An unscoped legacy pointer alone is not evidence of origin.
        bool legacy = !File.Exists(receipt) && !File.Exists(Path.Combine(state, "active.txt")) &&
            !File.Exists(Path.Combine(state, "previous.txt")) && !File.Exists(Path.Combine(state, "retired-active.txt")) &&
            !File.Exists(Path.Combine(state, "retired-previous.txt"));
        foreach (string filename in new[] { "active.txt", "previous.txt" })
        {
            var pointer = Path.Combine(legacy ? cacheRoot : state, filename);
            if (!File.Exists(pointer)) continue;
            try
            {
                var name = File.ReadAllText(pointer).Trim();
                if (!TranslationPackage.IsHash(name)) throw new InvalidDataException("Invalid generation pointer");
                if (legacy && (!source.Mutable || source.Local(cacheRoot, name) == null)) continue;
                var package = TranslationPackage.Load(Path.Combine(cacheRoot, "versions", name), includeNovels);
                if (name != package.Identity) throw new InvalidDataException("Cached manifest identity changed");
                if (legacy) CacheMaintenance.Selected(cacheRoot, cacheRoot, warning);
                return package;
            }
            catch (Exception ex) { warning("Cached package rejected (" + filename + "): " + ex.Message); }
        }
        return TranslationPackage.Load(bundledRoot, includeNovels);
    }
    public static Uri ValidateBase(Uri uri)
    {
        if (!uri.IsAbsoluteUri || uri.Scheme != "https" && !(uri.Scheme == "http" && uri.IsLoopback))
            throw new ArgumentException("CDN base must be HTTPS (HTTP only for local tests)");
        if (!string.IsNullOrEmpty(uri.Query) || !string.IsNullOrEmpty(uri.Fragment)) throw new ArgumentException("CDN base must be a directory URL");
        return new Uri(uri.AbsoluteUri.TrimEnd('/') + "/");
    }
    static Uri Remote(Uri baseUri, string path) => new(baseUri, string.Join("/", path.Split('/').Select(Uri.EscapeDataString)));

    internal static async Task AtomicWrite(string path, byte[] bytes, CancellationToken token)
    {
        Directory.CreateDirectory(Path.GetDirectoryName(path)!);
        string temporary = path + "." + Guid.NewGuid().ToString("N") + ".tmp";
        try
        {
            await File.WriteAllBytesAsync(temporary, bytes, token).ConfigureAwait(false);
            token.ThrowIfCancellationRequested();
            File.Move(temporary, path, true);
        }
        finally { if (File.Exists(temporary)) File.Delete(temporary); }
    }
    static async Task<byte[]?> ValidLocal(string path, string hash, CancellationToken token)
    {
        try
        {
            if (!File.Exists(path)) return null;
            byte[] bytes = await File.ReadAllBytesAsync(path, token).ConfigureAwait(false);
            return TranslationPackage.Hash(bytes) == hash ? bytes : null;
        }
        catch (IOException) { return null; }
    }
    public static async Task<byte[]> ReadFileAsync(FileEntry entry, string selectedRoot, string cacheRoot,
        HttpClient? client, Uri? baseUri, CancellationToken token, Action<string>? log = null, string? bundledRoot = null,
        Func<CancellationToken, Task<Uri?>>? discover = null, bool materialize = true, string? originState = null)
    {
        string local = TranslationPackage.ResolvePath(selectedRoot, entry.Path);
        var bytes = await ValidLocal(local, entry.Sha256, token).ConfigureAwait(false);
        if (bytes != null) { log?.Invoke("MM_CACHE_HIT path=" + entry.Path); return bytes; }
        if (client == null) throw new InvalidDataException("Missing/corrupt local payload: " + entry.Path);
        string blob = Path.Combine(cacheRoot, "objects", entry.Sha256);
        var gate = locks.GetOrAdd(Path.GetFullPath(blob), _ => new SemaphoreSlim(1, 1));
        await gate.WaitAsync(token).ConfigureAwait(false);
        try
        {
            bytes = await ValidLocal(blob, entry.Sha256, token).ConfigureAwait(false);
            bool objectHit = bytes != null;
            if (bytes == null && bundledRoot != null)
                bytes = await ValidLocal(TranslationPackage.ResolvePath(bundledRoot, entry.Path), entry.Sha256, token).ConfigureAwait(false);
            bool downloaded = bytes == null;
            if (bytes == null)
            {
                if (baseUri == null && discover != null) baseUri = await discover(token).ConfigureAwait(false);
                if (baseUri == null || new ReleaseSource(baseUri).Mutable)
                    throw new InvalidDataException("No pinned source for this generation: " + entry.Path);
                log?.Invoke("MM_CDN_REQUEST path=" + entry.Path);
                bytes = await CdnRequest.ReadAsync(client, Remote(ValidateBase(baseUri), entry.Path), originState ?? StateRoot(cacheRoot, baseUri), token).ConfigureAwait(false);
                if (TranslationPackage.Hash(bytes) != entry.Sha256) throw new InvalidDataException("CDN checksum mismatch: " + entry.Path);
            }
            else log?.Invoke("MM_CACHE_REUSE path=" + entry.Path);
            token.ThrowIfCancellationRequested();
            // Session-only payloads can be large. A verified object or bundled file
            // already suffices. Only the common package needs physical version files.
            if (!objectHit && (downloaded || materialize)) await AtomicWrite(blob, bytes, token).ConfigureAwait(false);
            if (materialize) await AtomicWrite(local, bytes, token).ConfigureAwait(false);
            return bytes;
        }
        finally { gate.Release(); }
    }
    // Common files commit a generation. Each scene is independently validated on entry.
    public static async Task<TranslationPackage> RefreshAsync(HttpClient client, Uri baseUri, string cacheRoot,
        CancellationToken token, Action<string>? log = null, string? bundledRoot = null, TranslationPackage? current = null)
    {
        var source = new ReleaseSource(baseUri);
        string state = source.StateRoot(cacheRoot);
        baseUri = await source.ResolveAsync(client, cacheRoot, token, log).ConfigureAwait(false);
        log?.Invoke("MM_CDN_REQUEST path=manifest.json");
        byte[] bytes = await CdnRequest.ReadAsync(client, new Uri(baseUri, "manifest.json"), state, token).ConfigureAwait(false);
        string version = TranslationPackage.Hash(bytes);
        // The manifest is byte-identical to the validated in-memory selection.
        // Do not advertise a cache folder we did not materialize.
        if (current != null && current.Identity == version && current.RootDirectory == bundledRoot)
        {
            token.ThrowIfCancellationRequested();
            await source.SaveAsync(cacheRoot, version, baseUri, token).ConfigureAwait(false);
            Directory.CreateDirectory(state);
            File.Delete(Path.Combine(state, "previous.txt"));
            File.Delete(Path.Combine(state, "active.txt"));
            await AtomicWrite(Path.Combine(state, "bundled.txt"), System.Text.Encoding.ASCII.GetBytes(version), token).ConfigureAwait(false);
            log?.Invoke("MM_CDN_BUNDLE_MATCH package=" + version);
            return current;
        }
        var manifest = TranslationPackage.ReadManifest(bytes);
        if (current?.Manifest.UsingV2 == true && !manifest.UsingV2)
            throw new InvalidDataException("Remote manifest lacks the installed artwork edition. 이미지 v2 미제공으로 현재 판 유지");
        string folder = Path.Combine(cacheRoot, "versions", version);
        TranslationPackage package;
        if (current?.Identity == version && current.RootDirectory == folder) package = current;
        else
        {
            await Task.WhenAll(manifest.StartupFiles.Select(entry => ReadFileAsync(entry, folder, cacheRoot, client, baseUri, token, log, bundledRoot, originState: state))).ConfigureAwait(false);
            await AtomicWrite(Path.Combine(folder, "manifest.json"), bytes, token).ConfigureAwait(false);
            package = TranslationPackage.Load(folder, includeNovels: false);
        }
        token.ThrowIfCancellationRequested();
        await source.SaveAsync(cacheRoot, version, baseUri, token).ConfigureAwait(false);
        if (current != null && current.Identity != version && current.RootDirectory == Path.Combine(cacheRoot, "versions", current.Identity))
            await AtomicWrite(Path.Combine(state, "previous.txt"), System.Text.Encoding.UTF8.GetBytes(current.Identity), token).ConfigureAwait(false);
        else if (current != null && current.RootDirectory == bundledRoot)
        {
            // A previous generation from before the reinstall cannot displace
            // the new bundle if the freshly published active cache later breaks.
            string previous = Path.Combine(state, "previous.txt");
            if (File.Exists(previous)) File.Delete(previous);
        }
        await AtomicWrite(Path.Combine(state, "active.txt"), System.Text.Encoding.UTF8.GetBytes(version), token).ConfigureAwait(false);
        if (current != null && current.RootDirectory == bundledRoot)
            await AtomicWrite(Path.Combine(state, "bundled.txt"), System.Text.Encoding.ASCII.GetBytes(current.Identity), token).ConfigureAwait(false);
        return package;
    }
}
