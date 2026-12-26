namespace MonmusuMod;

// The config and menu use hundredths of a TMP SDF unit, not screen pixels.
// Presets leave the five last-edited custom values intact.
internal readonly record struct UiWeightSettings(int Mode, int Face, int Outline,
    int DecorativeFace, int DecorativeOutline, int PlainFace)
{
    internal static readonly UiWeightSettings Default = new(1, 36, 36, 31, 31, 8);
    static readonly UiWeightSettings Strong = new(2, 40, 36, 35, 33, 10);

    // Kurokane's 44 pt atlas casts a longer shadow than Maple at 60 pt.
    // Limit compensation to the bordered presets and leave custom values alone.
    internal bool TuneShadow(bool decorative, float width) =>
        decorative && width > 0 && Mode is 1 or 2;

    internal (float Face, float Outline) Resolve(float face, float outline, bool decorative)
    {
        if (Mode == 0) return (face, outline);
        var values = Mode switch { 2 => Strong, 3 => this, _ => Default };
        if (outline <= 0f) return (values.PlainFace / 100f, 0f);
        if (decorative) return (values.DecorativeFace / 100f, values.DecorativeOutline / 100f);
        // Retain the lighter proportions of the game's thin (e.g. white _07)
        // presets. Custom mode sets absolute values for all outlined labels.
        float scale = Mode != 3 && outline < .26f ? outline / .26f : 1;
        return (values.Face * scale / 100f, values.Outline * scale / 100f);
    }
}
