using Il2CppInterop.Runtime;
using UnityEngine;
using UnityEngine.UI;
using UnityEngine.EventSystems;

namespace MonmusuMod;

// One scrollable view for both entry points. In a story, Utage still owns
// the live controls, their callbacks, and the system save on return.
internal static class ModMenu
{
    static readonly Color Ink = new(.295f, .24f, .235f);
    static readonly Color Paper = new(1f, .955f, .86f);
    static readonly Color Amber = new(.97f, .76f, .46f);
    static readonly Color Sand = new(.89f, .78f, .66f);
    static Canvas? canvas;
    static GraphicRaycaster? raycaster;
    public static bool Ready { get; set; }
    static GameObject? form;
    static Text? notice, fps;
    static Image? noticePlate;
    static float noticeUntil, noticeFrom;
    const float Travel = .2f;
    static float noticeHold;
    static bool originalLanguage, nativeHandled;
    static int width, height, lastFps;
    static ScenarioOptions? native;
    static UtageUguiConfig? observed;
    static readonly List<Action> painters = new();
    static Action? updateSection;
    internal static bool Opened => form != null && form.activeSelf;

    // AdvScene can give its camera canvas priority even over a visible overlay.
    public static bool ModalInput(PointerEventData __0, Il2CppSystem.Collections.Generic.List<RaycastResult> __1)
    {
        if (!Opened) return true;
        __1.Clear();
        if (raycaster != null) raycaster.Raycast(__0, __1);
        return false;
    }

    static RectTransform Rect(Transform? parent, string name, float x, float y, float w, float h)
    {
        var obj = new GameObject("MM_" + name, new[] { Il2CppType.Of<RectTransform>() });
        var r = obj.transform.Cast<RectTransform>();
        if (parent != null) r.SetParent(parent, false);
        r.anchorMin = r.anchorMax = r.pivot = new Vector2(.5f,.5f);
        r.sizeDelta = new Vector2(w,h);
        r.anchoredPosition = new Vector2(x, y);
        return r;
    }

    static T Add<T>(Transform rect) where T : Component =>
        rect.gameObject.AddComponent(Il2CppType.Of<T>()).Cast<T>();

    static Image Art(Transform parent, string role, float x, float y, float w, float h, Color fallback)
    {
        var img = Add<Image>(Rect(parent, "Art", x, y, w, h));
        if (role == "" || !OptionArt.Apply(img, role)) img.color = fallback;
        img.raycastTarget = false;
        return img;
    }

    static Text Label(Transform parent, string value, float x, float y, float w, float h,
        int size, Color color, TextAnchor align = TextAnchor.MiddleCenter, bool edged = false)
    {
        var label = Add<Text>(Rect(parent, "Label", x, y, w, h));
        label.raycastTarget = false;
        label.font = Plugin.Instance.MenuFonts.EnsureFont() ?? Plugin.Instance.Fonts.EnsureFont();
        label.alignment = align;
        label.fontSize = size;
        label.horizontalOverflow = HorizontalWrapMode.Overflow;
        label.verticalOverflow = VerticalWrapMode.Overflow;
        label.color = color;
        if (edged)
        {
            var outline = Add<Outline>(label.transform);
            outline.effectColor = color.r > .8f ? Ink : Paper;
            outline.effectDistance = new Vector2(1.35f, -1.35f);
        }
        label.text = value;
        return label;
    }

    static Image Button(Transform parent, string role, string title, float x, float y, float w, float h, Action action)
    {
        var img = Art(parent, role, x, y, w, h, Sand);
        img.raycastTarget = true;
        if (img.sprite == null || (role != "close" && role != "minus" && role != "plus"))
            Label(img.transform, title, 0, 1, w, h, 21, Ink, edged: true);
        var button = Add<Button>(img.transform);
        button.targetGraphic = img;
        button.onClick.AddListener((UnityEngine.Events.UnityAction)(Action)(() => RuntimeControls.Run("MenuClick", action)));
        return img;
    }

