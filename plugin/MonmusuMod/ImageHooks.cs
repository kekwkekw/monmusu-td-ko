using MonmusuMod.Core;
using UnityEngine;
using UnityEngine.UI;
using Object = UnityEngine.Object;

namespace MonmusuMod;

// Only LateUpdate touches PNGs or creates Unity resources. The component's current
// native ID, slot and source must all still match after the asynchronous read.
public sealed class ImagePump : MonoBehaviour
{
    public ImagePump(IntPtr ptr) : base(ptr) { }
    public void LateUpdate() => ImageHooks.Tick();
}

internal static class ImageHooks
{
    enum Property { Base, Override, Raw, World }
    readonly record struct Slot(int Owner, Property Property);
    readonly record struct Write(Slot Target, int Value);
    [ThreadStatic] static Write? writing;
    sealed class Binding
    {
        public readonly Component Owner;
        public readonly Slot Slot;
        public readonly Object Original;
        public Object? Assigned;
        public ImageEntry? Entry;
        public ImageProbe.Key? Key;
        public Texture? Source;
        public int ContextRetries;
        public Task<byte[]>? Bytes;
        public string Path = "";
        public int RetryAt;
        public bool PooledButton, Battle, Evacuate;
        public Binding(Component owner, Slot slot, Object original)
            => (Owner, Slot, Original) = (owner, slot, original);
        public Object? Current => Owner switch
        {
            Image image => Slot.Property == Property.Base ? image.sprite : image.m_OverrideSprite,
            RawImage raw => raw.texture,
            SpriteRenderer world => world.sprite,
            _ => null
        };
        public void Set(Object value)
        {
            var prior = writing;
            writing = new Write(Slot, Id(value));
            try
            {
                if (Owner is SpriteRenderer world) world.sprite = (Sprite)value;
                else if (Owner is RawImage raw) raw.texture = (Texture)value;
                else if (Slot.Property == Property.Base) ((Image)Owner).sprite = (Sprite)value;
                else ((Image)Owner).overrideSprite = (Sprite)value;
            }
            finally { writing = prior; }
        }
    }
    sealed class Decoded
    {
        public readonly Texture2D Texture;
        public readonly Dictionary<(Vector2, float, Vector4), Sprite> Sprites = new();
        public readonly long Size;
        public int Used;
        public Decoded(Texture2D texture) => (Texture, Size) = (texture, 4L * texture.width * texture.height);
        public Object? Value(Binding b, bool cachedOnly = false)
        {
            Used = frame;
            if (b.Original is not Sprite sprite) return Texture;
            var rect = sprite.rect;
            var pivot = sprite.pivot;
            var key = (new Vector2(pivot.x / rect.width, pivot.y / rect.height), sprite.pixelsPerUnit, sprite.border);
            if (Sprites.TryGetValue(key, out var cached) && cached != null) return cached;
            if (cachedOnly) return null;
            var made = Sprite.Create(Texture, new Rect(0, 0, Texture.width, Texture.height),
                key.Item1, key.Item2, 0, SpriteMeshType.FullRect, key.Item3);
            made.name = Prefix + b.Entry!.Id;
            made.hideFlags = HideFlags.DontUnloadUnusedAsset;
            Object.DontDestroyOnLoad(made);
            return Sprites[key] = made;
        }
        public void Destroy()
        {
            foreach (var sprite in Sprites.Values) if (sprite != null) Object.Destroy(sprite);
            if (Texture != null) Object.Destroy(Texture);
        }
    }

