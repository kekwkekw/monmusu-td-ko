using System.Text;
using System.Text.Json;

namespace MonmusuMod.Core;

// The configured raw URL supplies the origin, repository and directory. Persist only
// the resolved revision, never a redirect URL supplied by a remote or a cache file.
internal sealed class ReleaseSource
{
    readonly Uri origin;
    readonly string? repository;
    readonly string? revision;
    readonly string? directory;
    public bool Mutable => revision != null && !IsCommit(revision);

    public ReleaseSource(Uri uri)
    {
        origin = PackageCache.ValidateBase(uri);
        if (origin.Host != "raw.githubusercontent.com") return;
        var parts = origin.AbsolutePath.Trim('/').Split('/');
        if (parts.Length < 3 || parts.Any(string.IsNullOrEmpty))
            throw new ArgumentException("Invalid GitHub repository URL");
        repository = parts[0] + "/" + parts[1];
        int index = parts.Length >= 5 && parts[2] == "refs" && parts[3] is "heads" or "tags" ? 4 : 2;
        revision = parts[index];
        directory = string.Join("/", parts.Skip(index + 1));
    }

    static bool IsCommit(string? value) => value?.Length == 40 && value.All(Uri.IsHexDigit);
    Uri Pinned(string commit) => new(origin, $"/{repository}/{commit}/{directory}".TrimEnd('/') + "/");
    public string StateRoot(string cache)
    {
        string key = TranslationPackage.Hash(Encoding.UTF8.GetBytes(origin.AbsoluteUri));
        return Path.Combine(cache, "pins", key);
    }

    string PinPath(string cache, string version) => Path.Combine(StateRoot(cache), version + ".txt");

    public Uri? Local(string cache, string version)
    {
        if (!Mutable) return origin;
        string path = PinPath(cache, version);
        try
        {
            if (!File.Exists(path)) return null;
            string pin = File.ReadAllText(path).Trim();
            return IsCommit(pin) ? Pinned(pin) : null;
        }
        catch (IOException) { return null; }
        catch (UnauthorizedAccessException) { return null; }
    }

    public async Task<Uri> ResolveAsync(HttpClient client, string cache, CancellationToken token, Action<string>? log)
    {
        if (!Mutable) return origin;
        using var request = new HttpRequestMessage(HttpMethod.Get,
            $"https://api.github.com/repos/{repository}/commits/{revision}");
        request.Headers.UserAgent.ParseAdd("MonmusuMod");
        using var result = await CdnRequest.SendAsync(client, request, StateRoot(cache), token).ConfigureAwait(false);
        using var doc = JsonDocument.Parse(await result.Content.ReadAsByteArrayAsync(token).ConfigureAwait(false));
        string? pin = doc.RootElement.GetProperty("sha").GetString();
        if (!IsCommit(pin)) throw new InvalidDataException("Invalid GitHub commit");
        log?.Invoke("MM_CDN_PIN commit=" + pin);
        return Pinned(pin!);
    }

    public Task SaveAsync(string cache, string version, Uri resolved, CancellationToken token)
    {
        if (!Mutable) return Task.CompletedTask;
        var pin = resolved.AbsolutePath.Split('/')[3];
        return PackageCache.AtomicWrite(PinPath(cache, version), Encoding.ASCII.GetBytes(pin), token);
    }
}
