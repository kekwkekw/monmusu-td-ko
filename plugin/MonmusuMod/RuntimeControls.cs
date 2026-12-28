using BepInEx.Configuration;
using Il2CppInterop.Runtime;
using TMPro;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.UI;
using Utage;

namespace MonmusuMod;

internal static class RuntimeLanguage
{
    internal static bool Korean { get; private set; } = true;

    internal static void Initialize(bool korean)
    {
        Korean = korean;
        SyncImages();
    }

    internal static void SyncImages() =>
        RuntimeControls.Run("Images", () => ImageHooks.SetLanguage(Korean && RuntimeControls.Current.Images));

    internal static void Switch(bool korean)
    {
        if (korean == Korean) return;
        Korean = korean;
        var start = System.Diagnostics.Stopwatch.StartNew();
        RuntimeControls.Run("UI", UiLanguage.Refresh);
        long ui = start.ElapsedTicks;
        RuntimeControls.Run("Novel", NovelLanguage.Refresh);
        long novel = start.ElapsedTicks;
        SyncImages();
        start.Stop();
        static long Us(long ticks) => ticks * 1000000L / System.Diagnostics.Stopwatch.Frequency;
        Plugin.Instance.Log.LogInfo($"MM_LANGUAGE korean={korean} refresh_ms={start.ElapsedMilliseconds} ui_us={Us(ui)} novel_us={Us(novel-ui)} images_us={Us(start.ElapsedTicks-novel)}");
        RuntimeControls.Notify(korean ? "한국어  ·  F2" : "일본어 원문  ·  F2");
    }
}

internal readonly record struct Preferences(bool Korean, bool Toggle, bool Zoom, bool Capture, bool Images, int Rate,
    int Contrast, int Cg, UiWeightSettings Weight);

internal static class RuntimeControls
{
    static ConfigEntry<bool> korean = null!, toggle = null!, zoom = null!, capture = null!, images = null!;
    static ConfigEntry<int> rate = null!, contrast = null!, cg = null!;
    static ConfigEntry<int> mode = null!, face = null!, outline = null!, decorativeFace = null!,
        decorativeOutline = null!, plainFace = null!;
    static ConfigFile file = null!;
    static readonly HashSet<string> errors = new();
    internal static UtageScenarioMain? Scene { get; private set; }
    internal static bool Blocked { get; private set; }
    internal static bool Configured { get; private set; }
    internal static bool SessionOnly { get; private set; }
    internal static Preferences Saved { get; private set; } = new(true, true, true, true, true, 60, 1, -1, UiWeightSettings.Default);
    static Preferences ReadValues() => new(korean.Value, toggle.Value, zoom.Value, capture.Value, images.Value, rate.Value, contrast.Value, cg.Value,
        new UiWeightSettings(mode.Value, face.Value, outline.Value, decorativeFace.Value, decorativeOutline.Value, plainFace.Value));
    internal static Preferences Current { get; private set; } = Saved;
    internal static UiWeightSettings Weight => Current.Weight;
    internal static bool ZoomEnabled => Current.Zoom;
    internal static int Readability => Current.Contrast;
    internal static int CgTransparency => Current.Cg;
    internal static readonly int[] Rates = {0, 30, 60, 120, 240};
    static float lastToggle = -1;