    static Action<int> Segments(Transform parent, float x, float y, float w, string[] choices, Action<int> change)
    {
        var parts = new List<(Image Image, string Role)>();
        float span = w / choices.Length;
        for (int i = 0; i < choices.Length; i++)
        {
            int option = i;
            string role = i == 0 ? "left" : i == choices.Length - 1 ? "right" : "middle";
            var img = Button(parent, role, choices[i], x - w / 2 + span * (i + .5f), y, span + 4, 40, () => change(option));
            parts.Add((img, role));
        }
        int previous = -1;
        return index =>
        {
            if (previous == index) return;
            for (int i = 0; i < parts.Count; ++i)
            {
                var (img, role) = parts[i];
                if (!OptionArt.Apply(img, role + (index == i ? "On" : "")))
                    img.color = index == i ? Amber : Sand;
            }
            previous = index;
        };
    }

    static void Caption(Transform root, string title, float y) =>
        Label(root, title, -240, y, 247, 45, 22, Ink, TextAnchor.MiddleLeft, true);

    static void Row(Transform root, float y, string title, string[] choices, Func<int> read, Action<int> set)
    {
        Caption(root, title, y);
        var mark = Segments(root, 114, y, 462, choices, option => { set(option); Paint(); });
        painters.Add(() => mark(read()));
    }

    static void Adjust(Transform root, float y, string title, int max, Func<int> read, Action<int> set,
        Func<string> display, Action? follow = null)
    {
        Caption(root, title, y);
        float left = follow == null ? -94 : -4;
        if (follow != null)
        {
            var link = Button(root, "button", "연동", -78, y, 80, 40, () => { follow(); Paint(); });
            painters.Add(() => link.color = RuntimeControls.Current.Cg < 0 ? Amber : Color.white);
        }
        // Work in the sound popup's 1.5 px/unit coordinates. Scaling the
        // nine-slice alone preserves its cap widths but squashes the circles.
        const float right = 248, scale = .75f, ppu = 1.5f;
        float distance = (right - left) / scale;
        float span = distance - 2 * 38; // half button + half knob
        var bar = Rect(root, "SoundBar", (left + right) / 2, y, distance, 56);
        bar.localScale = new Vector3(scale, scale, 1);
        // Common_ImageBarBase is 180x104. Its sockets are inset 45 and
        // 47 px from the edges and sit 5 px below the texture centre.
        Art(bar, "track", 1 / ppu, 5 / ppu, distance + 92 / ppu, 104 / ppu, Sand);
        // The eleven marks span x=3..463 of 468. Align with handle centres.
        Art(bar, "ruler", span / 460, 26 / ppu, span * 468 / 460, 32 / ppu, Color.clear);
        var track = Art(bar, "", 0, 0, span, 32, Color.clear);
        track.raycastTarget = true;
        var slider = Add<Slider>(track.transform);
        var line = Rect(track.transform, "Gauge", 0, .3f, span, 9.4f);
        var fill = Art(line, "fill", -4.396f, 0, 8.792f, 0, Ink);
        var knob = Art(track.transform, "handle", 0, 0, 20, 0, Ink);
        knob.raycastTarget = true;
        slider.fillRect = fill.rectTransform;
        slider.handleRect = knob.rectTransform;
        slider.targetGraphic = knob;
        slider.maxValue = max;
        slider.wholeNumbers = true;
        void Change(int v) { set(Math.Clamp(v, 0, max)); Paint(); }
        Button(bar, "minus", "−", -distance / 2, 0, 56, 56, () => Change(read() - 1));
        Button(bar, "plus", "+", distance / 2, 0, 56, 56, () => Change(read() + 1));
        var number = Label(root, "", 310, y, 78, 45, 21, Ink, TextAnchor.MiddleRight);
        bool painting = false;
        slider.onValueChanged.AddListener((UnityEngine.Events.UnityAction<float>)(Action<float>)(v =>
        {
            if (!painting) RuntimeControls.Run("OptionSlider", () => Change((int)v));
        }));
        painters.Add(() =>
        {
            number.text = display();
            painting = true;
            try { slider.value = read(); }
            finally { painting = false; }
        });
    }

