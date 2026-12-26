using Il2CppInterop.Runtime;
using UnityEngine;
using UnityEngine.UI;
using Utage;

namespace MonmusuMod;

// AdvScene has one window for both regular text and CG. Its background
// CanvasGroup is a sibling of the labels, so their fade and reveal stay native.
internal static class DialogueView
{
    public static AdvUguiMessageWindow? Window { get; private set; }
    static CanvasGroup? background;
    static AdvGraphicLayer? animated;
    static Stroke? body, speaker;
    static float? overrideAlpha;
    static (bool Cg, bool Contrast, int Transparency)? reported;

    public static void Bind(AdvUguiMessageWindow instance)
    {
        if (instance == null || instance == Window || instance.gameObject.scene.name != "AdvScene") return;
        Restore();
        Window = instance;
        background = instance.translateMessageWindowRoot;
        animated = instance.Engine.GraphicManager?.FindLayer("layer_R18");
        body = new Stroke(instance.Text, new Color(1f, .975f, .925f, .8f));
        speaker = new Stroke(instance.nameText, new Color(.14f, .083f, .063f, 1f), name: true);
        reported = null;
    }

    public static void Tick()
    {
        var window = Window;
        if (window == null || !window.isActiveAndEnabled || background == null)
        {
            if (reported.HasValue) Restore();
            return;
        }
        // BgEvent drives IsEventMode. Animated scenes instead draw regular
        // character commands on layer_R18, sometimes after a normal dialogue.
        var graphics = window.Engine.GraphicManager;
        bool cg = (graphics != null && graphics.IsEventMode) ||
                  (animated != null && animated.isActiveAndEnabled && animated.CurrentGraphics?.Count > 0);
        int requested = cg ? RuntimeControls.CgTransparency : -1;
        if (requested >= 0)
        {
            float alpha = 1f - requested / 100f;
            if (background.alpha != alpha) background.alpha = alpha;
            overrideAlpha = alpha;
        }
        else RestoreAlpha();

        float opacity = background.alpha;
        bool contrast = RuntimeControls.Readability == 2 ||
                        (RuntimeControls.Readability == 1 && opacity <= .5f);
        body?.Apply(contrast);
        speaker?.Apply(contrast);
        var state = (cg, contrast, requested);
        if (reported == state) return;
        reported = state;
        Plugin.Instance.Log.LogInfo($"MM_DIALOGUE cg={cg} override={requested} alpha={opacity:F2} contrast={contrast} body={body?.Enabled} name={speaker?.Enabled}");
    }

    static void RestoreAlpha()
    {
        // A user may have moved the native slider while a CG was displayed.
        if (overrideAlpha.HasValue && background != null && background.alpha == overrideAlpha.Value &&
            Window != null && Window.Engine != null && Window.Engine.Config != null)
            background.alpha = Window.Engine.Config.MessageWindowAlpha;
        overrideAlpha = null;
    }

    internal static void Restore()
    {
        RestoreAlpha();
        body?.Apply(false);
        speaker?.Apply(false);
        reported = null;
    }

    // Both labels already carry Utage's own disabled mesh effect. Outline the
    // dark body in ivory. The name needs a brighter fill as well as an edge
    // when the panel is transparent. Leave fades and glyph reveal to Utage.
    sealed class Stroke
    {
        readonly UguiRichOutline? effect;
        readonly Text? nameLabel;
        readonly Color stroke;
        bool applied, wasEnabled;
        Color original, originalFace;
        Vector2 distance;
        FontStyle originalStyle;

        public Stroke(Text? label, Color color, bool name = false)
        {
            if (label != null)
                effect = label.GetComponent(Il2CppType.Of<UguiRichOutline>())?.TryCast<UguiRichOutline>();
            if (name) nameLabel = label;
            stroke = color;
        }

        public bool Enabled => effect != null && effect.enabled;

        public void Apply(bool enable)
        {
            if (applied == enable || effect == null) return;
            if (enable)
            {
                wasEnabled = effect.enabled;
                original = effect.effectColor;
                if (nameLabel != null)
                {
                    distance = effect.effectDistance;
                    originalFace = nameLabel.color;
                    originalStyle = nameLabel.fontStyle;
                    nameLabel.fontStyle = originalStyle | FontStyle.Bold;
                    nameLabel.color = new Color(1f, .965f, .855f, originalFace.a);
                    effect.effectDistance = new Vector2(1.9f, -1.9f);
                }
                effect.effectColor = stroke;
                effect.enabled = true;
            }
            else
            {
                effect.enabled = wasEnabled;
                effect.effectColor = original;
                if (nameLabel != null)
                {
                    effect.effectDistance = distance;
                    originalFace.a = nameLabel.color.a;
                    nameLabel.color = originalFace;
                    nameLabel.fontStyle = originalStyle;
                }
            }
            applied = enable;
        }
    }
}
