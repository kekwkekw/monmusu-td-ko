using BepInEx;
using BepInEx.Unity.IL2CPP;
using HarmonyLib;
using MonmusuMod.Core;
using System.Net.Http;
using System.Reflection;
using Utage;
using UnityEngine;
using UnityEngine.UI;
using TMPro;

namespace MonmusuMod;

[BepInPlugin(Guid, "Monmusu Korean Translation", PluginVersion)]
[BepInProcess("monster_musume_tdx.exe")]
public sealed class Plugin : BasePlugin
{
    public const string Guid = "kekwkekw.monmusu.ko";
    const string PluginVersion = "0.9.12";
    internal static Plugin Instance { get; private set; } = null!;
    TranslationPackage? package;
    internal TranslationPackage? Package => Volatile.Read(ref package);
    internal NovelSession Novels { get; private set; } = null!;
    internal ImagePackage? Images { get; private set; }
    internal KoreanFont Fonts { get; private set; } = null!;
    internal KoreanFont NovelBodyFonts { get; private set; } = null!;
    internal KoreanFont MenuFonts { get; private set; } = null!;
    internal KoreanFont DecorativeFonts { get; private set; } = null!;
    internal bool LogUnmatched { get; private set; }
    readonly List<Harmony> installed = new();
    Harmony? harmony;
    int hookCount, attemptedGroups;

    T Setting<T>(string section, string key, T fallback, string description)
    {
        try { return Config.Bind(section, key, fallback, description).Value; }
        catch (Exception ex)
        {
            Log.LogWarning($"MM_CONFIG_DEFAULT {section}.{key}: {ex.Message}");
            return fallback;
        }
    }

    public override void Load()
    {
        Instance = this;
        bool auto = Config.SaveOnConfigSet;
        try
        {
            // Bind reads the existing entries without attempting a write per key.
            Config.SaveOnConfigSet = false;
            LoadConfigured(auto);
        }
        finally { Config.SaveOnConfigSet = auto; }
    }