    static void Paint()
    {
        foreach (var draw in painters) draw();
    }

    static void EnsureCanvas()
    {
        if (canvas != null) return;
        var root = Rect(null, "MonmusuOptions", 0, 0, 0, 0);
        UnityEngine.Object.DontDestroyOnLoad(root.gameObject);
        canvas = Add<Canvas>(root);
        canvas.renderMode = RenderMode.ScreenSpaceOverlay;
        canvas.sortingOrder = 32760;
        raycaster = Add<GraphicRaycaster>(root);
        width = 0;
        Resize();
    }

    static void Resize()
    {
        if (canvas == null || (width == Screen.width && height == Screen.height)) return;
        width = Screen.width;
        height = Screen.height;
        canvas.scaleFactor = Math.Max(.1f, Math.Min(width / 1280f, height / 720f));
    }

    static void Build(ScenarioOptions? story)
    {
        EnsureCanvas();
        var dim = new Color(.07f,.045f,.045f,.54f);
        var shade = Art(canvas!.transform, "", 0, 0, 0, 0, dim);
        form = shade.gameObject;
        form.SetActive(false);
        shade.raycastTarget = true;
        shade.rectTransform.anchorMin = Vector2.zero;
        shade.rectTransform.anchorMax = Vector2.one;

        var panel = Art(shade.transform, "panel", 0, -4, 800, 632, Paper).transform;
        Art(panel, "header", 0, 285, 800, 62, Ink);
        Art(panel, "frame", 0, 0, 800, 632, Color.clear);
        Art(panel, "cap", 0, 309, 153, 29, Ink);
        Label(panel, "옵션", 0, 310, 140, 26, 19, Color.white);
        Label(panel, story == null ? "모드 설정" : "시나리오 설정", 0, 279, 400, 38, 23, Color.white);
        fps = Label(panel, "", 288, 278, 118, 30, 18, Paper, TextAnchor.MiddleRight);
        lastFps = -1;
        Button(panel, "close", "×", 382, 301, 46, 46, () => Close(false));

        var preview = Rect(shade.transform, "Preview", 0, 0, 1280, 720);
        void Peek(bool active)
        {
            preview.gameObject.SetActive(active);
            shade.color = active ? Color.clear : dim;
            panel.gameObject.SetActive(!active);
        }
        Button(preview, "button", "설정으로", 517, -304, 180, 50, () => Peek(false));
        Peek(false);
        Button(panel, "button", "화면 보기", -252, -274, 197, 49, () => Peek(true));
        Button(panel, "button", "취소", 0, -274, 197, 49, () => Close(false));
        Button(panel, "button", "저장", 252, -274, 197, 49, () => Close(true));

        const float viewHeight = 428;
        var view = Art(panel, "", 0, -22, 758, viewHeight, Color.clear);
        view.raycastTarget = true;
        Add<RectMask2D>(view.transform);
        var page = Rect(view.transform, "Options", 0, 0, 748, 0);
        page.anchorMin = page.anchorMax = page.pivot = new Vector2(.5f, 1);
        // Keep the rows' origin at the upper edge as the page grows.
        var content = Rect(page, "Rows", 0, 0, 748, 0);
        content.anchorMin = content.anchorMax = page.pivot;
        var scroll = Add<ScrollRect>(view.transform);
        scroll.viewport = view.rectTransform;
        scroll.content = page;
        scroll.horizontal = false;
        scroll.vertical = true;
        scroll.movementType = ScrollRect.MovementType.Clamped;
        scroll.scrollSensitivity = 60;
        var rail = Art(panel, "scroll", 368, -22, 12, viewHeight, Sand);
        rail.raycastTarget = true;
        var handle = Art(rail.transform, "thumb", 0, 0, 0, 0, Ink);
        handle.raycastTarget = true;
        var scrollbar = Add<Scrollbar>(rail.transform);
        scrollbar.handleRect = handle.rectTransform;
        scrollbar.targetGraphic = handle;
        scrollbar.direction = Scrollbar.Direction.BottomToTop;
        scroll.verticalScrollbar = scrollbar;

        var sections = new List<(string Title, float Offset)>();
        float offset = 0;
        float Next(float height = 56)
        {
            offset += height;
            return height / 2 - offset;
        }
        void Section(string title)
        {
            if (offset > 0)
            {
                Art(content, "", -8, -offset - 9, 710, 1.5f, new Color(.39f, .28f, .22f, .38f));
                offset += 18;
            }
            sections.Add((title, offset));
        }
        void Hint(string text) => Label(content, text, -7, Next(36), 716, 34, 18, Ink);
        string[] toggle = { "끄기", "켜기" };
        if (story != null)
        {
            void SliderRow(int i, string title)
            {
                int Read() => Mathf.RoundToInt(100 * story.ReadSlider(i));
                Adjust(content, Next(), title, 100, Read, v => story.SetSlider(i, v / 100f), () => $"{Read()}%");
            }
            void ToggleRow(int i, string title, string[]? options = null) =>
                Row(content, Next(), title, options ?? toggle, () => story.ReadChoice(i), v => story.SetChoice(i, v));

            Section("대화");
            SliderRow(0, "대사 출력 속도");
            SliderRow(1, "자동 넘김 속도");
            SliderRow(2, "대화창 투명도");
            ToggleRow(0, "안 읽은 대사도 스킵");
            ToggleRow(1, "선택지에서 스킵 해제");
            ToggleRow(2, "휠로 대사 넘기기");
            ToggleRow(3, "전체 화면 표시");
            var info = Label(content, "", -7, Next(36), 716, 34, 18, Ink);
            painters.Add(() => info.text = RuntimeControls.Current.Zoom
                ? "휠로 대사를 넘기려면 모드 설정에서 휠 확대를 꺼 주세요."
                : "대화창 투명도를 높이면 대사 뒤의 배경이 더 잘 보입니다.");

            Section("음량");
            SliderRow(3, "전체");
            SliderRow(4, "BGM");
            SliderRow(5, "SE");
            SliderRow(6, "환경음");
            SliderRow(7, "보이스");
            ToggleRow(4, "보이스 재생", new[] { "다음 음성까지", "클릭하면 정지" });
            float actions = Next(67);
            Button(content, "button", "시나리오 기본값 복원", -182, actions, 316, 46, () => { story.Defaults(); Paint(); });
            Button(content, "button", "타이틀로", 163, actions, 316, 46, () => Close(true, true));
        }

        Section("모드 설정");
        void Setting(string title, string[] choices, Func<Preferences, int> read, Func<Preferences, int, Preferences> write,
            bool language = false) => Row(content, Next(), title, choices, () => read(RuntimeControls.Current), option =>
        {
            var value = write(RuntimeControls.Current, option);
            RuntimeControls.Preview(value);
            if (language) RuntimeLanguage.Switch(value.Korean);
        });
        Setting("시작 언어", new[] { "일본어", "한국어" }, p => p.Korean ? 1 : 0, (p,i) => p with { Korean = i == 1 }, true);
        Setting("이미지 번역", toggle, p => p.Images ? 1 : 0, (p,i) => p with { Images = i == 1 });
        Setting("F2  언어 전환", toggle, p => p.Toggle ? 1 : 0, (p,i) => p with { Toggle = i == 1 });
        Setting("F3  비전투 FPS", new[] { "기본", "30", "60", "120", "240" },
            p => Array.IndexOf(RuntimeControls.Rates, p.Rate), (p,i) => p with { Rate = RuntimeControls.Rates[i] });
        Setting("대사 가독성", new[] { "기본", "자동", "강조" }, p => p.Contrast, (p,i) => p with { Contrast = i });
        int Effective()
        {
            if (RuntimeControls.Current.Cg >= 0) return RuntimeControls.Current.Cg;
            var scene = RuntimeControls.Scene;
            if (scene == null || scene.m_engine == null || scene.m_engine.Config == null) return 30;
            return Math.Clamp(Mathf.RoundToInt(100 * scene.m_engine.Config.MessageWindowTransparency), 0, 100);
        }
        void SetCg(int v) => RuntimeControls.Preview(RuntimeControls.Current with { Cg = v });
        Adjust(content, Next(), "CG 대화창 투명도", 100, Effective, SetCg,
            () => RuntimeControls.Current.Cg < 0 ? "연동" : $"{RuntimeControls.Current.Cg}%", () => SetCg(-1));
        Setting("휠로 확대 및 축소", toggle, p => p.Zoom ? 1 : 0, (p,i) => p with { Zoom = i == 1 });
        Setting("F12  화면 저장", toggle, p => p.Capture ? 1 : 0, (p,i) => p with { Capture = i == 1 });
        Hint("드래그·IJKL 이동     R 초기화     Space 대화창     A 자동     위·아래 키 로그");

        Section("한글 UI 굵기");
        Setting("굵기", new[] { "기존", "균형", "강조", "직접 설정" }, p => p.Weight.Mode,
            (p,i) => p with { Weight = p.Weight with { Mode = i } });
        void Field(string title, int max, Func<UiWeightSettings, int> read, Func<UiWeightSettings, int, UiWeightSettings> write)
        {
            int Read() => read(RuntimeControls.Weight);
            Adjust(content, Next(), title, max, Read, amount =>
            {
                var weight = write(RuntimeControls.Weight, amount) with { Mode = 3 };
                RuntimeControls.Preview(RuntimeControls.Current with { Weight = weight });
            }, () => $"{Read() / 100f:0.00}");
        }
        Field("일반 UI  ·  글자", 45, w => w.Face, (w,v) => w with { Face = v });
        Field("일반 UI  ·  테두리", 40, w => w.Outline, (w,v) => w with { Outline = v });
        Field("장식 UI  ·  글자", 45, w => w.DecorativeFace, (w,v) => w with { DecorativeFace = v });
        Field("장식 UI  ·  테두리", 40, w => w.DecorativeOutline, (w,v) => w with { DecorativeOutline = v });
        Field("무테 UI  ·  글자", 20, w => w.PlainFace, (w,v) => w with { PlainFace = v });
        Hint("슬라이더를 조절하면 직접 설정으로 전환됩니다.");
        Hint("화면 보기를 눌러 한글 굵기를 확인할 수 있습니다.");

        float range = sections[^1].Offset;
        page.sizeDelta = new Vector2(748, range + viewHeight);
        var mark = Segments(panel, -8, 222, 710, sections.Select(s => s.Title).ToArray(), i =>
        {
            scroll.StopMovement();
            scroll.verticalNormalizedPosition = 1 - sections[i].Offset / range;
        });
        int index = 0;
        mark(index);
        updateSection = () =>
        {
            int active = sections.FindLastIndex(s => page.anchoredPosition.y + 16 >= s.Offset);
            if (active >= 0 && index != active) mark(index = active);
        };
        // Opening from the game button always starts at the native controls.
        Paint();
        form.SetActive(true);
        Plugin.Instance.Log.LogInfo($"MM_OPTIONS_OPEN story={story != null} sections={sections.Count} font={fps.font?.name}");
    }

