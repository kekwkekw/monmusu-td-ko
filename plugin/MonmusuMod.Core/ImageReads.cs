namespace MonmusuMod.Core;

// Accessed by the game thread. Worker tasks do I/O and validation only.
// Completed tasks are the bounded encoded-byte cache. No persistent worker
// or continuation captures a plugin, Unity component or synchronization context.
public sealed class ImageReads
{
    readonly ImagePackage package;
    readonly SemaphoreSlim workers = new(4);
    readonly Dictionary<string, Request> pending = new(StringComparer.Ordinal);
    readonly int limit;
    readonly long budget;
    long stamp;
    sealed class Request
    {
        public Task<byte[]> Read = null!;
        public long Stamp;
    }

    public ImageReads(ImagePackage package, int limit = 128, long budget = 16L << 20)
        => (this.package, this.limit, this.budget) = (package, limit, budget);

    public Task<byte[]>? RequestBytes(ImageEntry entry)
    {
        if (pending.TryGetValue(entry.Sha256, out var hit))
        {
            hit.Stamp = ++stamp;
            return hit.Read;
        }
        Trim();
        if (pending.Count >= limit) return null;
        var task = Task.Run(async () =>
        {
            await workers.WaitAsync().ConfigureAwait(false);
            try
            {
                using var cancel = new CancellationTokenSource(TimeSpan.FromSeconds(20));
                return await package.ReadAsync(entry, cancel.Token).ConfigureAwait(false);
            }
            finally { workers.Release(); }
        });
        pending.Add(entry.Sha256, new Request { Read = task, Stamp = ++stamp });
        return task;
    }

    public void Trim()
    {
        long bytes = 0;
        foreach (var item in pending.Values)
            if (item.Read.IsCompletedSuccessfully) bytes += item.Read.Result.LongLength;
        foreach (var item in pending.Where(p => p.Value.Read.IsCompleted).OrderBy(p => p.Value.Stamp).ToArray())
        {
            var task = item.Value.Read;
            if (task.IsCompletedSuccessfully)
            {
                if (bytes <= budget && pending.Count < limit) continue;
                bytes -= task.Result.LongLength;
            }
            else _ = task.Exception;
            pending.Remove(item.Key);
        }
    }
}