    const string Prefix = "MonmusuMod:Image:";
    const long Budget = 64L << 20;
    static readonly Dictionary<string, Decoded> cache = new(StringComparer.Ordinal);
    static readonly Dictionary<Slot, Binding> bindings = new();
    static readonly HashSet<string> logged = new(StringComparer.Ordinal);
    static readonly HashSet<string> pins = new(StringComparer.Ordinal);
    static readonly List<Binding> scratch = new();
    static readonly HashSet<Binding> swaps = new();
    static readonly List<Binding> activeSwaps = new();
    static ImageReads? reads;
    static bool korean = true;
    static int frame, pending, evictions, sweepCursor, waiting;
    static bool measureNextPump;
    static long resident;
    static ImagePackage? Package => Plugin.Instance.Images;
    static int Id(Object? obj) => obj == null ? 0 : obj.GetInstanceID();
    static bool Full(RawImage raw) => raw.uvRect == new Rect(0, 0, 1, 1);
    static string Context(Component component)
    {
        var names = new List<string>();
        for (var t = component.transform; t != null; t = t.parent) names.Add(t.name.Replace("(Clone)", ""));
        names.Reverse();
        // These two animation containers exist for the first few frames of
        // a page, then the same controls move directly under the page.
        return string.Join("/", names)
            .Replace("/UI_Com_Scene_LeftIn_Center/Control/", "/")
            .Replace("/UI_Com_Scene_RightIn_Center/Control/", "/");
    }
    static void Info(string key, string message)
    {
        if (logged.Count < 4096 && logged.Add(key)) Plugin.Instance.Log.LogInfo(message);
    }
    static void Warn(Exception ex)
    {
        if (logged.Add("error:" + ex.Message)) Plugin.Instance.Log.LogWarning("MM_IMAGE_FAILED: " + ex);
    }

    // The public override getter falls back to the base sprite.
    public static void BaseChanged(Image __instance)
    {
        try { Observe(__instance, Property.Base, __instance.sprite); } catch (Exception ex) { Warn(ex); }
    }
    public static void OverrideChanged(Image __instance)
    {
        try { Observe(__instance, Property.Override, __instance.m_OverrideSprite); } catch (Exception ex) { Warn(ex); }
    }
    public static void EnableImage(Image __instance)
    {
        BaseChanged(__instance);
        OverrideChanged(__instance);
    }
    public static void TextureChanged(RawImage __instance)
    {
        try { Observe(__instance, Property.Raw, __instance.texture); } catch (Exception ex) { Warn(ex); }
    }
    public static void UvChanged(RawImage __instance)
    {
        try
        {
            if (__instance == null) return;
            if (Full(__instance)) TextureChanged(__instance);
            else if (bindings.TryGetValue(new Slot(__instance.GetInstanceID(), Property.Raw), out var b))
                Drop(b, true);
        }
        catch (Exception ex) { Warn(ex); }
    }
    public static void EnableGraphic(MaskableGraphic __instance)
    {
        try { if (__instance?.TryCast<RawImage>() is { } raw) TextureChanged(raw); }
        catch (Exception ex) { Warn(ex); }
    }

    // State transitions can reassign the original after LateUpdate. Reuse only
    // an already resolved sprite on this same control. Never read or decode here.
    // Pooled map pointers can be created inactive and enabled without another
    // sprite assignment. Keep their original binding until reuse or destruction.
    static bool Available(Component owner) => owner != null &&
        (owner is SpriteRenderer || owner is MaskableGraphic graphic && graphic.isActiveAndEnabled);

    internal static void World(SpriteRenderer renderer)
    {
        if (renderer == null || renderer.sprite is not { } sprite || sprite == null ||
            !ImageCatalog.RangePointer(sprite.name)) return;
        Observe(renderer, Property.World, sprite);
    }

    internal static void PrimeButton(Image image)
    {
        if (image == null || image.sprite == null || image.sprite.name is not
            ("Battle_BtnEscapeOff" or "Battle_BtnMoveOff")) return;
        Observe(image, Property.Base, image.sprite, pooledButton: true);
    }

    // IL2CPP can inline Image.set_overrideSprite inside Selectable. Sample just
    // bound swap buttons after input, including transitions that clear the slot.
    static void ReconcileSwaps()
    {
        if (swaps.Count == 0) return;
        activeSwaps.Clear();
        activeSwaps.AddRange(swaps);
        foreach (var b in activeSwaps)
        {
            if (!Live(b) || b.Owner is not Image image || image == null || !image.isActiveAndEnabled) continue;
            var state = image.m_OverrideSprite;
            if (state == null)
            {
                if (bindings.TryGetValue(new Slot(b.Slot.Owner, Property.Override), out var stale)) Drop(stale, false);
            }
            else if (state == b.Original && b.Current == b.Assigned)
                Observe(image, Property.Override, state);
            else if (b.Evacuate && b.Current == b.Assigned)
            {
                // Selecting a fixed guest writes the disabled art directly to
                // the native slot, even after the pooled button was hidden.
                if (bindings.TryGetValue(new Slot(b.Slot.Owner, Property.Override), out var current) &&
                    (state == current.Assigned || current.Assigned == null && state == current.Original)) continue;
                if (state.name == "Battle_ImageWithdrawalImpossible")
                    Observe(image, Property.Override, state);
            }
        }
        activeSwaps.Clear();
    }

