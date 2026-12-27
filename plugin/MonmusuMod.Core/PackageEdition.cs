namespace MonmusuMod.Core;

// One immutable selection per game process. The background task publishes only a
// disk pointer for a later launch. It never swaps the package used by live hooks.
public sealed class PackageEdition
{
    readonly string bundled;
    readonly string cache;
    readonly HttpClient? client;
    readonly ReleaseSource? source;
    readonly Uri? pinned;
    readonly Action<string> log;
    readonly Dictionary<string, string> payloads;
    public TranslationPackage Package { get; }
    public bool RemoteEnabled => source != null;
    public Task<string?> Next { get; }

    public static HttpClient CreateClient() => new(new HttpClientHandler
    {
        AutomaticDecompression = System.Net.DecompressionMethods.GZip | System.Net.DecompressionMethods.Deflate |
            System.Net.DecompressionMethods.Brotli
    }) { Timeout = TimeSpan.FromSeconds(45) };

    public PackageEdition(string bundled, string cache, HttpClient? client, Uri? remote,
        Action<string> log, Action<string> warning, Action? updateNeeded = null)
    {
        this.bundled = bundled;
        this.cache = cache;
        this.log = log;
        if (remote != null)
        {
            try { source = new ReleaseSource(remote); }
            catch (ArgumentException ex) { warning("MM_CDN_DISABLED; invalid origin: " + ex.Message); }
        }
        if (remote != null && source != null)
        {
            this.client = client ?? throw new ArgumentNullException(nameof(client));
            try { Package = PackageCache.LoadPreferred(bundled, cache, remote, warning, false, log); }
            catch (Exception ex)
            {
                // With no local copy to run there is no usable generation for any hook.
                // Only this recovery path can block on the network.
                warning("MM_LOCAL_FAILED; attempting CDN recovery: " + ex.Message);
                using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(30));
                var token = deadline.Token;
                Package = Task.Run(() => PackageCache.RefreshAsync(client, remote, cache, token, log, bundled), token)
                    .WaitAsync(token).GetAwaiter().GetResult();
                log("MM_CDN_RECOVERED package=" + Package.Identity);
                Next = Task.FromResult<string?>(Package.Identity);
            }
            pinned = source.Local(cache, Package.Identity);
            Next ??= Task.Run(async () =>
            {
                try
                {
                    using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(60));
                    var next = await PackageCache.RefreshAsync(client, remote, cache, deadline.Token, log, bundled, Package)
                        .ConfigureAwait(false);
                    log($"MM_CDN_STAGED package={next.Identity} for_next_launch={next.Identity != Package.Identity}");
                    return next.Identity;
                }
                catch (Exception ex)
                {
                    if (ex is UnsupportedSchemaException)
                    {
                        warning("MM_UPDATE_REQUIRED " + ex.Message);
                        updateNeeded?.Invoke();
                    }
                    warning("MM_CDN_FAILED; keeping validated local package: " + ex.Message);
                    return null;
                }
            });
        }
        else
        {
            Package = TranslationPackage.Load(bundled, false);
            Next = Task.FromResult<string?>(null);
        }
        payloads = Package.Manifest.Scenarios.Concat(Package.Manifest.ImageFiles).ToDictionary(e => e.Path, e => e.Sha256);
        if (Package.Images != null) Package.Images.PayloadReader = ReadAsync;
    }

    // A legacy cache or bundle has no revision receipt. Local/object hits still work.
    // A new pin is usable only if the background manifest matches this exact selection.
    async Task<Uri?> DiscoverAsync(CancellationToken token)
        => await Next.WaitAsync(token).ConfigureAwait(false) == Package.Identity ? source?.Local(cache, Package.Identity) : null;

    public Task<byte[]> ReadAsync(FileEntry entry, CancellationToken token)
    {
        if (!payloads.TryGetValue(entry.Path, out var hash) || entry.Sha256 != hash)
            throw new InvalidDataException("Payload outside selected generation");
        return PackageCache.ReadFileAsync(entry, Package.RootDirectory, cache, client, pinned, token, log, bundled,
            DiscoverAsync, materialize: false, originState: source?.StateRoot(cache));
    }
}
