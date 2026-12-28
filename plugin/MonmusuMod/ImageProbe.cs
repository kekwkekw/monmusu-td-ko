using MonmusuMod.Core;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using UnityEngine;
using Object = UnityEngine.Object;

namespace MonmusuMod;

// The atlas coordinates that Unity exposes are bottom-up and can include
// subpixel padding. Round both ends independently, like the bundle decoder.
internal static class ImageProbe
{
    internal readonly record struct Key(int TextureId, uint Revision, ImageRegion Area);
    sealed record Observation(Texture Texture, string Digest);
    static readonly Dictionary<Key, Observation> observed = new();
    // Large original banners are read in horizontal bands. A new revision
    // must start at row zero, including when a scene recycles the same slot.
    sealed class Scan
    {
        public readonly Texture Texture;
        public Scan(Texture texture) => Texture = texture;
        public readonly IncrementalHash Hash = IncrementalHash.CreateHash(HashAlgorithmName.SHA256);
        public int Rows, Frame;
    }
    const int PixelsPerRead = 256 * 1024;
    static readonly Dictionary<Key, Scan> scans = new();
    static int lastRead = -1;
    static int versionRetryAt, loaderRetryAt;
    static int reads, reused;
    static double peak;
    static string version = "";
    public static string ActiveVersion => version;
    internal static BattleBundleProof? BattleProof { get; private set; }
    static Task<BattleBundleProof>? checking;
    static int retryAt;
    static string snapshot = "";

    // Capture just three current keys on the Unity thread. No cache enumeration,
    // Unity API access from the worker, or file reads in combat hooks.
    static void CheckBattleSources(int frame, ImageCatalog catalog)
    {
        if (version == catalog.AssetVersion || frame < loaderRetryAt) return;
        var loader = GeneralResourceLoader.instance;
        var files = loader == null ? null : loader.m_loadExecuter?.TryCast<AssetBundleLoadExecuter>()?.m_fileInfo;
        if (files == null || files.Count == 0)
        {
            BattleProof = null;
            checking = null;
            snapshot = "";
            return;
        }
        var inputs = new List<BattleBundleProof.Bundle>();
        foreach (var key in new[] { BattleBundleProof.Battle, BattleBundleProof.Result, BattleBundleProof.Range })
            if (files.TryGetValue(key, out var info) && info != null && info.path == key)
                inputs.Add(new(key, info.hash, info.size));
        string identity = version + "/" + string.Join("/", inputs);
        if (snapshot != identity)
        {
            snapshot = identity;
            BattleProof = null;
            checking = null;
            retryAt = 0;
        }
        if (checking != null)
        {
            if (!checking.IsCompleted) return;
            var completed = checking;
            checking = null;
            BattleProof = completed.GetAwaiter().GetResult();
            Plugin.Instance.Log.LogInfo($"MM_BATTLE_PROOF active={version} catalog={catalog.AssetVersion} keys={inputs.Count} rules={BattleProof.Count}/{BattleProof.Expected} retry={BattleProof.Retryable}");
            retryAt = frame + 1800;
            return;
        }
        if (BattleProof != null && (!BattleProof.Retryable || frame < retryAt)) return;
        string data = Application.dataPath, active = version;
        checking = Task.Run(() => BattleBundleProof.Verify(data, active, catalog, inputs,
            msg => Plugin.Instance.Log.LogInfo(msg)));
    }

    static void ResetProof()
    {
        snapshot = "";
        checking = null;
        BattleProof = null;
        retryAt = loaderRetryAt = 0;
    }

    public static void BeginFrame(int frame)
    {
        if (frame >= versionRetryAt && frame % 90 == 1 && FrameLimit.CanReadImages)
        {
            try
            {
                var value = cConstData.AbVer ?? "";
                versionRetryAt = 0;
                if (version != value)
                {
                    version = value;
                    ResetProof();
                    Plugin.Instance.Log.LogInfo($"MM_IMAGE_VERSION active={value} catalog={Plugin.Instance.Images?.Catalog.AssetVersion}");
                }
            }
            catch (Exception e)
            {
                version = "";
                ResetProof();
                versionRetryAt = frame + 450;
                Plugin.Instance.Log.LogWarning("MM_IMAGE_VERSION unavailable " + e.Message);
            }
            if (version.Length > 0 && Plugin.Instance.Images?.Catalog is { } catalog)
            {
                try { CheckBattleSources(frame, catalog); }
                catch (Exception e)
                {
                    ResetProof();
                    loaderRetryAt = frame + 450;
                    Plugin.Instance.Log.LogWarning("MM_BATTLE_LOADER unavailable " + e.Message);
                }
            }
        }
        if (scans.Count > 0 && frame % 45 == 0)
            foreach (var (key, scan) in scans.ToArray())
                if (scan.Texture == null || scan.Texture.updateCount != key.Revision || Time.frameCount - scan.Frame > 45)
                    Forget(key);
        if (frame % 360 != 0) return;
        foreach (var pair in observed.ToArray())
            if (pair.Value.Texture == null || pair.Value.Texture.updateCount != pair.Key.Revision) observed.Remove(pair.Key);
        if (reads > 0)
        {
            Plugin.Instance.Log.LogInfo($"MM_IMAGE_PROBE reads={reads} cached={reused} max_ms={peak:F2} retained={observed.Count}");
            reads = reused = 0;
            peak = 0;
        }
    }