    static bool Reusable(Binding b, Sprite source)
        => b.Original == source && b.Assigned is Sprite translated && translated != null &&
           translated.texture != null && Available(b.Owner) &&
           b.Entry != null && Fresh(b) &&
           (b.Entry.ContextSuffixes.Length == 0 || b.Path == Context(b.Owner));

    static void Observe(Component owner, Property property, Object? source, bool pooledButton = false)
    {
        if (owner == null || Package == null) return;
        var slot = new Slot(owner.GetInstanceID(), property);
        if (writing == new Write(slot, Id(source))) return;
        if (bindings.TryGetValue(slot, out var existing))
        {
            if (pooledButton && existing.Original == source) existing.PooledButton = true;
            if (source != null && existing.Assigned != null && Id(source) == Id(existing.Assigned)) return;
            if (source != null && existing.Assigned == null && source == existing.Original) return;
            if (korean && source is Sprite same && same != null && Reusable(existing, same))
            {
                existing.Set(existing.Assigned!);
                return;
            }
            Drop(existing, false);
        }
        if (source == null || !pooledButton && !Available(owner)) return;
        // A Selectable uses an explicit override for highlighted/pressed states
        // and null for normal. Keep the two bindings independent for F2.
        if (korean && property == Property.Override && source is Sprite state &&
            bindings.TryGetValue(new Slot(slot.Owner, Property.Base), out var normal) &&
            Reusable(normal, state) && normal.Current == normal.Assigned)
        {
            var copy = new Binding(owner, slot, source) {
                Assigned = normal.Assigned, Entry = normal.Entry, Key = normal.Key,
                Source = normal.Source, Path = normal.Path, Battle = normal.Battle
            };
            bindings.Add(slot, copy);
            copy.Set(copy.Assigned!);
            return;
        }
        var name = source.name;
        if (name.StartsWith(Prefix, StringComparison.Ordinal)) return;
        var catalog = Package.Catalog;
        if (source is Sprite sprite)
        {
            var r = sprite.rect;
            if (!catalog.Contains("sprite", name, (int)r.width, (int)r.height))
            {
                var texture = sprite.texture;
                if (texture == null || texture.width != r.width || texture.height != r.height ||
                    !catalog.Contains("texture", texture.name, texture.width, texture.height)) return;
            }
        }
        else if (source is not Texture t || !catalog.Contains("texture", name, t.width, t.height)) return;
        var next = new Binding(owner, slot, source) { PooledButton = pooledButton };
        // Normal state clears m_OverrideSprite. A different pressed sprite can
        // return after that clear. Recheck identity and context, but never
        // read back pixels, allocate a Unity object or wait in a setter.
        if (korean && property == Property.Override && cache.Count != 0 &&
            Resolve(next, cachedOnly: true) == ImageDecision.Accepted && next.Entry != null &&
            cache.TryGetValue(next.Entry.Sha256, out var ready) && ready.Texture != null &&
            ready.Value(next, cachedOnly: true) is Sprite warm && warm != null)
        {
            next.Assigned = warm;
            bindings.Add(slot, next);
            next.Set(warm);
            return;
        }
        // A miss must go through normal LateUpdate resolution, including
        // revision checks if a texture changes between now and then.
        next.Entry = null;
        bindings.Add(slot, next);
        pending++;
    }