    internal static void Open() => OpenForm(null);

    static void OpenForm(ScenarioOptions? story)
    {
        if (!Ready || Opened) return;
        originalLanguage = RuntimeLanguage.Korean;
        HideNotice();
        try
        {
            Build(story);
            story?.HideOriginal();
            native = story;
        }
        catch
        {
            story?.Restore();
            Discard();
            throw;
        }
    }

    static void Discard()
    {
        if (form != null)
        {
            form.SetActive(false);
            UnityEngine.Object.Destroy(form);
        }
        form = null;
        native = null;
        fps = null;
        painters.Clear();
        updateSection = null;
    }

    internal static void Close(bool save, bool title = false)
    {
        if (!Opened) return;
        bool persisted = true;
        if (save)
        {
            if (RuntimeControls.SessionOnly || RuntimeControls.Current != RuntimeControls.Saved)
                persisted = RuntimeControls.Save(RuntimeControls.Current);
        }
        else
        {
            RuntimeControls.Preview(RuntimeControls.Saved);
            RuntimeLanguage.Switch(originalLanguage);
        }
        try { native?.Close(save, title); }
        finally { Discard(); }
        if (save && !title) Notify(persisted ? "설정을 저장했습니다" : "저장 실패  ·  이번 실행에만 적용했습니다");
    }