    internal static void Configure(ConfigFile config)
    {
        file = config;
        korean = file.Bind("Translation", "KoreanAtStartup", true, "Start with Korean. F2 switches only the current session.");
        toggle = file.Bind("Translation", "ToggleHotkeyEnabled", true, "Enable F2 language switching.");
        zoom = file.Bind("Controls", "CgZoomEnabled", true, "Use wheel for scenario zoom instead of Utage wheel navigation.");
        images = file.Bind("Images", "Enabled", true, "Display translated artwork in Korean mode.");
        capture = file.Bind("Controls", "ScreenshotHotkeyEnabled", true, "Save a clean PNG with F12.");
        rate = file.Bind("General", "FrameRate", 60, new ConfigDescription("Frame limit outside battles and replays. 0 follows the game.",
            new AcceptableValueList<int>(Rates)));
        contrast = file.Bind("Dialogue", "Readability", 1, new ConfigDescription("0 original, 1 automatic, 2 high contrast.",
            new AcceptableValueRange<int>(0, 2)));
        cg = file.Bind("Dialogue", "CgTransparency", -1, new ConfigDescription("Event CG transparency in percent. -1 follows the native setting.",
            new AcceptableValueRange<int>(-1, 100)));
        var defaults = UiWeightSettings.Default;
        ConfigEntry<int> WeightEntry(string key, int value, int max, string description) =>
            file.Bind("UiWeight", key, value, new ConfigDescription(description, new AcceptableValueRange<int>(0, max)));
        mode = WeightEntry("Mode", defaults.Mode, 3, "Korean UI weight. 0 previous, 1 balanced, 2 strong, 3 custom.");
        face = WeightEntry("Face", defaults.Face, 45, "Custom general UI face dilate in hundredths.");
        outline = WeightEntry("Outline", defaults.Outline, 40, "Custom general UI outline width in hundredths.");
        decorativeFace = WeightEntry("DecorativeFace", defaults.DecorativeFace, 45, "Custom decorative UI face dilate in hundredths.");
        decorativeOutline = WeightEntry("DecorativeOutline", defaults.DecorativeOutline, 40, "Custom decorative UI outline width in hundredths.");
        plainFace = WeightEntry("PlainFace", defaults.PlainFace, 20, "Custom unoutlined UI face dilate in hundredths.");
        Current = Saved = ReadValues();
        Configured = true;
        RuntimeLanguage.Initialize(Current.Korean);
    }

    internal static void Bind(UtageScenarioMain view)
    {
        if (view == null || view.gameObject.scene.name != "AdvScene") return;
        Scene = view;
        Run("ZoomBind", () => ScenarioZoom.Bind(view));
    }

    internal static void Preview(Preferences value)
    {
        bool refresh = Weight != value.Weight;
        Current = value;
        RuntimeLanguage.SyncImages();
        if (refresh) Run("UiWeight", UiPresentation.RefreshWeight);
        FrameLimit.Update();
    }

    internal static bool Save(Preferences value)
    {
        SessionOnly = true;
        Saved = value;
        Preview(value);
        if (!Configured) return false;
        bool auto = file.SaveOnConfigSet;
        try
        {
            file.SaveOnConfigSet = false;
            korean.Value = value.Korean;
            toggle.Value = value.Toggle;
            zoom.Value = value.Zoom;
            capture.Value = value.Capture;
            images.Value = value.Images;
            rate.Value = value.Rate;
            contrast.Value = value.Contrast;
            cg.Value = value.Cg;
            mode.Value = value.Weight.Mode;
            face.Value = value.Weight.Face;
            outline.Value = value.Weight.Outline;
            decorativeFace.Value = value.Weight.DecorativeFace;
            decorativeOutline.Value = value.Weight.DecorativeOutline;
            plainFace.Value = value.Weight.PlainFace;
            file.Save();
            SessionOnly = false;
            return true;
        }
        catch (Exception ex)
        {
            if (errors.Add("Save" + ex.Message)) Plugin.Instance.Log.LogWarning("MM_CONFIG_SESSION_ONLY " + ex.Message);
            return false;
        }
        finally { file.SaveOnConfigSet = auto; }
    }

    internal static void Run(string name, Action work)
    {
        try { work(); }
        catch (Exception ex)
        {
            if (errors.Add(name + ex.Message)) Plugin.Instance.Log.LogWarning($"MM_CONTROL_FAILED {name}: {ex}");
        }
    }

    internal static void Notify(string message) => Run("Notice", () => ModMenu.Notify(message));

