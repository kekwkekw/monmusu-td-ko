using System.Buffers.Binary;
using MonmusuMod;
using MonmusuMod.Core;
using UnityEngine;
using UnityEngine.UI;

// Only the fixture header and a distinct marker are needed by the fake decoder.
// Production package reads and SHA/size/header checks still run on the real workers.
var catalog = new ImageCatalog();
var bytes = new Dictionary<string, byte[]>();
void Entry(string name, int w = 10, int h = 10, bool sprite = false)
{
    var data = new byte[33];
    new byte[] {137,80,78,71,13,10,26,10}.CopyTo(data, 0);
    new byte[] {73,72,68,82}.CopyTo(data, 12);
    BinaryPrimitives.WriteInt32BigEndian(data.AsSpan(16), w);
    BinaryPrimitives.WriteInt32BigEndian(data.AsSpan(20), h);
    data[32] = (byte)(bytes.Count + 1);
    var hash = TranslationPackage.Hash(data);
    bytes.Add(hash, data);
    catalog.Entries.Add(new ImageEntry { Name = name, Id = name, Kind = sprite ? "sprite" : "texture",
        Width = w, Height = h, Sha256 = hash, Bytes = data.Length, File = "images/" + hash + ".png",
        ContextSuffixes = new[] {"Slot"},
        SourceTextures = new[] { new ImageTextureIdentity { Name = sprite ? "atlas" : name, Width = w, Height = h } } });
}
foreach (var id in new[] { "delay", "destroy", "recycle", "sibling", "redirect", "uv" }) Entry(id);
Entry("base", sprite:true);
Entry("override", sprite:true);
Entry("Btl_RangeTarget", sprite:true);
Entry("Battle_BtnEscapeOff", sprite:true);
Entry("Battle_ImageWithdrawalImpossible", sprite:true);
foreach (var id in new[] {"A", "B", "C", "D", "E", "F"}) Entry(id, 2048, 1920);
var gate = new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);
int requests = 0;
Plugin.Instance.Images = new ImagePackage(".", catalog, catalog.Entries.Select(e => new FileEntry
{
    Path = e.File, Sha256 = e.Sha256
}).ToArray())
{
    PayloadReader = async (file, token) =>
    {
        Interlocked.Increment(ref requests);
        await gate.Task.WaitAsync(token);
        return bytes[file.Sha256];
    }
};
static void Check(bool ok, string reason) { if (!ok) throw new Exception(reason); }
static Texture2D Tex(string name) => new(10,10) { name = name };
static Sprite Icon(string name) => new() { name = name, texture = Tex("atlas"), rect = new(0,0,10,10),
    pivot = new(2,3), border = new(1,2,3,4), pixelsPerUnit = 150 };
static bool Applied(UnityEngine.Object? o) => o != null && o.name.StartsWith("MonmusuMod:Image:", StringComparison.Ordinal);
static void Frames(int count)
{
    for (int i = 0; i < count; ++i)
    {
        ImageConversion.Count = 0;
        Time.frameCount++;
        ImageHooks.Tick();
        Check(ImageConversion.Count <= 2, "per-frame decode limit");
    }
}
static void Until(Func<bool> condition)
{
    for (int i = 0; i < 3000 && !condition(); i++) { Frames(1); Thread.Sleep(1); }
    Check(condition(), "timed out waiting for presentation");
}

var deferred = new RawImage { texture = Tex("delay") };
var stale = new RawImage { texture = Tex("recycle") };
var dead = new RawImage { texture = Tex("destroy") };
var moved = new RawImage { texture = Tex("delay") };
var sibling = new RawImage();
Until(() => Volatile.Read(ref requests) == 3);
Check(!Applied(deferred.texture), "applied before read completed");
Check(!ReferenceEquals(deferred.texture, deferred.texture) && deferred.texture == deferred.texture, "wrapper fixture");
var other = Tex("not-target");
stale.texture = other;
moved.transform.name = "Elsewhere";
UnityEngine.Object.Destroy(dead);
deferred.Reenter = () => { deferred.Reenter = null; sibling.texture = Tex("sibling"); };
gate.SetResult(true);
Until(() => Applied(deferred.texture) && Applied(sibling.texture));
Frames(90);
Check(stale.texture == other && !Applied(dead.texture) && !Applied(moved.texture), "stale completion replaced another owner/page");
Check(Applied(deferred.texture) && requests == 4, "duplicate read or wrapper issue");
Console.WriteLine("PASS delayed wrappers, sibling reentry, deduplication, stale owner, page reuse and path change");

var redirect = new RawImage { texture = Tex("redirect") };
redirect.Reenter = () => { redirect.Reenter = null; redirect.texture = other; };
Until(() => redirect.texture == other);
Frames(90);
Check(redirect.texture == other, "nested write was overwritten");
Console.WriteLine("PASS nested same-slot reassignment");