    internal static void HideNotice()
    {
        noticeUntil = 0;
        if (noticePlate != null) noticePlate.gameObject.SetActive(false);
    }

    internal static void Notify(string message, float hold = 1.2f)
    {
        if (Opened) return;
        EnsureCanvas();
        if (notice == null || noticePlate == null)
        {
            noticePlate = Art(canvas!.transform, "cap", 0, 0, 405, 42, Ink);
            var rt = noticePlate.rectTransform;
            rt.anchorMin = rt.anchorMax = new Vector2(.5f, 1);
            notice = Label(rt, "", 0, 1, 272, 38, 20, Paper);
        }
        if (noticePlate.sprite == null || !noticePlate.sprite.name.StartsWith("Common_ImageDialogWindowTitleBase2", StringComparison.Ordinal))
            OptionArt.Apply(noticePlate, "notice");
        noticePlate.rectTransform.sizeDelta = new Vector2(Math.Max(405, message.Length * 20 + 152), 42);
        notice.rectTransform.sizeDelta = new Vector2(noticePlate.rectTransform.sizeDelta.x - 138, 38);
        noticeHold = hold;
        notice.text = message;
        noticeFrom = noticeUntil > 0 ? noticePlate.rectTransform.anchoredPosition.y : 24;
        noticeUntil = Time.unscaledTime + Travel * 2 + noticeHold;
        noticePlate.gameObject.SetActive(true);
        MoveNotice();
    }