    static ImageDecision Resolve(Binding b, bool cachedOnly = false)
    {
        var catalog = Package!.Catalog;
        var sprite = b.Original as Sprite;
        var src = sprite == null ? (Texture)b.Original : sprite.texture;
        if (src == null) return ImageDecision.Missing;
        b.Path = Context(b.Owner);
        var name = b.Original.name;
        var rect = sprite != null ? sprite.rect : new Rect(0, 0, src.width, src.height);
        int w = (int)rect.width, h = (int)rect.height;
        bool useSprite = sprite != null && catalog.Contains("sprite", name, w, h);
        var kind = useSprite ? "sprite" : "texture";
        string lookup = useSprite ? name : src.name;
        if (!useSprite && (src.width != w || src.height != h)) return ImageDecision.Missing;
        if (!catalog.IsV2)
        {
            // Only pinned atlas rules are safe without v2 evidence. In particular
            // don't accept old banner or character-name rules on sample alone.
            if (catalog.Schema == "monmusu-images-v1" && (!useSprite ||
                !ImageCatalog.Common(src.name) && !ImageCatalog.Pinned(src.name)))
                return ImageDecision.Unsupported;
            b.Entry = catalog.Match(kind, lookup, w, h, b.Path, src.name, src.width, src.height);
            return b.Entry == null ? ImageDecision.Mismatch : ImageDecision.Accepted;
        }
        var key = ImageProbe.Region(sprite, src, sprite == null);
        var evidence = key.Area;
        if (!useSprite && sprite != null)
        {
            if (!ImageProbe.StandaloneCanvas(sprite, src, key.Area)) return ImageDecision.Mismatch;
            // Read verifies every pixel of this standalone texture. Preserve
            // the actual mesh region in b.Key for later freshness checks.
            evidence = ImageRegion.Full(w, h);
        }
        b.Key = key;
        b.Source = src;
        b.Battle = useSprite && (ImageCatalog.Battle(src.name) || ImageCatalog.RangePointer(name));
        string? digest = null;
        ImageDecision Decide() => catalog.Choose(kind, lookup, w, h, b.Path, src.name, src.width, src.height,
            evidence, digest, out b.Entry, ImageProbe.ActiveVersion, ImageProbe.BattleProof);
        var decision = Decide();
        if (decision == ImageDecision.Pending)
        {
            var status = ImageProbe.Read(src, key, out digest, cachedOnly);
            decision = status == ImageDecision.Accepted ? Decide() : status;
        }
        if (!cachedOnly && decision != ImageDecision.Pending)
        {
            var area = key.Area;
            if (decision == ImageDecision.Accepted && digest == null && ImageCatalog.Common(src.name))
                Info($"fixed:{lookup}:{src.name}", $"MM_COMMON_FIXED name={lookup} texture={src.name} id={b.Entry?.Id}");
            Info($"decision:{decision}:{lookup}:{src.name}:{digest}:{b.Path}:{b.Slot.Property}",
                $"MM_IMAGE_MATCH decision={decision} name={lookup} texture={src.name} region={area.X},{area.Y},{area.W},{area.H},{area.OffsetX},{area.OffsetY},{area.Rotation} digest={digest ?? "-"} id={b.Entry?.Id ?? "-"} slot={b.Slot.Property} context={b.Path}");
        }
        return decision;
    }

    static bool Fresh(Binding b)
    {
        if (!b.Key.HasValue) return true;
        var sprite = b.Original as Sprite;
        var src = sprite == null ? b.Original as Texture : sprite.texture;
        return src != null && b.Source != null && src == b.Source &&
            b.Key.Value == ImageProbe.Region(sprite, src, sprite == null);
    }
    static Decoded Decode(ImageEntry entry, byte[] bytes)
    {
        var texture = new Texture2D(2, 2, TextureFormat.RGBA32, false);
        try
        {
            if (!ImageConversion.LoadImage(texture, bytes, true)) throw new InvalidDataException("PNG decode failed: " + entry.Id);
            texture.name = Prefix + entry.Sha256;
            texture.hideFlags = HideFlags.DontUnloadUnusedAsset;
            texture.filterMode = FilterMode.Bilinear;
            texture.wrapMode = TextureWrapMode.Clamp;
            Object.DontDestroyOnLoad(texture);
            var result = new Decoded(texture);
            cache.Add(entry.Sha256, result);
            resident += result.Size;
            return result;
        }
        catch { Object.Destroy(texture); throw; }
    }

    static bool Live(Binding b) => bindings.TryGetValue(b.Slot, out var bound) && bound == b;