var icon = Icon("base");
var over = Icon("override");
var image = new Image {sprite = icon, overrideSprite = over};
Until(() => Applied(image.sprite) && Applied(image.m_OverrideSprite));
Check(image.sprite!.name.EndsWith(":base") && image.overrideSprite!.name.EndsWith(":override"), "slot collision");
Check(image.sprite.pivot == icon.pivot && image.sprite.border == icon.border &&
    image.sprite.pixelsPerUnit == icon.pixelsPerUnit, "geometry changed");
// A Selectable can reassert the very same sprite after the image pump has
// run. Test the value that would render now, before the next LateUpdate.
var warmBase = image.sprite;
var warmOver = image.overrideSprite;
var beforeWrites = requests;
image.NativeState(icon);
Frames(1);
Check(image.m_OverrideSprite == warmBase, "native hover bypassed setter");
image.NativeState(null);
Frames(1);
Check(image.m_OverrideSprite == null, "native exit kept an override");
image.NativeState(icon);
Frames(1);
ImageHooks.SetLanguage(false);
Check(image.sprite == icon && image.m_OverrideSprite == icon, "Japanese while hovered");
ImageHooks.SetLanguage(true);
Until(() => image.sprite == warmBase && image.m_OverrideSprite == warmBase);
Console.WriteLine("PASS native hover, clear, re-entry and F2 with active override");
for (int i = 0; i < 120; i++)
{
    Frames(1);
    image.sprite = icon;
    image.overrideSprite = over;
    Check(image.sprite == warmBase && image.overrideSprite == warmOver, "same sprite flashed between frames");
    image.overrideSprite = null;
    Check(image.m_OverrideSprite == null && image.overrideSprite == warmBase, "normal state lost");
    image.overrideSprite = over;
    Check(image.m_OverrideSprite == warmOver, "distinct override flashed after normal state");
    image.overrideSprite = null;
    image.overrideSprite = icon;
    Check(image.m_OverrideSprite == warmBase, "matching state flashed between frames");
    image.overrideSprite = over;
    Check(image.m_OverrideSprite == warmOver, "switching between warm states flashed");
    Check(ImageConversion.Count == 0, "state setter decoded a texture");
}
Check(requests == beforeWrites, "reloaded a warm slot");
image.transform.name = "Other";
image.overrideSprite = over;
Check(image.overrideSprite == over, "stale slot reused after context change");
image.transform.name = "Slot";
image.overrideSprite = over;
Until(() => Applied(image.m_OverrideSprite));
Console.WriteLine("PASS same-frame sprite writes, selectable override transitions and context invalidation");
ImageHooks.SetLanguage(false);
Check(image.sprite == icon && image.m_OverrideSprite == over, "F2 must restore both slots");
var late = new RawImage {texture = Tex("delay")};
Frames(60);
Check(!Applied(late.texture) && image.sprite == icon, "a pending read replaced Japanese");
var newer = Icon("base");
image.sprite = newer;
ImageHooks.SetLanguage(true);
Until(() => Applied(image.sprite) && Applied(image.m_OverrideSprite) && Applied(late.texture));
ImageHooks.SetLanguage(false);
Check(image.sprite == newer && !Applied(late.texture), "recycled source lost in Japanese");
image.sprite = icon;
ImageHooks.SetLanguage(true);
Until(() => Applied(image.sprite) && Applied(image.m_OverrideSprite));
Console.WriteLine("PASS live language switch, inherited slots and Japanese-first bindings");
image.overrideSprite = null;
ImageHooks.EnableImage(image);
Frames(45);
Check(image.m_OverrideSprite == null && image.overrideSprite == image.sprite && Applied(image.sprite), "override getter fallback became explicit");
image.isActiveAndEnabled = false;
Frames(45);
Check(image.sprite == icon, "disabled base not restored");
Console.WriteLine("PASS base/override slots, geometry, disable restoration");

var priorPage = new Image {sprite = Icon("base")};
Until(() => Applied(priorPage.sprite));
var forgotten = priorPage.sprite!.texture;
priorPage.isActiveAndEnabled = false;
Frames(45);
UnityEngine.Object.Destroy(forgotten);
var nextPage = new Image {sprite = Icon("base")};
Until(() => Applied(nextPage.sprite));
Check(nextPage.sprite!.texture != null, "native texture released during scene switch");
Console.WriteLine("PASS reload after native scene unload");