    static void MoveNotice()
    {
        if (noticePlate == null || noticeUntil <= 0) return;
        float remaining = noticeUntil - Time.unscaledTime;
        if (remaining <= 0) { HideNotice(); return; }
        float t = Math.Clamp((remaining < Travel ? remaining : Travel * 2 + noticeHold - remaining) / Travel, 0, 1);
        float start = remaining < Travel ? 24 : noticeFrom;
        float y = start + (-37 - start) * t * t * (3 - 2 * t);
        noticePlate.rectTransform.anchoredPosition = new Vector2(0, y);
    }

    // Called by the CDN task. Only the main thread may touch Unity objects.
    static int updatePending;
    internal static void RequestUpdateNotice() => Interlocked.Exchange(ref updatePending, 1);

    internal static void Tick()
    {
        if (!Ready) return;
        if (Volatile.Read(ref updatePending) != 0 && !Opened && noticeUntil <= 0 &&
            Application.isFocused && Time.unscaledTime > 5 && !CleanCapture.Busy && !FrameLimit.BattleActive)
        {
            Interlocked.Exchange(ref updatePending, 0);
            Notify("새 번역을 받으려면 한글 패치를 업데이트하세요", 4f);
        }
        var scene = RuntimeControls.Scene;
        var config = scene != null ? scene.m_config : null;
        if (observed != config || !ScenarioOptions.Visible(config))
        {
            if (native != null) Close(false);
            observed = config;
            nativeHandled = false;
        }
        else if (!nativeHandled && !Opened)
        {
            nativeHandled = true;
            OpenForm(new ScenarioOptions(config!));
        }
        if (canvas == null) return;
        Resize();
        MoveNotice();
        if (!Opened) return;
        updateSection?.Invoke();
        if (fps == null || lastFps == FrameLimit.Measured) return;
        lastFps = FrameLimit.Measured;
        fps.text = lastFps > 0 ? $"{lastFps} FPS" : "– FPS";
    }
}
