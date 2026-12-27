namespace MonmusuMod.Core;

// Only the runtime cache owns these files. Never walk the game, install or backup trees.
public static class CacheMaintenance
{
    static bool Linked(string path)
    {
        var attributes = File.GetAttributes(path);
        if (!attributes.HasFlag(FileAttributes.ReparsePoint)) return false;
        FileSystemInfo info = attributes.HasFlag(FileAttributes.Directory) ? new DirectoryInfo(path) : new FileInfo(path);
        return info.LinkTarget != null;
    }

    // Old clients could materialize lazy files under images/ and novels/.
    // Remove only known, expired files, never recursively delete a tree.
    static bool RemoveExpired(string folder, RuntimeManifest manifest, DateTime cutoff)
    {
        var known = manifest.Files.Select(e => e.Path).Append("manifest.json").ToHashSet(StringComparer.Ordinal);
        var files = new List<string>();
        var dirs = new List<string>();
        foreach (var path in Directory.EnumerateFileSystemEntries(folder))
        {
            if (Linked(path)) return false;
            if (Directory.Exists(path))
            {
                if (Path.GetFileName(path) is not ("novels" or "images")) return false;
                dirs.Add(path);
                files.AddRange(Directory.EnumerateFileSystemEntries(path));
            }
            else files.Add(path);
        }
        if (files.Any(path => !known.Contains(Path.GetRelativePath(folder, path).Replace(Path.DirectorySeparatorChar, '/'))
            || Linked(path) || !File.Exists(path) || File.GetLastWriteTimeUtc(path) > cutoff)) return false;
        string index = Path.Combine(folder, "manifest.json");
        foreach (var path in files) if (path != index) File.Delete(path);
        foreach (var dir in dirs) Directory.Delete(dir);
        File.Delete(index);
        Directory.Delete(folder);
        return true;
    }

    public static void Trim(string cache, TranslationPackage current, Action<string> log)
    {
        if (!Directory.Exists(cache) || Linked(cache)) return;
        var now = DateTime.UtcNow;
        string stamp = Path.Combine(cache, "maintenance.txt");
        if (File.Exists(stamp))
        {
            if (Linked(stamp)) return;
            var last = File.GetLastWriteTimeUtc(stamp);
            if (last <= now.AddMinutes(5) && last > now.AddDays(-7)) return;
        }
        var cutoff = now.AddDays(-30);
        string versions = Path.Combine(cache, "versions"), pins = Path.Combine(cache, "pins"),
            objects = Path.Combine(cache, "objects");
        if (!Directory.Exists(versions) || Linked(versions) ||
            Directory.Exists(pins) && Linked(pins) || Directory.Exists(objects) && Linked(objects)) return;

        var retained = new HashSet<string> { current.Identity };
        var referenced = current.Manifest.Files.Select(e => e.Sha256).ToHashSet();
        var sources = new List<string> { cache };
        if (Directory.Exists(pins))
            foreach (var path in Directory.EnumerateDirectories(pins))
            {
                if (Linked(path)) return;
                if (TranslationPackage.IsHash(Path.GetFileName(path))) sources.Add(path);
            }
        // Include legacy pointers and every origin, even ones currently offline.
        foreach (string source in sources)
            foreach (string name in new[] { "active.txt", "previous.txt" })
            {
                string path = Path.Combine(source, name);
                if (!File.Exists(path)) continue;
                if (Linked(path)) return;
                string id = File.ReadAllText(path).Trim();
                if (!TranslationPackage.IsHash(id)) { log("MM_CACHE_TRIM_SKIPPED invalid pointer " + name); return; }
                retained.Add(id);
            }

        var expired = new List<(string Directory, string Id, RuntimeManifest Manifest)>();
        foreach (string folder in Directory.EnumerateDirectories(versions))
        {
            string id = Path.GetFileName(folder);
            if (!TranslationPackage.IsHash(id)) continue;
            string path = Path.Combine(folder, "manifest.json");
            RuntimeManifest manifest;
            try
            {
                if (Linked(folder) || !File.Exists(path) || Linked(path)) continue;
                var bytes = File.ReadAllBytes(path);
                if (TranslationPackage.Hash(bytes) != id) throw new InvalidDataException("Manifest hash mismatch");
                manifest = TranslationPackage.ReadManifest(bytes);
            }
            catch (Exception error)
            {
                log($"MM_CACHE_TRIM_RETAINED id={id} reason={error.Message}");
                continue;
            }
            if (retained.Remove(id) || File.GetLastWriteTimeUtc(path) > cutoff)
                referenced.UnionWith(manifest.Files.Select(e => e.Sha256));
            else
                expired.Add((folder, id, manifest));
        }
        // Missing active metadata makes the liveness of lazy objects unknowable.
        retained.Remove(current.Identity);
        bool protectObjects = retained.Count != 0;
        if (protectObjects) log("MM_CACHE_TRIM_KEEP_OBJECTS missing retained manifest");
        int removed = 0;
        foreach (var item in expired)
        {
            try
            {
                if (!RemoveExpired(item.Directory, item.Manifest, cutoff)) continue;
                foreach (var source in sources.Skip(1)) File.Delete(Path.Combine(source, item.Id + ".txt"));
                removed++;
            }
            catch (Exception error) when (error is IOException or UnauthorizedAccessException)
            {
                log($"MM_CACHE_TRIM_RETAINED id={item.Id} reason={error.Message}");
            }
        }
        int blobs = 0;
        if (!protectObjects && Directory.Exists(objects))
            foreach (var path in Directory.EnumerateFiles(objects))
            {
                string hash = Path.GetFileName(path);
                if (!TranslationPackage.IsHash(hash) || referenced.Contains(hash) || Linked(path) ||
                    File.GetLastWriteTimeUtc(path) > cutoff) continue;
                File.Delete(path);
                blobs++;
            }
        PackageCache.AtomicWrite(stamp, Array.Empty<byte>(), CancellationToken.None).GetAwaiter().GetResult();
        log($"MM_CACHE_TRIM generations={removed} objects={blobs}");
    }
}