var uvTexture = Tex("uv");
var raw = new RawImage {uvRect = new(0,0,0.5f,1), texture = uvTexture};
Frames(45);
Check(raw.texture == uvTexture, "cropped raw image translated");
raw.uvRect = new(0,0,1,1);
ImageHooks.UvChanged(raw);
Until(() => Applied(raw.texture));
raw.uvRect = new(0,0,0.5f,1);
ImageHooks.UvChanged(raw);
Check(raw.texture == uvTexture, "changed UV kept translation");
Console.WriteLine("PASS cropped UV exclusion and rollback");

var transient = new RawImage();
var page = new Transform { name = "Story_Character" };
var slide = new Transform { name = "UI_Com_Scene_RightIn_Center(Clone)", parent = page };
transient.transform.parent = new Transform { name = "Control", parent = slide };
catalog.Entries.Single(e => e.Name == "uv").ContextSuffixes = new[] { "Story_Character/Slot" };
transient.texture = uvTexture;
Until(() => Applied(transient.texture));
transient.transform.parent = page;
Frames(45);
Check(Applied(transient.texture), "lost image after transition");
Console.WriteLine("PASS transient page wrapper during native slide-in");

var owners = new List<RawImage>();
var hold = new List<Texture>();
foreach (var name in new[] {"A","B","C","D","E","F"})
{
    var owner = new RawImage {texture = new Texture2D(2048,1920){name=name}};
    Until(() => Applied(owner.texture));
    owners.Add(owner);
    hold.Add(owner.texture!);
    if (name != "A") owner.texture = null;
    if (name == "E")
    {
        Check(hold[0] != null && hold[1] == null && hold[2] != null, "pinned object lost or wrong unpinned eviction");
        owners[0].texture = null;
    }
}
Check(hold[0] == null && hold[2] != null, "released LRU survived or newer item lost");
Console.WriteLine("PASS 64 MiB LRU with active pins and release; native IL2CPP and real decoding not simulated");

// Exercise the actual band reader, including a F2 interruption and a recycled texture.
var banner = new Texture2D(1024, 257) { name = "date" };
var key = ImageProbe.Region(null, banner, true);
int calls = 0;
Graphics.Read = (w,h) =>
{
    calls++;
    var pixels = new Color32[w*h];
    pixels[0] = h == 1 ? new(1,2,3,255) : new(255,100,88,0);
    if (h > 1) pixels[w*(h-1)] = new(4,5,6,255);
    return pixels;
};
FrameLimit.CanReadImages = false;
Check(ImageProbe.Read(banner,key,out _) == ImageDecision.Pending && calls == 0, "read during battle");
FrameLimit.CanReadImages = true;
Check(ImageProbe.Read(banner,key,out _) == ImageDecision.Pending && calls == 1, "unbounded large read");
Check(ImageProbe.Read(banner,key,out _) == ImageDecision.Pending && calls == 1, "two reads per frame");
ImageHooks.SetLanguage(false);
Time.frameCount++;
ImageHooks.SetLanguage(true);
Check(ImageProbe.Read(banner,key,out _) == ImageDecision.Pending && calls == 2, "F2 retained partial scan");
Time.frameCount++;
var expected = new byte[1024*257*4];
new byte[]{4,5,6,255}.CopyTo(expected,0);
new byte[]{1,2,3,255}.CopyTo(expected,1024*256*4);
Check(ImageProbe.Read(banner,key,out var actual) == ImageDecision.Accepted &&
    actual == TranslationPackage.Hash(expected), "scan orientation, band order or transparency");
FrameLimit.CanReadImages = false;
Check(ImageProbe.Read(banner,key,out _) == ImageDecision.Accepted && calls == 3, "cached hit did GPU work");
banner.updateCount++;
Check(ImageProbe.Read(banner,ImageProbe.Region(null,banner,true),out _) == ImageDecision.Pending,
    "recycled texture incorrectly matched");
Console.WriteLine("PASS full-source scan bands, F2 cancellation, cached combat reads and revision invalidation");

var eventTexture = new Texture2D(512, 320) { name = "banner_event1" };
var mesh = new Sprite { texture = eventTexture, rect = new(0,0,512,320),
    trimmed = new Rect(14.02675f,6.02675f,479.94647f,233.96213f), offset = new(14.02675f,6.02675f) };
bool Whole() => ImageProbe.StandaloneCanvas(mesh, eventTexture, ImageProbe.Region(mesh,eventTexture,false).Area);
Check(Whole(), "standalone event banner lost its transparent padding");
mesh.offset = new(14.1f,6.02675f);
Check(!Whole(), "subpixel offset lost by rounding");
mesh.offset = new(14.02675f,6.02675f);
mesh.packingRotation = 1;
Check(!Whole(), "rotated banner");
mesh.packingRotation = 0;
mesh.rect = new(0,0,480,234);
Check(!Whole(), "partial sprite");
mesh.rect = new(0,0,512,320);
eventTexture.name = "sactx-0-512x320-BC7-Common-9ed3d9e5";
Check(!Whole(), "atlas masquerading as texture");
Console.WriteLine("PASS standalone banner mesh, offset, rotation, partial sprite and atlas exclusion");