    static bool Typing()
    {
        var system = EventSystem.current;
        if (system == null) return false;
        var selected = system.currentSelectedGameObject;
        if (selected == null) return false;
        return selected.GetComponent(Il2CppType.Of<InputField>())?.TryCast<InputField>()?.isFocused == true ||
               selected.GetComponent(Il2CppType.Of<TMP_InputField>())?.TryCast<TMP_InputField>()?.isFocused == true;
    }

    internal static void InputFrame(ModControls host)
    {
        Blocked = true;
        if (!Application.isFocused || Typing()) return;
        if (Input.GetKeyDown(KeyCode.F1))
        {
            if (ModMenu.Opened) ModMenu.Close(false);
            else if (FrameLimit.BattleNeedsPause()) Notify("전투를 일시정지한 뒤 F1을 눌러 주세요");
            else ModMenu.Open();
            return;
        }
        if (ModMenu.Opened)
        {
            if (Input.GetKeyDown(KeyCode.Escape)) ModMenu.Close(false);
            return;
        }
        if (CleanCapture.Busy) return;
        Blocked = false;
        if (Current.Toggle && Input.GetKeyDown(KeyCode.F2) && Time.unscaledTime - lastToggle >= .15f)
        {
            lastToggle = Time.unscaledTime;
            RuntimeLanguage.Switch(!RuntimeLanguage.Korean);
        }
        if (Input.GetKeyDown(KeyCode.F3))
        {
            int next = Rates[(Array.IndexOf(Rates, Current.Rate) + 1) % Rates.Length];
            bool saved = Save(Current with { Rate = next });
            Notify((next == 0 ? "프레임 제한  ·  게임 기본" : $"비전투  ·  {next} FPS") + (saved ? "" : "  ·  이번 실행만"));
        }
        if (Current.Capture && Input.GetKeyDown(KeyCode.F12)) CleanCapture.Start(host);
        if (Scene == null || !Scene.isActiveAndEnabled || Scene.m_engine == null) return;
        var engine = Scene.m_engine;
        var ui = engine.UiManager;
        if (ui == null || engine.SelectionManager == null || engine.SelectionManager.IsShowing || engine.SelectionManager.IsWaitInput) return;
        if (ui.Status == AdvUiManager.UiStatus.Backlog)
        {
            if (Input.GetKeyDown(KeyCode.DownArrow)) ui.TryCast<AdvUguiManager>()?.backLog?.OnTapBack();
            return;
        }
        if (ui.Status == AdvUiManager.UiStatus.HideMessageWindow ||
            (ui.Status == AdvUiManager.UiStatus.Default && !ui.IsShowingMessageWindow))
        {
            if (Input.GetKeyDown(KeyCode.Space))
            {
                ui.ChangeStatus(AdvUiManager.UiStatus.Default);
                if (!ui.IsShowingMessageWindow) ui.ShowMessageWindow();
            }
            return;
        }
        if (ui.Status != AdvUiManager.UiStatus.Default) return;
        if (Input.GetKeyDown(KeyCode.Space)) ui.ChangeStatus(AdvUiManager.UiStatus.HideMessageWindow);
        if (Input.GetKeyDown(KeyCode.UpArrow) && DialogueView.Window != null) DialogueView.Window.OnTapBackLog();
        if (Input.GetKeyDown(KeyCode.A) && Scene.m_checkAuto != null)
            Scene.m_checkAuto.isOn = !Scene.m_checkAuto.isOn;
    }
}