    static void Forget(Key key)
    {
        if (scans.Remove(key, out var scan)) scan.Hash.Dispose();
    }

    public static void CancelScans()
    {
        foreach (var scan in scans.Values) scan.Hash.Dispose();
        scans.Clear();
    }

    public static Key Region(Sprite? sprite, Texture texture, bool full)
    {
        var area = ImageRegion.Full(texture.width, texture.height);
        if (!full && sprite != null)
        {
            var r = sprite.GetTextureRect();
            var offset = sprite.GetTextureRectOffset();
            int x = (int)Math.Round(r.x), y = (int)Math.Round(r.y);
            area = new ImageRegion(x, y, (int)Math.Round(r.x + r.width) - x, (int)Math.Round(r.y + r.height) - y,
                (int)Math.Round(offset.x), (int)Math.Round(offset.y), (int)sprite.packingRotation);
        }
        return new Key(texture.GetInstanceID(), texture.updateCount, area);
    }

    // A standalone banner may use a tight sprite mesh. Unity trims transparent
    // padding from textureRect without moving the sprite's original canvas.
    // Only an unrotated, one-to-one mapping can use the whole-texture rule.
    public static bool StandaloneCanvas(Sprite sprite, Texture texture, ImageRegion area)
    {
        var rect = sprite.rect;
        int w = texture.width, h = texture.height;
        if (!ImageCatalog.CheckWhole(texture.name) || rect.x != 0 || rect.y != 0 ||
            rect.width != w || rect.height != h || area.Rotation != 0 ||
            area.X != area.OffsetX || area.Y != area.OffsetY || !area.Fits(w, h, w, h)) return false;
        var crop = sprite.GetTextureRect();
        var offset = sprite.GetTextureRectOffset();
        return Math.Abs(crop.x - offset.x) < .001f && Math.Abs(crop.y - offset.y) < .001f;
    }

    public static ImageDecision Read(Texture texture, Key key, out string? digest, bool cachedOnly = false)
    {
        digest = null;
        if (ImageCatalog.CheckWhole(texture.name))
            key = key with { Area = ImageRegion.Full(texture.width, texture.height) };
        if (observed.TryGetValue(key, out var seen) && seen.Texture != null && seen.Texture == texture)
        {
            reused++;
            digest = seen.Digest;
            return ImageDecision.Accepted;
        }
        if (cachedOnly || !FrameLimit.CanReadImages || lastRead == Time.frameCount) return ImageDecision.Pending;
        var r = key.Area;
        if (r.W <= 0 || r.H <= 0 || r.W > 4096 || r.H > 4096) return ImageDecision.Unsupported;
        lastRead = Time.frameCount;
        if (!scans.TryGetValue(key, out var scan) || scan.Texture == null || scan.Texture != texture)
        {
            Forget(key);
            scans[key] = scan = new Scan(texture);
        }
        scan.Frame = lastRead;
        int height = Math.Min(r.H - scan.Rows, PixelsPerRead / r.W);
        r = r with { Y = r.Y + r.H - scan.Rows - height, H = height };
        var start = Stopwatch.GetTimestamp();
        var prior = RenderTexture.active;
        RenderTexture? target = null;
        Texture2D? copy = null;
        try
        {
            target = RenderTexture.GetTemporary(r.W, r.H, 0, RenderTextureFormat.ARGB32);
            if (r == ImageRegion.Full(texture.width, texture.height)) Graphics.Blit(texture, target);
            else Graphics.Blit(texture, target, new Vector2((float)r.W / texture.width, (float)r.H / texture.height),
                new Vector2((float)r.X / texture.width, (float)r.Y / texture.height));
            RenderTexture.active = target;
            copy = new Texture2D(r.W, r.H, TextureFormat.RGBA32, false);
            copy.ReadPixels(new Rect(0, 0, r.W, r.H), 0, 0, false);
            var colors = copy.GetPixels32();
            var bytes = MemoryMarshal.AsBytes(colors.AsSpan());
            if (bytes.Length != 4 * r.W * r.H)
            {
                Forget(key);
                return ImageDecision.Unsupported;
            }
            // GetPixels32 is a private copy. Normalise fully transparent RGB
            // in that copy and hash the rows in the extractor's top-down order.
            for (int i = 0; i < bytes.Length; i += 4)
                if (bytes[i+3] == 0) bytes[i] = bytes[i+1] = bytes[i+2] = 0;
            int pitch = 4 * r.W;
            for (int y = r.H - 1; y >= 0; y--)
                scan.Hash.AppendData(bytes.Slice(y * pitch, pitch));
            GC.KeepAlive(colors);
            scan.Rows += height;
            if (scan.Rows < key.Area.H) return ImageDecision.Pending;
            digest = Convert.ToHexString(scan.Hash.GetHashAndReset()).ToLowerInvariant();
            Forget(key);
            if (observed.Count >= 512) observed.Clear();
            observed[key] = new Observation(texture, digest);
            return ImageDecision.Accepted;
        }
        catch
        {
            Forget(key);
            throw;
        }
        finally
        {
            RenderTexture.active = prior;
            if (target != null) RenderTexture.ReleaseTemporary(target);
            if (copy != null) Object.Destroy(copy);
            reads++;
            peak = Math.Max(peak, (Stopwatch.GetTimestamp() - start) * 1000d / Stopwatch.Frequency);
        }
    }
}
