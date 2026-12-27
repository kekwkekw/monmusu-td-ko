using UnityEngine;
using UnityEngine.UI;
using Utage;

namespace MonmusuMod;

// Keep Utage's view active. Its wired controls still handle edits, and its
// normal Back action writes the system file and resumes the paused story.
internal sealed class ScenarioOptions
{
    readonly UtageUguiConfig source;
    readonly CanvasGroup group;
    readonly Slider[] sliders;
    readonly Toggle[] toggles;
    readonly UguiToggleGroupIndexed voice;
    readonly float[] initialSliders;
    readonly int[] initialChoices;
    readonly float alpha;
    readonly bool interactable, blocksRaycasts;

    internal static bool Visible(UtageUguiConfig? source) =>
        source != null && source.isActiveAndEnabled &&
        source.status is not (UguiView.Status.Opening or UguiView.Status.Closing or UguiView.Status.Closed);

    internal ScenarioOptions(UtageUguiConfig source)
    {
        this.source = source;
        group = source.CanvasGroup;
        alpha = group.alpha;
        interactable = group.interactable;
        blocksRaycasts = group.blocksRaycasts;
        sliders = new[]
        {
            source.sliderMessageSpeed, source.sliderAutoBrPageSpeed, source.sliderMessageWindowTransparency,
            source.sliderSoundMasterVolume, source.sliderBgmVolume, source.sliderSeVolume,
            source.sliderAmbienceVolume, source.sliderVoiceVolume
        };
        toggles = new[]
        {
            source.checkSkipUnread, source.checkStopSkipInSelection, source.checkMouseWheel, source.checkFullscreen
        };
        voice = source.radioButtonsVoiceStopType;
        initialSliders = Enumerable.Range(0, sliders.Length).Select(ReadSlider).ToArray();
        initialChoices = Enumerable.Range(0, toggles.Length + 1).Select(ReadChoice).ToArray();
    }

    internal void HideOriginal()
    {
        group.alpha = 0;
        group.interactable = false;
        group.blocksRaycasts = false;
    }

    internal void Restore()
    {
        if (group == null) return;
        group.alpha = alpha;
        group.interactable = interactable;
        group.blocksRaycasts = blocksRaycasts;
    }

    internal float ReadSlider(int i) => sliders[i].normalizedValue;
    internal void SetSlider(int i, float normalized) => sliders[i].normalizedValue = Mathf.Clamp01(normalized);
    internal int ReadChoice(int i) => i == toggles.Length ? voice.CurrentIndex : toggles[i].isOn ? 1 : 0;

    internal void SetChoice(int i, int option)
    {
        if (i != toggles.Length)
        {
            toggles[i].isOn = option != 0;
            return;
        }
        // The indexed group is bound to the int handler. Its children have
        // obsolete serialized Toggle arguments. 0 = next voice, 1 = click.
        voice.CurrentIndex = option;
        if ((int)source.Config.VoiceStopType != option) source.OnTapRadioButtonVoiceStopType(option);
    }

    internal void Defaults() => source.OnTapInitDefaultAll();

    internal void Close(bool save, bool title = false)
    {
        Restore();
        if (!Visible(source)) return;
        if (!save)
        {
            for (int i = 0; i < initialSliders.Length; i++)
                if (!Mathf.Approximately(ReadSlider(i), initialSliders[i])) SetSlider(i, initialSliders[i]);
            for (int i = 0; i < initialChoices.Length; i++)
                if (ReadChoice(i) != initialChoices[i]) SetChoice(i, initialChoices[i]);
        }
        if (title) source.OnTapBackTitle();
        else source.OnTapBack();
    }
}