var pointer = Icon("Btl_RangeTarget");
var world = new SpriteRenderer {sprite = pointer};
ImageHooks.World(world);
Until(() => Applied(world.sprite));
Check(world.sprite!.pixelsPerUnit == pointer.pixelsPerUnit && world.sprite.pivot == pointer.pivot, "world transform");
ImageHooks.SetLanguage(false);
Check(world.sprite == pointer, "F2 world original");
ImageHooks.SetLanguage(true);
Until(() => Applied(world.sprite));
world.sprite = icon;
ImageHooks.SetLanguage(false);
Check(world.sprite == icon, "F2 changed a reused map renderer");
Console.WriteLine("PASS map label, F2 geometry and renderer reuse");

var escape = Icon("Battle_BtnEscapeOff");
var disabled = Icon("Battle_ImageWithdrawalImpossible");
var guest = new Image { sprite = escape };
ImageHooks.SetLanguage(true);
ImageHooks.PrimeButton(guest);
Until(() => Applied(guest.sprite));
guest.NativeState(disabled);
Until(() => Applied(guest.m_OverrideSprite));
var localizedDisabled = guest.m_OverrideSprite;
Check(localizedDisabled!.name.EndsWith(":Battle_ImageWithdrawalImpossible"), "wrong guest override");
ImageHooks.SetLanguage(false);
Check(guest.sprite == escape && guest.m_OverrideSprite == disabled, "guest F2 originals");
ImageHooks.SetLanguage(true);
Until(() => Applied(guest.sprite) && Applied(guest.m_OverrideSprite));
guest.NativeState(null);
Frames(1);
Check(guest.m_OverrideSprite == null, "guest override leaked to mobile unit");
guest.NativeState(disabled);
Frames(1);
Check(guest.m_OverrideSprite == localizedDisabled, "guest reselect lost translation");
guest.NativeState(over);
Frames(1);
Check(guest.m_OverrideSprite == over, "unrelated state changed");
Console.WriteLine("PASS fixed guest withdrawal lock, F2 and pooled reselect");

catalog.AssetVersion = "previous";
FrameLimit.CanReadImages = false;
ImageProbe.BeginFrame(901);
Check(GeneralResourceLoader.Queries == 0, "loader query during battle");
FrameLimit.CanReadImages = true;
ImageProbe.BeginFrame(991);
Check(GeneralResourceLoader.Queries == 1 && ImageProbe.BattleProof == null, "missing loader accepted");
catalog.AssetVersion = cConstData.AbVer;
ImageProbe.BeginFrame(1081);
Check(GeneralResourceLoader.Queries == 1, "matching revision queried the loader");
Console.WriteLine("PASS battle proof skips combat and matching revisions, unavailable loader stays unverified");
catalog.AssetVersion = "previous";
GeneralResourceLoader.Fail = true;
ImageProbe.BeginFrame(1171);
GeneralResourceLoader.Fail = false;
ImageProbe.BeginFrame(1261);
Check(ImageProbe.ActiveVersion == "test" && GeneralResourceLoader.Queries == 2, "loader failure leaked or spun");
ImageProbe.BeginFrame(1621);
Check(GeneralResourceLoader.Queries == 3, "loader failure did not recover");
cConstData.Version = null;
ImageProbe.BeginFrame(1711);
Check(ImageProbe.ActiveVersion == "", "stale version after lookup failure");
cConstData.Version = "test";
ImageProbe.BeginFrame(2161);
Check(ImageProbe.ActiveVersion == "test" && GeneralResourceLoader.Queries == 4, "version failure did not recover");
Console.WriteLine("PASS temporary version and loader failures are isolated and retried");

catalog.Schema = "monmusu-images-v2";
var battle = catalog.Entries.Single(e => e.Name == pointer.name);
battle.SourceTextures[0].Region = new[] {0,0,10,10,0,0,0};
battle.SourceTextures[0].Evidence = "battle:previous:hash:1";
var delayed = new SpriteRenderer {sprite = pointer};
ImageHooks.World(delayed);
ImageHooks.SetLanguage(true);
Frames(3);
Check(delayed.sprite == pointer, "unverified battle texture applied");
cConstData.Version = "previous";
Until(() => Applied(delayed.sprite));
Check(Applied(delayed.sprite), "new proof did not wake existing object");
cConstData.Version = "different";
Frames(100);
Check(delayed.sprite == pointer, "stale battle texture not restored");
Console.WriteLine("PASS late battle eligibility and revocation on a live renderer");