    void LoadConfigured(bool auto)
    {
        if (!Setting("General", "Enabled", true, "Enable reviewed scenario translations at game startup.")) return;
        string pluginRoot = Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location)!;
        string data = Setting("Translation", "DataDirectory", "data", "Reviewed runtime package directory, relative to this plugin folder.");
        string cache = Path.Combine(Paths.CachePath, "MonmusuMod", "artwork-v2");
        string cdn = Setting("Translation", "CdnBaseUrl", "https://raw.githubusercontent.com/kekwkekw/monmusu-td-ko/main/translations/ko/", "Public HTTPS directory containing manifest.json; empty uses bundled/local data.");
        string fontName = Setting("Font", "Family", "Malgun Gothic", "Installed Unity dynamic font family used for Korean scenario text.");
        string fontBundle = Setting("Font", "TmpBundle", "fonts/rhr-bold-ui.bundle", "Bundled TMP font bundle, relative to this plugin folder.");
        string novelBodyBundle = Setting("Font", "NovelBodyBundle", "fonts/rhr-medium-novel.bundle", "Optional embedded Unity Font bundle for Korean Novel body and backlog.");
        string menuBundle = Setting("Font", "MenuBundle", "fonts/rhr-bold-novel.bundle", "Optional embedded bold Unity font for the mod menu and Config button.");
        string decorativeBundle = Setting("Font", "DecorativeTmpBundle", "fonts/maple-bold-ui.bundle", "Optional Korean TMP fallback for original Kurokane decorative labels.");
        bool useFont = Setting("Font", "Enabled", true, "Apply Korean fonts to translated Text/TMP labels containing Hangul.");
        string localImages = Setting("Images", "LocalDirectory", "", "Optional explicitly installed local image preview catalog; empty uses the verified CDN package images.");
        LogUnmatched = Setting("Diagnostics", "LogUnmatchedGrids", false, "Log encountered grid names without translations for runtime diagnosis.");
        try
        {
            string bundled = Path.IsPathRooted(data) ? data : Path.Combine(pluginRoot, data);
            Uri? cdnUri = null;
            if (!string.IsNullOrWhiteSpace(cdn))
            {
                try { cdnUri = PackageCache.ValidateBase(new Uri(cdn)); }
                catch (Exception ex) { Log.LogWarning("MM_CDN_DISABLED; invalid URL: " + ex.Message); }
            }
            var cdnClient = cdnUri == null ? null : PackageEdition.CreateClient();
            var edition = new PackageEdition(bundled, cache, cdnClient, cdnUri,
                msg => Log.LogInfo(msg), msg => Log.LogWarning(msg), ModMenu.RequestUpdateNotice);
            package = edition.Package;
            if (edition.RemoteEnabled)
                _ = Task.Run(async () =>
                {
                    try
                    {
                        if (await edition.Next.ConfigureAwait(false) != null)
                            CacheMaintenance.Trim(cache, edition.Package, msg => Log.LogInfo(msg), cdnUri);
                    }
                    catch (Exception ex) { Log.LogWarning("MM_CACHE_TRIM_SKIPPED " + ex.Message); }
                });
            Log.LogInfo($"MM_EDITION package={package.Identity} cdn_enabled={edition.RemoteEnabled}");
            Novels = new NovelSession(package, edition.ReadAsync, msg => Log.LogInfo(msg));
            Fonts = new KoreanFont(fontName, Path.IsPathRooted(fontBundle) ? fontBundle : Path.Combine(pluginRoot, fontBundle), useFont, msg => Log.LogInfo(msg), msg => Log.LogWarning(msg));
            NovelBodyFonts = string.IsNullOrWhiteSpace(novelBodyBundle) ? Fonts : new KoreanFont(fontName, "", useFont,
                msg => Log.LogInfo(msg), msg => Log.LogWarning(msg), Path.Combine(pluginRoot, novelBodyBundle));
            MenuFonts = string.IsNullOrWhiteSpace(menuBundle) || menuBundle == novelBodyBundle ? NovelBodyFonts :
                new KoreanFont(fontName, "", useFont, msg => Log.LogInfo(msg), msg => Log.LogWarning(msg), Path.Combine(pluginRoot, menuBundle));
            DecorativeFonts = string.IsNullOrWhiteSpace(decorativeBundle) ? Fonts : new KoreanFont(fontName,
                Path.IsPathRooted(decorativeBundle) ? decorativeBundle : Path.Combine(pluginRoot, decorativeBundle), useFont,
                msg => Log.LogInfo(msg), msg => Log.LogWarning(msg), globalFallback: false);
            Images = package.Images;
            if (!string.IsNullOrWhiteSpace(localImages))
            {
                try
                {
                    string imageRoot = Path.IsPathRooted(localImages) ? localImages : Path.Combine(pluginRoot, localImages);
                    var catalog = ImageCatalog.Parse(File.ReadAllBytes(Path.Combine(imageRoot, "images.json")), localPreview: true);
                    Images = new ImagePackage(imageRoot, catalog, catalog.Entries.GroupBy(e => e.File)
                        .Select(g => new FileEntry { Path = g.Key, Sha256 = g.First().Sha256 }).ToArray());
                    Log.LogInfo($"MM_IMAGES_LOCAL_PREVIEW schema={catalog.Schema} directory={Path.GetFileName(imageRoot)} version={catalog.AssetVersion}");
                }
                catch (Exception ex) { Log.LogWarning("MM_IMAGES_LOCAL_FAILED; keeping package images: " + ex.Message); }
            }
            RuntimeControls.Run("Config", () => RuntimeControls.Configure(Config));
            if (auto && RuntimeControls.Configured) RuntimeControls.Run("ConfigSave", Config.Save);
            Install("Novel", InstallNovel);
            Install("ScenarioSettings", InstallScenarioSettings);
            foreach (string method in new[] { "Preload", "PreloadBeforeTitle" })
                Install("Master." + method, () => PatchTo(MasterHooks.ResolvePreload(method), "MoveNext",
                    typeof(MasterHooks), null, nameof(MasterHooks.PreloadReady)));
            Install("LegacyUI", InstallLegacyUI);
            Install("TmpUI", InstallTmpUI);
            MasterHooks.DisplayEnabled = legacyReady && tmpReady;
            Install("StatusPrefix", InstallStatusPrefix);
            Install("UiWeight", InstallWeight);
            Install("Images", InstallImages);
            Install("BattleVisuals", InstallBattleVisuals);
            Install("ScenarioZoom", InstallZoom);
            Install("ModMenu", InstallMenu);
            Install("BattleBoundary", InstallBoundary);
            Install("SkillDisplay", InstallSkillDisplay);
            if (installed.Count == 0) throw new InvalidOperationException("No hook groups could be installed");
            try { AddComponent<ModControls>(); }
            catch (Exception ex)
            {
                ModMenu.Ready = ScenarioZoom.Ready = FrameLimit.Ready = false;
                Log.LogWarning("MM_CONTROLS_DISABLED " + ex.Message);
            }
            Log.LogInfo($"MM_READY version={PluginVersion} package={package.Identity} scenarios={package.Manifest.Scenarios.Count} loaded_scenarios={Novels.LoadedCount} rows={package.RowCount} names={package.NameCount} ui={package.MasterUi.UiCount} master={package.MasterUi.MasterCount} hooks={hookCount} groups={installed.Count}/{attemptedGroups}");
            Log.LogInfo("MM_DIAGNOSTICS: MM_GRID records source matching; MM_FONT_READY records Korean font initialization. Visual/voice checks are recorded separately.");
            RuntimeControls.Run("OtherTranslators", () =>
            {
                var options = new EnumerationOptions { RecurseSubdirectories = true, IgnoreInaccessible = true,
                    AttributesToSkip = FileAttributes.ReparsePoint };
                if (Directory.EnumerateFiles(Paths.PluginPath, "XUnity.AutoTranslator*.dll", options).Any())
                    Log.LogWarning("MM_OTHER_TRANSLATOR: XUnity AutoTranslator is installed. Its configuration was not modified.");
            });
        }
        catch (Exception ex)
        {
            foreach (var owner in installed) RuntimeControls.Run("StartupRollback", owner.UnpatchSelf);
            if (ex is UnsupportedSchemaException) Log.LogWarning("MM_UPDATE_REQUIRED " + ex.Message);
            Log.LogError("MM_STARTUP_FAILED: " + ex);
        }
    }

    // A game update can invalidate one group while the other adapters still work.
    void Install(string group, Action install)
    {
        attemptedGroups++;
        int before = hookCount;
        harmony = new Harmony(Guid + "." + group);
        try
        {
            install();
            installed.Add(harmony);
        }
        catch (Exception ex)
        {
            RuntimeControls.Run("Unpatch." + group, harmony.UnpatchSelf);
            hookCount = before;
            Log.LogError($"MM_HOOK_GROUP_FAILED group={group}: {ex}");
        }
    }

    void InstallNovel()
    {
        // Explicit signatures checked against the installed game's interop assemblies.
        var groups = typeof(Il2CppSystem.Collections.Generic.Dictionary<StoryData, Il2CppSystem.Collections.Generic.Dictionary<StoryData, StoryData>>);
        var callback = typeof(Il2CppSystem.Action<StoryData>);
        Patch(typeof(StoryDataBase), "PlayStoryAdv", nameof(Hooks.StoryStarting), null, typeof(StoryData), groups, callback);
        Patch(typeof(AdvScene), "ActBootAction", nameof(Hooks.SceneBooting), null, typeof(string));
        Patch(typeof(AdvChapterData), "BootInit", nameof(Hooks.ChapterStarting), null, typeof(AdvSettingDataManager));
        Patch(typeof(AdvScenarioData), "Init", nameof(Hooks.ScenarioStarting), null, typeof(AdvSettingDataManager));
        Patch(typeof(AdvImportScenarioSheet), "CreateCommandList", nameof(Hooks.BeforeCommands), null, typeof(AdvSettingDataManager));
        Patch(typeof(AdvUguiMessageWindow), "OnTextChanged", null, nameof(Hooks.MessageChanged), typeof(AdvMessageWindow));
        Patch(typeof(AdvUguiBacklog), "Init", null, nameof(Hooks.BacklogReady), typeof(AdvBacklog));
        Patch(typeof(AdvUguiSelection), "Init", null, nameof(Hooks.SelectionReady), typeof(AdvSelection), typeof(Il2CppSystem.Action<AdvUguiSelection>));
        Patch(typeof(UguiNovelText), "set_LengthOfView", nameof(Hooks.Reveal), null, typeof(int));
    }

    void InstallBoundary()
    {
        PatchTo(typeof(GameScene), "ActBootAction", typeof(FrameLimit), nameof(FrameLimit.BattleBoot), null, typeof(string));
        FrameLimit.Ready = true;
    }

    void InstallSkillDisplay()
    {
        // These synchronous presenters convert skill frames to whole seconds
        // using the current target FPS. Do not intercept Skill or battle logic.
        SkillDisplay(typeof(cUnitSkillDialog), "SetupSkill", typeof(PlayerData));
        SkillDisplay(typeof(cUnitSkillView), "Setup", typeof(PlayerData));
        SkillDisplay(typeof(cUnitSkillView), "Setup", typeof(Skill), typeof(PlayerData));
        SkillDisplay(typeof(ExSkillDialog), "Setup", typeof(PlayerData));
        SkillDisplay(typeof(ExSkillDialog), "SetupSkillChangeView", typeof(PlayerData), typeof(bool));
        SkillDisplay(typeof(ExSkillDialog), "SetupEnhanceView", typeof(PlayerData), typeof(int));
        SkillDisplay(typeof(BomStatusView), "Setup", typeof(PlayerData));
        FrameLimit.SkillDisplayReady = true;
    }

    void SkillDisplay(Type type, string method, params Type[] arguments)
    {
        var target = AccessTools.DeclaredMethod(type, method, arguments) ?? throw new MissingMethodException(type.FullName, method);
        harmony!.Patch(target,
            prefix: new HarmonyMethod(typeof(FrameLimit), nameof(FrameLimit.BeginSkillDisplay)),
            finalizer: new HarmonyMethod(typeof(FrameLimit), nameof(FrameLimit.EndSkillDisplay)));
        hookCount++;
        Log.LogInfo($"MM_HOOK {type.FullName}.{method} (skill display)");
    }

    void InstallZoom()
    {
        PatchTo(typeof(InputUtil), "IsInputScrollWheelUp", typeof(ScenarioZoom), nameof(ScenarioZoom.Wheel), null);
        PatchTo(typeof(InputUtil), "IsInputScrollWheelDown", typeof(ScenarioZoom), nameof(ScenarioZoom.Wheel), null);
        ScenarioZoom.Ready = true;
    }

    void InstallMenu()
    {
        PatchTo(typeof(UnityEngine.EventSystems.EventSystem), "RaycastAll", typeof(ModMenu), nameof(ModMenu.ModalInput), null,
            typeof(UnityEngine.EventSystems.PointerEventData), typeof(Il2CppSystem.Collections.Generic.List<UnityEngine.EventSystems.RaycastResult>));
        ModMenu.Ready = true;
    }

    void InstallScenarioSettings()
    {
        Patch(typeof(AdvSystemSaveData), "Init", nameof(Hooks.BeforeSystemLoad), null, typeof(AdvEngine));
        Patch(typeof(UtageScenarioMain), "OnOpen", null, nameof(Hooks.ScenarioOpened));
    }

    bool legacyReady, tmpReady;
    void InstallLegacyUI()
    {
        PatchTo(typeof(Text), "set_text", typeof(UiHooks), nameof(UiHooks.LegacySet), nameof(UiHooks.LegacyReady), typeof(string));
        PatchTo(typeof(Text), "OnEnable", typeof(UiHooks), null, nameof(UiHooks.LegacyReady));
        PatchTo(typeof(Text), "OnPopulateMesh", typeof(UiHooks), nameof(UiHooks.LegacyReady), null, typeof(VertexHelper));
        legacyReady = true;
    }

    void InstallTmpUI()
    {
        PatchTo(typeof(TMP_Text), "set_text", typeof(UiHooks), nameof(UiHooks.TmpSet), nameof(UiHooks.TmpReady), typeof(string));
        PatchTo(typeof(TextMeshProUGUI), "OnEnable", typeof(UiHooks), null, nameof(UiHooks.TmpReady));
        PatchTo(typeof(TextMeshProUGUI), "OnPreRenderCanvas", typeof(UiHooks), nameof(UiHooks.TmpReady), null);
        tmpReady = true;
    }

    void InstallStatusPrefix()
    {
        PatchTo(typeof(cUnitStatusDialog), "Setup", typeof(UiHooks), nameof(UiHooks.StatusStarting), null, typeof(int));
        PatchTo(typeof(cUnitStatusDialog), "Setup", typeof(UiHooks), nameof(UiHooks.StatusStarting), null, typeof(PlayerData));
    }

    void InstallWeight()
    {
        PatchTo(typeof(TMP_SubMeshUI), "UpdateMaterial", typeof(UiWeight), null, nameof(UiWeight.MaterialReady));
        UiWeight.Ready = true;
    }

    void InstallBattleVisuals()
    {
        PatchTo(typeof(TextMeshPro), "OnEnable", typeof(BattleVisuals), null, nameof(BattleVisuals.WorldText));
        PatchTo(typeof(BattleObject), "CreatePointer", typeof(BattleVisuals), null, nameof(BattleVisuals.Target));
        PatchTo(typeof(BattleObject), "CreateEnemyTargetPointer", typeof(BattleVisuals), null, nameof(BattleVisuals.Enemy));
        PatchTo(typeof(CharacterGraspIcon), "Setup", typeof(BattleVisuals), null, nameof(BattleVisuals.Held));
    }

    void InstallImages()
    {
        PatchTo(typeof(Image), "set_sprite", typeof(ImageHooks), null, nameof(ImageHooks.BaseChanged), typeof(Sprite));
        PatchTo(typeof(Image), "set_overrideSprite", typeof(ImageHooks), null, nameof(ImageHooks.OverrideChanged), typeof(Sprite));
        PatchTo(typeof(Image), "OnEnable", typeof(ImageHooks), null, nameof(ImageHooks.EnableImage));
        PatchTo(typeof(RawImage), "set_texture", typeof(ImageHooks), null, nameof(ImageHooks.TextureChanged), typeof(Texture));
        PatchTo(typeof(RawImage), "set_uvRect", typeof(ImageHooks), null, nameof(ImageHooks.UvChanged), typeof(Rect));
        PatchTo(typeof(MaskableGraphic), "OnEnable", typeof(ImageHooks), null, nameof(ImageHooks.EnableGraphic));
        AddComponent<ImagePump>();
        Log.LogInfo($"MM_IMAGES_READY targets={Images?.Catalog.Entries.Count ?? 0} image_hooks=6");
    }

    void Patch(Type type, string method, string? prefix, string? postfix, params Type[] arguments)
        => PatchTo(type, method, typeof(Hooks), prefix, postfix, arguments);

    void PatchTo(Type type, string method, Type handlers, string? prefix, string? postfix, params Type[] arguments)
    {
        var target = AccessTools.DeclaredMethod(type, method, arguments) ?? throw new MissingMethodException(type.FullName, method);
        HarmonyMethod? Handler(string? name) => name == null ? null : new HarmonyMethod(handlers, name);
        harmony!.Patch(target, prefix: Handler(prefix), postfix: Handler(postfix));
        hookCount++;
        Log.LogInfo($"MM_HOOK {type.FullName}.{method}");
    }

    // In-memory imported scripts must not be partially unpatched while the game is using them.
    public override bool Unload() => false;
}