public sealed class ModControls : MonoBehaviour
{
    public ModControls(IntPtr pointer) : base(pointer) { }
    public void OnGUI() => ScenarioZoom.ObserveMouseDown();
    public void Update()
    {
        RuntimeControls.Run("FrameRate", FrameLimit.Update);
        RuntimeControls.Run("HomeOptions", HomeOptions.Tick);
        RuntimeControls.Run("OptionArt", OptionArt.Prime);
        RuntimeControls.Run("Settings", ModMenu.Tick);
        RuntimeControls.Run("Inputs", () => RuntimeControls.InputFrame(this));
        RuntimeControls.Run("Title", WindowTitle.Tick);
        RuntimeControls.Run("UIRefresh", UiLanguage.Tick);
        RuntimeControls.Run("Zoom", ScenarioZoom.Update);
        CleanCapture.Watchdog();
    }
    public void LateUpdate()
    {
        RuntimeControls.Run("ZoomLate", ScenarioZoom.LateUpdate);
        RuntimeControls.Run("Readability", DialogueView.Tick);
        RuntimeControls.Run("History", NovelLanguage.SyncHistory);
    }
    public void OnDisable()
    {
        RuntimeControls.Run("FrameRateRestore", FrameLimit.Restore);
        RuntimeControls.Run("CaptureRestore", CleanCapture.Restore);
        RuntimeControls.Run("ZoomRestore", ScenarioZoom.Reset);
        RuntimeControls.Run("DialogueRestore", DialogueView.Restore);
        RuntimeControls.Run("TitleRestore", WindowTitle.Restore);
    }
}

internal static class FrameLimit
{
    static SceneChanger? changer;
    static GameScene? battle;
    static bool primeActions;
    static SceneType currentScene;
    static int nextProbe;
    static bool inTransition;
    internal static bool Ready { get; set; }
    internal static bool SkillDisplayReady { get; set; }
    internal static bool CanReadImages { get; private set; }
    static int? applied;
    static int native, vsync;
    static float next, sampleStart;
    static int frames;
    static bool report;
    public static int Measured { get; private set; }

    // Inspect the game's own pause page only on the shortcut edge. The mod
    // never changes the game's time, speed buttons, or pause state.
    internal static bool BattleActive => battle != null && battle.isActiveAndEnabled;
    internal static bool BattleNeedsPause()
    {
        if (!BattleActive) return false;
        var pageType = battle!.IsReplay ? Il2CppType.Of<cReplayPausePage>() : Il2CppType.Of<cPausePage>();
        foreach (var obj in Resources.FindObjectsOfTypeAll(pageType))
        {
            var page = obj?.TryCast<WindowPage>();
            if (page != null && page.isActiveAndEnabled && !page.m_isStartClosing &&
                !page.m_isClosing && !page.m_isHideBehind && !page.m_isHideBehindAll) return false;
        }
        return true;
    }

    static void RestartSample()
    {
        Measured = 0;
        sampleStart = Time.unscaledTime;
        frames = Time.frameCount;
        report = true;
    }

    // ActBootAction is shared by live battles and replays. Release both
    // settings before the game starts the coroutine, regardless of focus.
    public static void BattleBoot(GameScene __instance)
    {
        CanReadImages = false;
        battle = __instance;
        primeActions = true;
        RestartSample();
        RuntimeControls.Run("FrameRateBattle", () =>
        {
            Restore();
            Plugin.Instance.Log.LogInfo($"MM_FPS_SCENE battle_boot frame={Time.frameCount} target={Application.targetFrameRate} vsync={QualitySettings.vSyncCount}");
        });
    }