    // Keep tracking the game's own writes while displaying Japanese. This includes
    // graphics enabled after F2, and originals replaced by a recycled view.
    internal static void SetLanguage(bool enabled)
    {
        if (korean == enabled) return;
        korean = enabled;
        // LateUpdate runs after F2. Keep just one pump and one decode budget per frame.
        measureNextPump = enabled;
        if (enabled) return;
        ImageProbe.CancelScans();
        int restored = 0;
        foreach (var b in bindings.Values.ToArray())
        {
            if (!Live(b)) continue;
            try
            {
                if (b.Owner == null || b.Original == null) { Drop(b, false); continue; }
                b.Bytes = null;
                b.Entry = null;
                if (b.RetryAt == int.MaxValue) waiting--;
                b.RetryAt = 0;
                if (ReferenceEquals(b.Assigned, null)) continue;
                if (b.Assigned == null || Id(b.Current) != Id(b.Assigned)) { Drop(b, false); continue; }
                b.Assigned = null;
                pending++;
                b.Set(b.Original);
                restored++;
            }
            catch (Exception ex) { Drop(b, false); Warn(ex); }
        }
        Plugin.Instance.Log.LogInfo($"MM_IMAGE_ORIGINAL restored={restored}");
    }
    static void Drop(Binding b, bool restore)
    {
        if (!Live(b)) return;
        bindings.Remove(b.Slot);
        swaps.Remove(b);
        if (b.RetryAt == int.MaxValue) waiting--;
        if (ReferenceEquals(b.Assigned, null)) pending--;
        if (restore && b.Assigned != null && b.Owner != null && Id(b.Current) == Id(b.Assigned))
            b.Set(b.Original);
    }
    static void Advance(Binding b, ref int decodes)
    {
        if (!Live(b)) return;
        if (b.Owner == null || !b.PooledButton && !Available(b.Owner) || b.Original == null ||
            b.Owner is RawImage raw && !Full(raw))
        {
            Drop(b, true);
            return;
        }
        if (!ReferenceEquals(b.Assigned, null))
        {
            if (b.Assigned == null || Id(b.Current) != Id(b.Assigned)) Drop(b, false);
            else if (!Fresh(b) || b.Entry!.ContextSuffixes.Length > 0 && b.Path != Context(b.Owner))
            {
                Drop(b, true);
                Observe(b.Owner, b.Slot.Property, b.Current);
            }
            return;
        }
        if (Id(b.Current) != Id(b.Original)) { Drop(b, false); return; }
        if (!korean) return;
        if (frame < b.RetryAt) return;
        if (b.Entry == null)
        {
            var decision = Resolve(b);
            if (decision == ImageDecision.Pending) return;
            if (decision == ImageDecision.Mismatch && b.Battle && ImageProbe.ActiveVersion != Package!.Catalog.AssetVersion)
            {
                // Keep the original until evidence arrives. Do not poll every frame.
                b.RetryAt = int.MaxValue;
                waiting++;
                return;
            }
            if (decision == ImageDecision.Context && b.ContextRetries++ < 4)
            {
                b.RetryAt = frame + 10;
                return;
            }
        }
        if (b.Entry == null) { Drop(b, false); return; }
        var entry = b.Entry;
        cache.TryGetValue(entry.Sha256, out var decoded);
        // After a story the managed wrapper may survive the native texture.
        // A former cache hit must go back through the ordinary read/decode path.
        if (decoded != null && decoded.Texture == null)
        {
            Retire(entry.Sha256, decoded);
            decoded = null;
        }
        if (decoded == null)
        {
            b.Bytes ??= reads!.RequestBytes(entry);
            if (b.Bytes == null || !b.Bytes.IsCompleted || decodes < 1) return;
            decodes--;
            var bytes = b.Bytes.GetAwaiter().GetResult();
            decoded = Decode(entry, bytes);
        }
        b.Bytes = null;
        if (!Fresh(b) || entry.ContextSuffixes.Length > 0 && b.Path != Context(b.Owner))
        {
            b.Entry = null;
            return;
        }
        var value = decoded.Value(b)!;
        b.Assigned = value;
        pending--;
        b.Set(value);
        if (Live(b) && b.Slot.Property == Property.Base && b.Owner is Image image)
        {
            b.Evacuate = b.Original.name == "Battle_BtnEscapeOff";
            if (b.Evacuate || BattleVisuals.IsSwap(image))
            {
                swaps.Add(b);
                OverrideChanged(image);
            }
        }
        if (Live(b) && Id(b.Current) == Id(value))
            Info(entry.Id + ":" + b.Path, $"MM_IMAGE_APPLIED id={entry.Id} name={b.Original.name} slot={b.Slot.Property} context={b.Path}");
        else Drop(b, false);
    }
    static void Retire(string key, Decoded value)
    {
        cache.Remove(key);
        resident -= value.Size;
        value.Destroy();
        evictions++;
    }

