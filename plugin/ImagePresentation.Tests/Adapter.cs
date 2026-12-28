// Test adapter for the production postfixes. The shared token acts as the native object.
// Each property read returns a new managed wrapper, including reads during a write.
using System.Buffers.Binary;
using MonmusuMod;
using MonmusuMod.Core;

namespace UnityEngine
{
    public static class Application { public static string dataPath => throw new Exception("unexpected bundle read"); }
    public enum HideFlags { DontUnloadUnusedAsset }
    public class Object
    {
        public HideFlags hideFlags;
        static int next;
        sealed class Token { public int Id = --next; public bool Destroyed; }
        readonly Token token = new();
        public string name = "";
        public int GetInstanceID() => token.Id;
        public T Wrap<T>() where T : Object => (T)MemberwiseClone();
        public T? TryCast<T>() where T : class => this as T;
        public static void DontDestroyOnLoad(Object value) { }
        public static void Destroy(Object value) => value.token.Destroyed = true;
        public static bool operator ==(Object? x, Object? y)
            => (x is null || x.token.Destroyed ? null : x.token) == (y is null || y.token.Destroyed ? null : y.token);
        public static bool operator !=(Object? x, Object? y) => !(x == y);
        public override int GetHashCode() => GetInstanceID();
        public override bool Equals(object? value) => value is Object o && this == o;
    }

    public class Transform : Object { public Transform? parent; }
    public class Component : Object { public Transform transform = new() { name = "Slot" }; }
    public class SpriteRenderer : Component { public Sprite? sprite; }
    public class MonoBehaviour : Component { public MonoBehaviour(IntPtr ptr) {} }
    public record struct Rect(float x, float y, float width, float height);
    public record struct Vector2(float x, float y);
    public record struct Vector4(float x, float y, float z, float w);
    public record struct Color32(byte r, byte g, byte b, byte a);
    public enum SpriteMeshType { FullRect }
    public enum RenderTextureFormat { ARGB32 }
    public enum FilterMode { Bilinear }
    public enum TextureWrapMode { Clamp }
    public enum TextureFormat { RGBA32 }
    public static class Time { public static int frameCount; }
    public class Texture : Object { public int width, height; public uint updateCount; }
    public class Texture2D : Texture
    {
        public FilterMode filterMode;
        public TextureWrapMode wrapMode;
        public Texture2D(int w, int h, TextureFormat f = TextureFormat.RGBA32, bool mip = false) => (width, height) = (w,h);
        public void ReadPixels(Rect rect, int x, int y, bool flag) { }
        public Color32[] GetPixels32() => Graphics.Read(width, height);
    }
    public class RenderTexture : Texture
    {
        public static RenderTexture? active;
        public static RenderTexture GetTemporary(int w, int h, int z, RenderTextureFormat format) => new();
        public static void ReleaseTemporary(RenderTexture rt) { }
    }
    public static class Graphics
    {
        public static Func<int, int, Color32[]> Read = (_, _) => throw new NotSupportedException();
        public static void Blit(Texture t, RenderTexture r) { }
        public static void Blit(Texture t, RenderTexture r, Vector2 scale, Vector2 offset) { }
    }
    public static class ImageConversion
    {
        public static int Count;
        public static bool LoadImage(Texture2D t, byte[] bytes, bool unreadable)
        {
            ++Count;
            t.width = BinaryPrimitives.ReadInt32BigEndian(bytes.AsSpan(16));
            t.height = BinaryPrimitives.ReadInt32BigEndian(bytes.AsSpan(20));
            return true;
        }
    }
    public class Sprite : Object
    {
        public Texture2D texture = null!;
        public Rect rect;
        public Rect? trimmed;
        public Vector2 offset;
        public Rect GetTextureRect() => trimmed ?? rect;
        public Vector2 GetTextureRectOffset() => offset;
        public int packingRotation;
        public Vector2 pivot;
        public Vector4 border;
        public float pixelsPerUnit;
        public static Sprite Create(Texture2D tex, Rect r, Vector2 p, float scale, uint extrude, SpriteMeshType type, Vector4 edge)
            => new() { texture = tex, rect = r, pivot = new(p.x*r.width,p.y*r.height), pixelsPerUnit = scale, border = edge };
    }
}
namespace UnityEngine.UI
{
    public class MaskableGraphic : Component { public bool isActiveAndEnabled = true; }
    public class Image : MaskableGraphic
    {
        Sprite? main, over;
        public void NativeState(Sprite? value) => over = value;
        public Sprite? sprite { get => main?.Wrap<Sprite>(); set { main = value; ImageHooks.BaseChanged(this); } }
        public Sprite? m_OverrideSprite => over?.Wrap<Sprite>();
        public Sprite? overrideSprite { get => m_OverrideSprite ?? sprite; set { over = value; ImageHooks.OverrideChanged(this); } }
    }
    public class RawImage : MaskableGraphic
    {
        Texture? valueSet;
        public Rect uvRect = new(0, 0, 1, 1);
        public Action? Reenter;
        public Texture? texture
        {
            get => valueSet?.Wrap<Texture>();
            set { valueSet = value; Reenter?.Invoke(); ImageHooks.TextureChanged(this); }
        }
    }
}
namespace MonmusuMod
{
    internal static class BattleVisuals { public static bool IsSwap(UnityEngine.UI.Image image) => true; }
    internal static class FrameLimit { public static bool CanReadImages = true; }
    internal static class cConstData
    {
        public static string? Version = "test";
        public static string AbVer => Version ?? throw new IOException("version");
    }
    internal sealed class GeneralResourceLoader
    {
        public static int Queries;
        public static bool Fail;
        public static GeneralResourceLoader instance { get { Queries++; return Fail ? throw new IOException("loader") : new(); } }
        public UnityEngine.Object? m_loadExecuter => null;
    }
    internal sealed class AssetBundleLoadExecuter : UnityEngine.Object
    {
        internal record Info(string path, string hash, long size);
        public Dictionary<string, Info> m_fileInfo { get; } = new();
    }
    internal sealed class Plugin
    {
        public static Plugin Instance { get; } = new();
        public ImagePackage? Images;
        public Plugin Log => this;
        public void LogInfo(string msg) { }
        public void LogWarning(string msg)
        {
            if (msg is "MM_IMAGE_VERSION unavailable version" or "MM_BATTLE_LOADER unavailable loader") return;
            throw new Exception(msg);
        }
    }
}