    // Do not call a singleton getter that might create a manager at startup.
    // Only search until we have the live scene controller. Transition methods
    // can be inlined on IL2CPP, so observe the actual controller state.
    static bool OutsideBattle()
    {
        if (!Ready) return false;
        if (changer == null)
        {
            if (Time.frameCount < nextProbe) return false;
            nextProbe = Time.frameCount + 60;
            foreach (var obj in Resources.FindObjectsOfTypeAll(Il2CppType.Of<SceneChanger>()))
            {
                var candidate = obj?.TryCast<SceneChanger>();
                if (candidate == null || !candidate.isActiveAndEnabled) continue;
                changer = candidate;
                break;
            }
            if (changer == null) return false;
        }
        bool changing = changer.IsChanging || changer.m_isSceneLoading;
        if (changing)
        {
            if (!inTransition)
            {
                RestartSample();
                Plugin.Instance.Log.LogInfo($"MM_FPS_SCENE leaving={currentScene} frame={Time.frameCount}");
            }
            inTransition = true;
            return false;
        }
        var scene = changer.GetNowScene();
        if (scene == null) return false;
        var kind = scene.SceneType;
        if (inTransition || currentScene != kind)
        {
            currentScene = kind;
            inTransition = false;
            Plugin.Instance.Log.LogInfo($"MM_FPS_SCENE settled={kind} frame={Time.frameCount} target={Application.targetFrameRate}");
            RestartSample();
        }
        // A battle can remain alive under a pushed scenario or results page.
        return battle == null && kind is SceneType.Home or SceneType.Title or SceneType.Scenario or SceneType.Sugoroku;
    }

    public static void Restore()
    {
        if (applied.HasValue) Apply(0, Time.unscaledTime);
    }

    // 150 frames must be displayed as 5 seconds even in a 60/120/240 FPS menu.
    // The presenter truncates to an integer, so restoring the denominator has
    // to happen before formatting. Only the outermost call owns the change.
    public static void BeginSkillDisplay(out int __state)
    {
        __state = 0;
        if (battle != null || applied is not int target || native <= 0 || native == target ||
            Application.targetFrameRate != target) return;
        __state = target;
        Application.targetFrameRate = native;
    }

    // Harmony runs this on both success and exception, before the next frame.
    public static void EndSkillDisplay(int __state)
    {
        if (__state > 0 && applied == __state && Application.targetFrameRate == native)
            Application.targetFrameRate = __state;
    }

    public static void Update()
    {
        float now = Time.unscaledTime;
        int requested;
        CanReadImages = false;
        try
        {
            CanReadImages = Application.isFocused && OutsideBattle();
            if (primeActions && battle != null && battle.m_PlayerActionView is { } actions &&
                actions != null && actions.m_MoveButton != null && actions.m_EvacuateButton != null)
            {
                primeActions = false;
                RuntimeControls.Run("BattleButtons", () => BattleVisuals.Prime(actions));
            }
            requested = CanReadImages && SkillDisplayReady ? RuntimeControls.Current.Rate : 0;
        }
        catch
        {
            Restore();
            throw;
        }
        if (!inTransition && now - sampleStart >= 1f)
        {
            Measured = (int)Math.Round((Time.frameCount - frames) / (now - sampleStart));
            frames = Time.frameCount;
            sampleStart = now;
            if (report)
            {
                Plugin.Instance.Log.LogInfo($"MM_FPS_SAMPLE target={Application.targetFrameRate} measured={Measured} vsync={QualitySettings.vSyncCount}");
                report = false;
            }
        }
        if (requested == (applied ?? 0) && now < next) return;
        Apply(requested, now);
    }

    static void Apply(int requested, float now)
    {
        next = now + .5f;
        if (requested == 0 && !applied.HasValue) return;
        int current = Application.targetFrameRate;
        int sync = QualitySettings.vSyncCount;
        if (!applied.HasValue || current != applied.Value) native = current;
        if (!applied.HasValue || sync != 0) vsync = sync;
        int target = requested == 0 ? native : requested;
        int interval = requested == 0 ? vsync : 0;
        if (sync != interval) QualitySettings.vSyncCount = interval;
        if (current != target) Application.targetFrameRate = target;
        if (requested != (applied ?? 0))
        {
            Plugin.Instance.Log.LogInfo($"MM_FPS requested={requested} target={Application.targetFrameRate} native={native} vsync={QualitySettings.vSyncCount}");
            RestartSample();
        }
        applied = requested > 0 ? requested : null;
    }
}