    static void Trim()
    {
        reads!.Trim();
        if (resident <= Budget) return;
        pins.Clear();
        foreach (var b in bindings.Values)
            if (b.Assigned != null) pins.Add(b.Entry!.Sha256);
        foreach (var pair in cache.OrderBy(e => e.Value.Used).ToArray())
        {
            if (resident <= Budget) break;
            if (pins.Contains(pair.Key)) continue;
            Retire(pair.Key, pair.Value);
        }
    }
    static void RecheckBattle()
    {
        foreach (var b in bindings.Values.Where(b => b.Battle).ToArray())
        {
            if (!Live(b)) continue;
            try
            {
                if (b.RetryAt == int.MaxValue) waiting--;
                b.RetryAt = 0;
                if (b.Entry == null) continue;
                var prior = b.Entry;
                if (b.Owner != null && b.Original != null &&
                    Resolve(b, cachedOnly: true) == ImageDecision.Accepted && prior == b.Entry) continue;
                Drop(b, true);
                if (b.Owner != null) Observe(b.Owner, b.Slot.Property, b.Current, b.PooledButton);
            }
            catch (Exception ex) { Drop(b, true); Warn(ex); }
        }
    }
    internal static void Tick()
    {
        if (Package == null) return;
        try
        {
            frame++;
            if (Package.Catalog.IsV2)
            {
                var version = ImageProbe.ActiveVersion;
                var proof = ImageProbe.BattleProof;
                ImageProbe.BeginFrame(frame);
                if (version != ImageProbe.ActiveVersion || proof != ImageProbe.BattleProof) RecheckBattle();
            }
            if (korean) ReconcileSwaps();
            bool sweep = frame % 45 == 0;
            if ((!korean || pending == waiting) && !sweep && !measureNextPump) return;
            reads ??= new ImageReads(Package);
            scratch.Clear();
            foreach (var b in bindings.Values)
                if (sweep || ReferenceEquals(b.Assigned, null) && b.RetryAt <= frame) scratch.Add(b);
            int decodes = 2;
            var start = System.Diagnostics.Stopwatch.GetTimestamp();
            int offset = sweep && scratch.Count > 0 ? sweepCursor % scratch.Count : 0;
            for (int i = 0; i < scratch.Count; ++i)
            {
                var b = scratch[(offset + i) % scratch.Count];
                try { Advance(b, ref decodes); }
                catch (Exception ex)
                {
                    Warn(ex);
                    if (Live(b) && b.Bytes?.IsCompletedSuccessfully == false && b.RetryAt == 0)
                    {
                        b.Bytes = null;
                        b.RetryAt = frame + 180;
                    }
                    else Drop(b, true);
                }
                if (System.Diagnostics.Stopwatch.GetTimestamp() - start > System.Diagnostics.Stopwatch.Frequency / 250)
                {
                    if (sweep) sweepCursor = (offset + i + 1) % scratch.Count;
                    break;
                }
            }
            scratch.Clear();
            if (measureNextPump)
            {
                measureNextPump = false;
                long us = (System.Diagnostics.Stopwatch.GetTimestamp() - start) * 1000000L / System.Diagnostics.Stopwatch.Frequency;
                Plugin.Instance.Log.LogInfo($"MM_IMAGE_F2 first_pump_us={us} pending={pending-waiting} waiting={waiting}");
            }
            if (sweep || resident > Budget && decodes != 2) Trim();
            if (frame % 1800 == 0)
                Plugin.Instance.Log.LogInfo($"MM_IMAGE_CACHE ready={cache.Count} rgba_bytes={resident} slots={bindings.Count} pending={pending} evictions={evictions}");
        }
        catch (Exception ex) { Warn(ex); }
    }
}
